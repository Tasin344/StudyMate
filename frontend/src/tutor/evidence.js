// Evidence links between the self-checking tutor and the reader.
// A verdict's evidence sentence travels to the reader in the `hl` query parameter
// (#/read/<doc>?page=N&hl=<sentence>); the reader finds it on the page and highlights it.

const HL_MAX = 240;

export function evidenceHref(evidence) {
    if (!evidence || !evidence.document_id) return null;
    const page = Number(evidence.page_number) || 1;
    const text = String(evidence.text || '').replace(/\s+/g, ' ').trim().slice(0, HL_MAX);
    return `#/read/${evidence.document_id}?page=${page}` + (text ? `&hl=${encodeURIComponent(text)}` : '');
}

export function hlFromHash(hash = window.location.hash) {
    const query = hash.split('?')[1] || '';
    return (new URLSearchParams(query).get('hl') || '').slice(0, HL_MAX);
}

// Letters, digits and combining marks (Bangla vowel signs) only, lower-cased:
// PDF text layers split words, hyphenate and use ligatures, so spacing and
// punctuation are ignored when matching.
const KEEP = /[\p{L}\p{N}\p{M}]/u;

function normalise(text) {
    const chars = [];
    const index = [];
    const source = String(text || '');
    for (let i = 0; i < source.length; i++) {
        const folded = source[i].normalize('NFKC').toLowerCase();
        for (const ch of folded) {
            if (KEEP.test(ch)) { chars.push(ch); index.push(i); }
        }
    }
    return { text: chars.join(''), index };
}

// Finds `needle` in `haystack`; returns [start, end) in haystack characters or null.
// When the whole sentence is not on the page (it may run onto the next one, or the
// text was extracted differently) the longest matching opening part is used.
export function findEvidence(haystack, needle) {
    const hay = normalise(haystack);
    const want = normalise(needle).text;
    if (!hay.text || want.length < 8) return null;
    const lengths = [want.length, 160, 120, 80, 50, 30].filter(n => n <= want.length);
    for (const n of lengths) {
        const at = hay.text.indexOf(want.slice(0, n));
        if (at >= 0) return [hay.index[at], hay.index[at + n - 1] + 1];
    }
    return null;
}

// Highlights the evidence in a rendered pdf.js text layer; returns the first highlight or null.
// Spans fully inside the evidence are marked whole; a span the evidence starts or ends
// inside gets only the matching part wrapped, so the line's other sentence stays plain.
export function highlightTextLayer(layer, needle, className) {
    if (!layer || !needle) return null;
    const spans = Array.from(layer.querySelectorAll('span')).filter(s => !s.children.length && s.textContent);
    let joined = '';
    const starts = [];
    spans.forEach((span) => { starts.push(joined.length); joined += span.textContent + ' '; });
    const range = findEvidence(joined, needle);
    if (!range) return null;
    let first = null;
    spans.forEach((span, i) => {
        const text = span.textContent;
        const begin = starts[i];
        const end = begin + text.length;
        if (end <= range[0] || begin >= range[1]) return;
        const from = Math.max(0, range[0] - begin);
        const to = Math.min(text.length, range[1] - begin);
        if (from === 0 && to === text.length) {
            span.classList.add(className);
            if (!first) first = span;
            return;
        }
        const part = document.createElement('span');
        part.className = className + ' ' + className + '-part';
        part.textContent = text.slice(from, to);
        span.replaceChildren(text.slice(0, from), part, text.slice(to));
        if (!first) first = part;
    });
    return first;
}
