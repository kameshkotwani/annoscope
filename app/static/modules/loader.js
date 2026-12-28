import { state, getOpenImage, isOpenImage } from './state.js';
import { PALETTE } from './constants.js';
import { fetchAnnotations, switchDataset as apiSwitchDataset } from './api.js';
import { synthesizeCocoFromYolo, clearBoxes, clearImages, resetView, redraw, hideTooltip } from './renderer.js';
import {
    renderImageList, updateListSelection, updateListSeen,
    updateImageUI, showLoadingBoxInfo, showErrorBoxInfo, showLabelWarnings,
    resetDatasetUI, setDatasetSelectEnabled, elFilename,
} from './ui.js';

// ── image state reset ──────────────────────────────────────────────────────────

// Drawn boxes must always belong to the open image, or an edit is saved under the wrong one.
function closeImage() {
    // Must come first: clearing a box mid-drag fires its dragend, which is ignored without a filename.
    state.currentFilename   = null;
    state.currentImgSrc     = null;
    state.currentImgWidth   = 0;
    state.currentImgHeight  = 0;
    state.currentExifOrient = 1;
    state.currentYolo       = [];
    state.currentCoco       = [];
    state.isSyntheticCoco   = false;
    state.currentEdits      = [];
    state.selection         = null;
    state.hovered           = null;
    clearBoxes();
    hideTooltip();
}

export function resetImageState() {
    closeImage();
    clearImages();
    state.allImages      = [];
    state.filteredImages = [];
    state.seenSet        = new Set();
    state.currentIndex   = 0;
}

// ── filter + navigation ────────────────────────────────────────────────────────

export function applyFilter() {
    const term = state.searchTerm.toLowerCase();
    state.filteredImages = term
        ? state.allImages.filter(f => f.toLowerCase().includes(term))
        : state.allImages.slice();
    state.currentIndex = Math.min(state.currentIndex, Math.max(0, state.filteredImages.length - 1));
    renderImageList(loadImage);
    const next = state.filteredImages[state.currentIndex];
    if (next && next !== state.currentFilename) loadImage(next);
}

export function navigate(delta) {
    if (!state.filteredImages.length) return;
    state.currentIndex    = (state.currentIndex + delta + state.filteredImages.length) % state.filteredImages.length;
    state.currentFilename = null;
    updateListSelection();
    loadImage(state.filteredImages[state.currentIndex]);
}

// ── load image ────────────────────────────────────────────────────────────────

function _parseCoco(data) {
    if (data.has_coco_file) {
        return { coco: data.coco, isSynthetic: false };
    }
    if (data.yolo.length > 0 && data.width > 0) {
        return { coco: synthesizeCocoFromYolo(data.yolo, data.width, data.height), isSynthetic: true };
    }
    return { coco: [], isSynthetic: false };
}

let _loadAbort = null;

export async function loadImage(filename) {
    if (filename === state.currentFilename) return;

    // cancel any in-flight annotation fetch
    if (_loadAbort) _loadAbort.abort();
    _loadAbort = new AbortController();
    const { signal } = _loadAbort;

    closeImage();
    state.currentFilename = filename;
    const target = getOpenImage();

    elFilename.textContent = filename;
    showLoadingBoxInfo();
    showLabelWarnings([]);

    let data;
    try {
        data = await fetchAnnotations(target, signal);
    } catch (err) {
        if (err.name === 'AbortError') return;
        if (!isOpenImage(target)) return;
        clearImages();
        showErrorBoxInfo(err.message);
        return;
    }

    // guard: user navigated away while fetch was in-flight
    if (!isOpenImage(target)) return;

    state.currentImgWidth   = data.width;
    state.currentImgHeight  = data.height;
    state.currentExifOrient = data.exif_orientation ?? 1;
    state.currentYolo       = data.yolo;
    state.currentEdits      = data.edits || [];

    const { coco, isSynthetic } = _parseCoco(data);
    state.currentCoco     = coco;
    state.isSyntheticCoco = isSynthetic;

    state.seenSet.add(filename);
    updateImageUI(data, isSynthetic);
    showLabelWarnings(data.yolo_warnings);
    updateListSeen();

    state.currentImgSrc = `/imgs/${state.activeSlug}/${encodeURIComponent(filename)}`;
    resetView();
    redraw();
}

// ── dataset switch ─────────────────────────────────────────────────────────────

function _buildClassColors(classes) {
    const colors = {};
    for (const id of Object.keys(classes)) {
        colors[id] = PALETTE[Number(id) % PALETTE.length];
    }
    return colors;
}

export function applyInitialState(data) {
    closeImage();  // the old list stays clickable during a switch, so an old image may be open
    state.activeSlug   = data.slug;
    state.allImages    = data.images;
    state.seenSet      = new Set(data.seen);
    state.currentIndex = data.last_seen_index ?? 0;
    state.classColors  = _buildClassColors(data.classes ?? {});
    applyFilter();
}

export async function switchDataset(slug) {
    resetImageState();
    resetDatasetUI();
    setDatasetSelectEnabled(false);  // overlapping switches can finish in the wrong order
    try {
        applyInitialState(await apiSwitchDataset(slug));
    } catch (_) {
        elFilename.textContent = 'Network error switching dataset';
    } finally {
        setDatasetSelectEnabled(true);
    }
}
