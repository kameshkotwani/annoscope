import { state } from './state.js';

// What a delete of this box is saved as. A synthesized COCO box stands for its YOLO line.
export function getDeleteData(box, source) {
    if (source === 'yolo') return { source: 'yolo', line_index: box.line_index };
    if (box._yolo_line_index !== undefined) return { source: 'yolo', line_index: box._yolo_line_index };
    return { source: 'coco', ann_id: box.ann_id };
}

export function findDeleteEdit(box, source) {
    const target = getDeleteData(box, source);
    // a YOLO target has no ann_id and a COCO target no line_index, so the unused key matches as undefined
    return state.currentEdits.find(({ action, data }) =>
        action === 'delete'
        && data.source     === target.source
        && data.line_index === target.line_index
        && data.ann_id     === target.ann_id
    );
}
