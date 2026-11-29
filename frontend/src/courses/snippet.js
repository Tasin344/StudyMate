// The short text under a material's title (DocumentRow). Offline summaries are the first words of the
// document, so they start with what the row already shows: "BIO 101 Lecture 3: The Calvin cycle The Calvin
// cycle The Calvin cycle (also called ...)". cleanSnippet drops a leading course code, the title (plus a
// dangling rest of the heading line or a "(BIO 101 handout)" aside) and, only after such a cut, section
// headings that the next sentence repeats - "The Calvin cycle (also called ...)". A written summary that
// does not start with the code or title is returned as it is.

const norm = (word) => String(word || '').toLowerCase().replace(/[^\p{L}\p{M}\p{N}]+/gu, '');
const words = (text) => String(text || '').trim().split(/\s+/).filter(Boolean);
const ARTICLES = new Set(['the', 'a', 'an']);
// A word that could start a sentence: capitalised Latin, or a script without case (Bangla).
const startsSentence = (word) => {
    const ch = (String(word).match(/[\p{L}]/u) || [''])[0];
    return !!ch && (ch !== ch.toLowerCase() || ch === ch.toUpperCase());
};
const endsSentence = (word) => /[.!?;।]["')\]]*$/u.test(word);

// Drops the words of `phrase` from the start of `list` (punctuation-only words are skipped on both sides).
// Returns how many words of `list` were consumed and how many of `phrase` matched.
function matchPrefix(list, phrase) {
    let i = 0;
    let j = 0;
    while (i < list.length && j < phrase.length) {
        const a = norm(list[i]);
        if (!a) { i += 1; continue; }
        if (a !== phrase[j]) break;
        i += 1;
        j += 1;
    }
    return { used: i, matched: j };
}

// "Light-dependent reactions The light-dependent reactions (also ...)": a short run without sentence
// punctuation followed by a sentence that starts with (an article and) one of its words.
function dropHeading(list) {
    for (let k = 2; k <= Math.min(6, list.length - 2); k += 1) {
        if (endsSentence(list[k - 1])) return list;
        if (!startsSentence(list[k])) continue;
        const heading = new Set(list.slice(0, k).map(norm).filter(w => w && !ARTICLES.has(w)));
        const first = ARTICLES.has(norm(list[k])) ? list[k + 1] : list[k];
        if (heading.has(norm(first))) return list.slice(k);
    }
    return list;
}

export function cleanSnippet(summary, { title = '', code = '' } = {}) {
    let list = words(summary);
    if (!list.length) return '';
    let cut = false;
    const codeWords = words(code).map(norm).filter(Boolean);
    if (codeWords.length) {
        const m = matchPrefix(list, codeWords);
        // "BIO 101 Lecture 3: ..." - but not "BIO 101 is an introductory course".
        const next = list[m.used];
        if (m.matched === codeWords.length && next && (startsSentence(next) || next.startsWith('('))) { list = list.slice(m.used); cut = true; }
    }
    const titleWords = words(title).map(norm).filter(Boolean);
    if (titleWords.length) {
        const m = matchPrefix(list, titleWords);
        if (m.matched === titleWords.length || m.matched >= 2) {
            const rest = list.slice(m.used);
            // What follows a heading line starts a sentence ("The Calvin cycle ...") or an aside "(...)".
            // After the course code, a longer heading may go on first ("... Limiting factors | of
            // photosynthesis What a ..."); otherwise a lowercase word means the title was the subject of a
            // sentence ("Photosynthesis is the process ...") and stays.
            let n = 0;
            const limit = cut ? 6 : 0;
            while (n < rest.length && n <= limit && !startsSentence(rest[n]) && !rest[n].startsWith('(')) n += 1;
            if (n < rest.length && n <= limit) { list = rest.slice(n); cut = true; }
            else if (!rest.length && m.matched === titleWords.length) list = [];  // only the title: nothing to add
        }
    }
    if (cut && list.length && list[0].startsWith('(')) {
        // "(BIO 101 handout)" right after the title.
        const end = list.findIndex(w => w.endsWith(')'));
        const inside = end >= 0 ? list.slice(0, end + 1).map(norm) : [];
        if (end >= 0 && end < 8 && codeWords.length && codeWords.every(w => inside.includes(w))) list = list.slice(end + 1);
    }
    if (cut) {
        list = dropHeading(list);
        list = dropHeading(list);
    }
    // Empty when the summary was only the code and title: the row shows no snippet then.
    return list.join(' ').replace(/^[\s:–—\-|·,.]+/u, '');
}

/** True when `snippet` begins with `title` (punctuation and case ignored). */
export function startsWithTitle(snippet, title) {
    const titleWords = words(title).map(norm).filter(Boolean);
    if (!titleWords.length) return false;
    return matchPrefix(words(snippet), titleWords).matched === titleWords.length;
}
