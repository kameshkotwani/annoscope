async function _request(method, url, { body, signal } = {}) {
    const opts = { method, signal };
    if (body !== undefined) {
        opts.headers = { 'Content-Type': 'application/json' };
        opts.body    = JSON.stringify(body);
    }
    const res = await fetch(url, opts);
    if (!res.ok) {
        let message = `Error ${res.status}`;
        // validation errors carry a list in "detail", so only show it when it is text
        try { const { detail } = await res.json(); if (typeof detail === 'string') message = detail; } catch (_) {}
        throw Object.assign(new Error(message), { status: res.status });
    }
    return res.json();
}

// target = { slug, filename }. The slug lets the server refuse a request meant for another dataset.
function _imageUrl(resource, { slug, filename }, suffix = '') {
    return `/api/${resource}/${encodeURIComponent(filename)}${suffix}?dataset=${encodeURIComponent(slug)}`;
}

export const fetchDatasets    = ()               => _request('GET',    '/api/datasets');
export const fetchImages      = ()               => _request('GET',    '/api/images');
export const switchDataset    = slug             => _request('POST',   `/api/switch/${slug}`);
export const fetchAnnotations = (target, signal) => _request('GET',    _imageUrl('annotations', target), { signal });
export const postEdit         = (target, body)   => _request('POST',   _imageUrl('edit', target), { body });
export const deleteEdit       = (target, id)     => _request('DELETE', _imageUrl('edit', target, `/${id}`));
export const clearEdits       = target           => _request('POST',   _imageUrl('edit', target, '/clear'));
