from __future__ import annotations

from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from PIL import Image as PILImage

from app.config import config
from app.database import (
    add_staged_edit,
    clear_staged_edits,
    get_converted_edits,
    get_staged_edits,
    mark_seen,
    remove_staged_edit,
)
from app.schemas import EditAction
from app.state import active_dataset

# EXIF orientation values where width and height are swapped vs raw pixel layout
_EXIF_SWAP = {5, 6, 7, 8}


def _image_info(path: Path) -> tuple[int, int, int]:
    """Return (display_width, display_height, exif_orientation).

    Dimensions are already corrected for EXIF rotation so callers can use them
    directly for coordinate math without knowing the orientation value.
    """
    try:
        with PILImage.open(path) as img:
            orientation = img.getexif().get(274, 1)  # tag 274 = Orientation
            w, h = img.size
            if orientation in _EXIF_SWAP:
                return h, w, orientation
            return w, h, orientation
    except Exception:
        return 0, 0, 1


router = APIRouter()


def _require_active_dataset(dataset: str) -> str:
    """Refuse a request meant for another dataset, such as one from a second browser tab."""
    if dataset != active_dataset.slug:
        raise HTTPException(
            status_code=409, detail="Another dataset is now active. Reload the page."
        )
    return dataset


ActiveSlug = Annotated[str, Depends(_require_active_dataset)]


@router.get("/")
def index():
    return FileResponse(Path(__file__).parent / "static" / "index.html")


@router.get("/api/datasets")
def list_datasets():
    return [{"name": d.name, "slug": d.slug} for d in config.datasets]


@router.post("/api/switch/{slug}")
def switch_dataset(slug: str):
    if slug != active_dataset.slug:
        try:
            active_dataset.load(slug)
        except (ValueError, FileNotFoundError) as e:
            raise HTTPException(status_code=404, detail=str(e))
    return active_dataset.get_initial_state()


@router.get("/api/images")
def list_images():
    return active_dataset.get_initial_state()


@router.get("/api/annotations/{filename}")
def get_annotations(filename: str, slug: ActiveSlug):
    if filename not in active_dataset.all_images:
        raise HTTPException(status_code=404, detail="Image not found")

    # ── YOLO (On-demand) ───────────────────────────────────────────────────
    yolo_boxes = []
    labels_dir = active_dataset.labels_path
    class_names = active_dataset.class_names
    yolo_path = labels_dir / f"{Path(filename).stem}.txt"

    yolo_warnings = []
    if yolo_path.exists():
        try:
            for idx, line in enumerate(yolo_path.read_text().splitlines()):
                parts = line.strip().split()
                if len(parts) == 5:
                    cid = int(parts[0])
                    cx, cy, w, h = map(float, parts[1:])
                    yolo_boxes.append(
                        {
                            "line_index": idx,
                            "class_id": cid,
                            "class_name": class_names.get(cid, str(cid)),
                            "cx": cx,
                            "cy": cy,
                            "w": w,
                            "h": h,
                        }
                    )
                elif parts:
                    yolo_warnings.append(f"line {idx}: malformed ({len(parts)} fields)")
        except Exception as e:
            yolo_warnings.append(f"failed to read label file: {e}")

    # ── Image dims (always from PIL — EXIF-corrected) ──────────────────────
    image_path = active_dataset.images_path / filename
    iw, ih, exif_orientation = _image_info(image_path)

    # ── COCO (In-memory index) ─────────────────────────────────────────────
    coco_boxes = []
    img_meta = active_dataset.img_by_filename.get(filename)
    image_id = img_meta["id"] if img_meta else None

    if image_id is not None:
        coco_categories = active_dataset.coco_categories
        for ann in active_dataset.ann_by_image_id.get(image_id, []):
            cat_id = ann["category_id"]
            x, y, bw, bh = ann["bbox"]
            coco_boxes.append(
                {
                    "ann_id": ann["id"],
                    "category_id": cat_id,
                    "class_name": coco_categories.get(cat_id, str(cat_id)),
                    "x": x,
                    "y": y,
                    "w": bw,
                    "h": bh,
                }
            )

    active_dataset.seen.add(filename)
    mark_seen(slug, filename)

    # another tab may have switched dataset while the files above were being read
    _require_active_dataset(slug)

    try:
        edits = get_converted_edits(
            slug,
            filename,
            yolo_lines=[box["line_index"] for box in yolo_boxes],
            coco_ids={box["ann_id"] for box in coco_boxes},
        )
    except ValueError as e:
        raise HTTPException(status_code=500, detail=f'{e}. Click "Clear Edits" to recover.')

    # apply persisted move edits so UI shows staged positions on reload
    move_map = {e["data"]["line_index"]: e["data"] for e in edits if e["action"] == "move"}
    for box in yolo_boxes:
        if box["line_index"] in move_map:
            m = move_map[box["line_index"]]
            box["cx"], box["cy"], box["w"], box["h"] = m["cx"], m["cy"], m["w"], m["h"]

    return {
        "filename": filename,
        "width": iw,
        "height": ih,
        "exif_orientation": exif_orientation,
        "has_coco_file": active_dataset.has_coco,
        "yolo": yolo_boxes,
        "yolo_warnings": yolo_warnings,
        "coco": coco_boxes,
        "edits": edits,
    }


@router.post("/api/edit/{filename}")
def edit_annotation(filename: str, edit: EditAction, slug: ActiveSlug):
    """action: 'add' | 'delete' | 'move'"""
    if filename not in active_dataset.all_images:
        raise HTTPException(status_code=404, detail="Image not found")

    add_staged_edit(slug, filename, edit.action, edit.data)
    return {"ok": True, "edits": get_staged_edits(slug, filename)}


@router.post("/api/edit/{filename}/clear")
def clear_edits(filename: str, slug: ActiveSlug):
    clear_staged_edits(slug, filename)
    return {"ok": True, "edits": []}


@router.delete("/api/edit/{filename}/{edit_id}")
def delete_single_edit(filename: str, edit_id: int, slug: ActiveSlug):
    remove_staged_edit(edit_id, slug, filename)
    return {"ok": True, "edits": get_staged_edits(slug, filename)}
