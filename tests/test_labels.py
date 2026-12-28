"""Unit tests for app/labels.py, the label parser shared by the viewer and export."""

from __future__ import annotations

import pytest

from app.labels import LabelChangedError, read_label_file, with_original_line

GOOD = "0 0.5 0.5 0.4 0.3"


@pytest.fixture()
def label_path(tmp_path):
    return tmp_path / "img.txt"


def test_line_index_counts_blank_lines_and_text_is_kept_exactly(label_path):
    label_path.write_bytes(b"0 0.5 0.5 0.4 0.3 \r\n\r\n  1 0.2 0.8 0.1 0.1\r\n")
    labels = read_label_file(label_path)
    assert [(b.line_index, b.class_id, b.original_line) for b in labels.boxes] == [
        (0, 0, "0 0.5 0.5 0.4 0.3 "),
        (2, 1, "  1 0.2 0.8 0.1 0.1"),
    ]
    assert labels.warnings == []


@pytest.mark.parametrize(
    "bad_line, problem",
    [
        (b"0 0.1 0.1 0.9 0.1 0.9 0.9", "expected 5 values, found 7"),
        (b"cat 0.5 0.5 0.4 0.3", "the class is not a whole number"),
        (b"0 0.5 oops 0.4 0.3", "a coordinate is not a number"),
        (b"0 nan 0.5 0.4 0.3", "a coordinate is nan or infinite"),
        (b"0 0.5 0.5 inf 0.3", "a coordinate is nan or infinite"),
        (b"0 0.5 0.5 0.4 \xff", "a coordinate is not a number"),
    ],
)
def test_bad_line_only_affects_itself(label_path, bad_line, problem):
    label_path.write_bytes(b"\n".join([GOOD.encode(), bad_line, GOOD.encode()]))
    labels = read_label_file(label_path)
    assert [b.line_index for b in labels.boxes] == [0, 2]
    assert labels.warnings == [f"Line 2: {problem}"]


def test_missing_file_has_no_boxes(label_path):
    labels = read_label_file(label_path)
    assert labels.boxes == labels.warnings == []


def test_unreadable_file_raises(tmp_path):
    with pytest.raises(OSError):
        read_label_file(tmp_path)


def test_original_line_is_added(label_path):
    label_path.write_text(f"{GOOD}\n")
    data = {"source": "yolo", "line_index": 0}
    assert with_original_line(data, label_path) == {**data, "original_line": GOOD}


@pytest.mark.parametrize(
    "data",
    [
        {"line_index": 0, "original_line": "1 0.2 0.8 0.1 0.1"},  # a different box is there now
        {"line_index": 1},  # malformed
        {"line_index": 2},  # past the end
        {"line_index": -1},
    ],
)
def test_edit_that_does_not_match_the_file_is_refused(label_path, data):
    label_path.write_text(f"{GOOD}\nnot a box\n")
    with pytest.raises(LabelChangedError):
        with_original_line(data, label_path)
