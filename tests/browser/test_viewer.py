"""Browser checks for behaviour that decides which edits get saved.

img_001.jpg has two boxes and img_002.jpg has one, so the box count shows which is drawn.
"""

from __future__ import annotations

import pytest
from playwright.sync_api import Page, expect

from app.database import get_staged_edits

pytestmark = pytest.mark.browser

# Boxes are drawn on a canvas, so ask Konva where they are. x and y are the box centre.
BOXES_JS = """stageId => {
    const stage = Konva.stages.find(s => s.container().id === stageId);
    const origin = stage.container().getBoundingClientRect();
    return stage.find('.box-rect').map(rect => {
        const group = rect.getParent();
        const area  = rect.getClientRect();
        return {
            x: origin.x + area.x + area.width / 2,
            y: origin.y + area.y + area.height / 2,
            deleted:   group.getAttr('isGhost'),
            draggable: group.draggable(),
            dragging:  group.isDragging(),
        };
    });
}"""

TWO_FRAMES_JS = "() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))"

OVERLAY_SHAPE_COUNT_JS = """() => {
    const stage = Konva.stages.find(s => s.container().id === 'stage-overlay');
    const [, boxLayer] = stage.getLayers();
    return boxLayer.getChildren().length;
}"""


# ── helpers ────────────────────────────────────────────────────────────────────


def get_boxes(page: Page, stage_id: str = "stage-yolo-source") -> list[dict]:
    return page.evaluate(BOXES_JS, stage_id)


def settle(page: Page) -> None:
    """Let the page finish drawing. Konva finds clicked boxes from what it last drew."""
    page.evaluate(TWO_FRAMES_JS)


def wait_until(page: Page, condition) -> None:
    for _ in range(250):
        if condition():
            return
        page.wait_for_timeout(20)
    pytest.fail("Timed out waiting for the page")


def wait_for_image(page: Page, filename: str, box_count: int) -> None:
    expect(page.locator("#filename")).to_have_text(filename)
    wait_until(page, lambda: len(get_boxes(page)) == box_count)
    settle(page)


def open_app(page: Page, url: str) -> None:
    page.goto(url)
    wait_for_image(page, "img_001.jpg", box_count=2)


def turn_on_edit_mode(page: Page) -> None:
    page.keyboard.press("e")
    wait_until(page, lambda: all(box["draggable"] for box in get_boxes(page)))
    settle(page)


def saved_edits(filename: str) -> list[dict]:
    return get_staged_edits("test_ds", filename)


# ── tests ──────────────────────────────────────────────────────────────────────


def test_app_works_with_outside_requests_blocked(page: Page, live_server):
    outside = []

    def block(route):
        outside.append(route.request.url)
        route.abort()

    page.route(lambda url: not url.startswith(live_server), block)
    open_app(page, live_server)

    assert outside == []


def test_late_delete_reply_does_not_touch_the_next_image(page: Page, live_server):
    held = []
    page.route("**/api/edit/**", lambda route: held.append(route))
    open_app(page, live_server)
    turn_on_edit_mode(page)

    box = get_boxes(page)[0]
    page.mouse.click(box["x"], box["y"])
    page.keyboard.press("Delete")
    wait_until(page, lambda: held)

    page.keyboard.press("ArrowRight")
    wait_for_image(page, "img_002.jpg", box_count=1)
    with page.expect_response("**/api/edit/**") as reply:
        held[0].continue_()
    reply.value.finished()
    settle(page)

    assert [b["deleted"] for b in get_boxes(page)] == [False]
    assert saved_edits("img_002.jpg") == []

    page.keyboard.press("ArrowLeft")
    wait_for_image(page, "img_001.jpg", box_count=2)
    assert [b["deleted"] for b in get_boxes(page)] == [True, False]
    assert [e["data"]["line_index"] for e in saved_edits("img_001.jpg")] == [0]


def test_changing_image_mid_drag_saves_nothing(page: Page, live_server):
    edit_requests = []
    page.on("request", lambda r: edit_requests.append(r.url) if "/api/edit/" in r.url else None)
    open_app(page, live_server)
    turn_on_edit_mode(page)

    box = get_boxes(page)[0]
    page.mouse.move(box["x"], box["y"])
    page.mouse.down()
    page.mouse.move(box["x"] + 40, box["y"], steps=5)
    assert get_boxes(page)[0]["dragging"]

    page.keyboard.press("ArrowRight")
    wait_for_image(page, "img_002.jpg", box_count=1)
    page.mouse.up()
    settle(page)

    assert edit_requests == []


def test_failed_load_leaves_no_old_boxes_to_edit(page: Page, live_server):
    page.route(
        "**/api/annotations/img_002.jpg*",
        lambda route: route.fulfill(status=500, json={"detail": "Load failed"}),
    )
    open_app(page, live_server)
    turn_on_edit_mode(page)
    old_box = get_boxes(page)[0]

    page.keyboard.press("ArrowRight")
    expect(page.locator("#box-info")).to_have_text("Load failed")
    settle(page)
    assert get_boxes(page) == []

    page.mouse.click(old_box["x"], old_box["y"])
    page.keyboard.press("Delete")
    settle(page)
    assert saved_edits("img_002.jpg") == []


def test_tab_on_the_old_dataset_is_asked_to_reload(page: Page, live_server):
    open_app(page, live_server)
    other_tab = page.context.new_page()
    open_app(other_tab, live_server)
    with other_tab.expect_response("**/api/switch/other_ds"):
        other_tab.select_option("#dataset-select", "other_ds")

    page.bring_to_front()
    page.keyboard.press("ArrowRight")

    expect(page.locator("#box-info")).to_have_text(
        "Another dataset is now active. Reload the page."
    )
    assert get_boxes(page) == []


def test_synthesized_coco_box_deletes_and_restores_its_yolo_box(page: Page, live_server):
    def deleted(stage_id):
        return [box["deleted"] for box in get_boxes(page, stage_id)]

    def click_first_coco_box(then_press=None):
        box = get_boxes(page, "stage-comp-coco")[0]
        with page.expect_response("**/api/edit/**") as reply:
            page.mouse.click(box["x"], box["y"])
            if then_press:
                page.keyboard.press(then_press)
        reply.value.finished()
        settle(page)

    open_app(page, live_server)
    turn_on_edit_mode(page)
    page.click("text=Format Comparison")
    wait_until(page, lambda: deleted("stage-comp-coco") == [False, False])
    settle(page)

    click_first_coco_box(then_press="Delete")
    assert [e["data"] for e in saved_edits("img_001.jpg")] == [
        {"source": "yolo", "line_index": 0, "original_line": "0 0.5 0.5 0.4 0.3"}
    ]
    assert deleted("stage-comp-coco") == deleted("stage-comp-yolo") == [True, False]

    click_first_coco_box()
    wait_until(page, lambda: deleted("stage-comp-coco") == [False, False])
    settle(page)
    assert saved_edits("img_001.jpg") == []
    assert deleted("stage-comp-coco") == deleted("stage-comp-yolo") == [False, False]

    # with one of two boxes deleted, the overlay draws one YOLO and one COCO shape
    click_first_coco_box(then_press="Delete")
    page.click("#btn-overlay")
    wait_until(page, lambda: page.evaluate(OVERLAY_SHAPE_COUNT_JS) == 2)


@pytest.mark.parametrize("stage_id", ["stage-yolo-source", "stage-comp-coco"])
def test_delete_is_refused_if_the_label_file_changed(
    page: Page, live_server, dataset_dir, stage_id
):
    open_app(page, live_server)
    turn_on_edit_mode(page)
    if stage_id == "stage-comp-coco":
        page.click("text=Format Comparison")
        wait_until(page, lambda: len(get_boxes(page, stage_id)) == 2)
        settle(page)
    (dataset_dir["labels"] / "img_001.txt").write_text("1 0.2 0.8 0.1 0.1\n0 0.5 0.5 0.4 0.3\n")

    box = get_boxes(page, stage_id)[0]
    with page.expect_response("**/api/edit/**") as reply:
        page.mouse.click(box["x"], box["y"])
        page.keyboard.press("Delete")
    assert reply.value.status == 409

    expect(page.locator("#box-info")).to_have_text("The label file has changed. Reload the page.")
    settle(page)
    assert [b["deleted"] for b in get_boxes(page, stage_id)] == [False, False]
    assert saved_edits("img_001.jpg") == []


def test_drag_is_refused_if_the_label_file_changed(page: Page, live_server, dataset_dir):
    open_app(page, live_server)
    turn_on_edit_mode(page)
    (dataset_dir["labels"] / "img_001.txt").write_text("1 0.2 0.8 0.1 0.1\n0 0.5 0.5 0.4 0.3\n")

    box = get_boxes(page)[0]
    with page.expect_response("**/api/edit/**") as reply:
        page.mouse.move(box["x"], box["y"])
        page.mouse.down()
        page.mouse.move(box["x"] + 40, box["y"], steps=5)
        page.mouse.up()
    assert reply.value.status == 409

    expect(page.locator("#box-info")).to_have_text("The label file has changed. Reload the page.")
    assert saved_edits("img_001.jpg") == []


def test_label_warnings_show_only_on_their_image(page: Page, live_server, dataset_dir):
    (dataset_dir["labels"] / "img_001.txt").write_text(
        "0 0.5 0.5 0.4 0.3\n0 x 0.5 0.4 0.3\n1 0.2 0.8 0.1 0.1\n"
    )
    open_app(page, live_server)
    expect(page.locator("#label-badge-text")).to_have_text("⚠ 1 label warning")
    page.hover("#label-badge .tip")
    expect(page.locator("#label-warnings")).to_be_visible()
    expect(page.locator("#label-warnings")).to_have_text("Line 2: a coordinate is not a number")

    page.keyboard.press("ArrowRight")
    wait_for_image(page, "img_002.jpg", box_count=1)
    expect(page.locator("#label-badge")).to_be_hidden()
