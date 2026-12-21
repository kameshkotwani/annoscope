import { state, getOpenImage, isOpenImage } from './state.js';
import { postEdit, deleteEdit, clearEdits } from './api.js';
import { synthesizeCocoFromYolo, redraw } from './renderer.js';
import { loadImage } from './loader.js';
import { showBoxCounts, showErrorBoxInfo } from './ui.js';

// ── shared helpers ─────────────────────────────────────────────────────────────

function findDeleteEdit(box, source) {
    return state.currentEdits.find(e => {
        if (e.action !== 'delete' || e.data.source !== source) return false;
        return source === 'yolo'
            ? e.data.line_index === box.line_index
            : e.data.ann_id    === box.ann_id;
    });
}

function applySavedEdits(edits) {
    state.currentEdits = edits;
    showBoxCounts();  // replaces the error from an earlier failed edit
    redraw();
}

// Undo an optimistic edit. Matches the object itself, since the list may have changed meanwhile.
function discardEdit(edit) {
    state.currentEdits = state.currentEdits.filter(e => e !== edit);
    redraw();
}

// Returns whether the image is still open, i.e. whether there is anything on screen to undo.
function reportFailure(message, target, err) {
    console.error(message, err);
    const isOpen = isOpenImage(target);
    if (isOpen) showErrorBoxInfo(err.message);
    return isOpen;
}

// ── operations ─────────────────────────────────────────────────────────────────

export async function deleteSelection() {
    if (!state.editMode || !state.selection || !state.currentFilename) return;

    const { source, idx } = state.selection;
    const box = source === 'yolo' ? state.currentYolo[idx] : state.currentCoco[idx];

    const existing = findDeleteEdit(box, source);
    if (existing) return restoreEdit(existing.id);

    const payload = { action: 'delete', data: { source } };
    if (source === 'yolo') payload.data.line_index = box.line_index;
    else                   payload.data.ann_id     = box.ann_id;

    // optimistic update
    const target = getOpenImage();
    state.currentEdits.push(payload);
    state.selection = null;
    redraw();

    try {
        const data = await postEdit(target, payload);
        if (isOpenImage(target)) applySavedEdits(data.edits);
    } catch (err) {
        if (reportFailure('Failed to delete box:', target, err)) discardEdit(payload);
    }
}

export async function restoreBoxEdit(box, source) {
    if (!state.currentFilename) return;
    const existing = findDeleteEdit(box, source);
    if (existing) await restoreEdit(existing.id);
}

export async function restoreEdit(editId) {
    // an edit has no id until the server has saved it
    if (!state.currentFilename || editId === undefined) return;
    const target = getOpenImage();
    try {
        const data = await deleteEdit(target, editId);
        if (!isOpenImage(target)) return;
        state.selection = null;
        applySavedEdits(data.edits);
    } catch (err) {
        reportFailure('Failed to restore edit:', target, err);
    }
}

export async function clearCurrentEdits() {
    if (!state.currentFilename) return;
    if (!confirm('Are you sure you want to revert all changes for this image?')) return;
    const target = getOpenImage();
    try {
        await clearEdits(target);
        if (!isOpenImage(target)) return;
        state.currentFilename = null;  // force re-fetch
        loadImage(target.filename);
    } catch (err) {
        reportFailure('Failed to clear edits:', target, err);
    }
}

export async function moveBox(box, newCx, newCy) {
    if (!state.currentFilename) return;
    const payload = {
        action: 'move',
        data:   { source: 'yolo', line_index: box.line_index, cx: newCx, cy: newCy, w: box.w, h: box.h },
    };
    const target = getOpenImage();
    const oldCx = box.cx, oldCy = box.cy;
    box.cx = newCx;
    box.cy = newCy;
    state.currentEdits.push(payload);

    try {
        const data = await postEdit(target, payload);
        if (!isOpenImage(target)) return;
        if (state.isSyntheticCoco) {
            state.currentCoco = synthesizeCocoFromYolo(state.currentYolo, state.currentImgWidth, state.currentImgHeight);
        }
        applySavedEdits(data.edits);
    } catch (err) {
        if (!reportFailure('Failed to move box:', target, err)) return;
        // keep a newer move of the same box
        if (box.cx === newCx && box.cy === newCy) {
            box.cx = oldCx;
            box.cy = oldCy;
        }
        discardEdit(payload);
    }
}
