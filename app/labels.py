"""Read YOLO label files. The viewer and export share this, so they agree on line numbers."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any, Dict, List

from pydantic import BaseModel

from app.schemas import LabelBox


class LabelFile(BaseModel):
    boxes: List[LabelBox] = []
    warnings: List[str] = []


class LabelChangedError(Exception):
    """The label file no longer has the line an edit was made on."""


def get_label_path(labels_dir: Path, image_filename: str) -> Path:
    return labels_dir / f"{Path(image_filename).stem}.txt"


def read_label_file(path: Path) -> LabelFile:
    """Parse a label file line by line, so a bad line only affects itself.

    line_index counts every line, including blank and malformed ones. A missing file means
    the image has no boxes. Any other read problem raises OSError.
    """
    try:
        # surrogateescape keeps undecodable bytes from failing the whole file
        text = path.read_bytes().decode("utf-8", errors="surrogateescape")
    except FileNotFoundError:
        return LabelFile()

    labels = LabelFile()
    for index, line in enumerate(text.splitlines()):
        if not line.strip():
            continue
        try:
            labels.boxes.append(_parse_line(index, line))
        except ValueError as e:
            labels.warnings.append(f"Line {index + 1}: {e}")
    return labels


def _parse_line(index: int, line: str) -> LabelBox:
    # messages must not quote the line: it may hold undecodable bytes, which cannot be sent as JSON
    fields = line.split()
    if len(fields) != 5:
        raise ValueError(f"expected 5 values, found {len(fields)}")
    try:
        class_id = int(fields[0])
    except ValueError:
        raise ValueError("the class is not a whole number") from None
    try:
        cx, cy, w, h = map(float, fields[1:])
    except ValueError:
        raise ValueError("a coordinate is not a number") from None
    if not all(map(math.isfinite, (cx, cy, w, h))):
        raise ValueError("a coordinate is nan or infinite")
    return LabelBox(line_index=index, original_line=line, class_id=class_id, cx=cx, cy=cy, w=w, h=h)


def with_original_line(data: Dict[str, Any], label_path: Path) -> Dict[str, Any]:
    """Return a YOLO edit's data with the text of its label line, for export to check later.

    The viewer sends the text it loaded. If the file has changed since then, the user was
    looking at a different box, so the edit is refused.
    """
    boxes = read_label_file(label_path).boxes
    box = next((b for b in boxes if b.line_index == data["line_index"]), None)
    if box is None or data.get("original_line", box.original_line) != box.original_line:
        raise LabelChangedError("The label file has changed. Reload the page.")
    return {**data, "original_line": box.original_line}
