// Bilingual course glossary (GET /api/learner/glossary/?course=<id>).
// Key terms of the course get a dotted underline in reader pages, tutor answers and
// flashcards; hovering, focusing or tapping one shows its card: the English term, the
// Bangla term, a one-line Bangla explanation and the English definition from the material.
import React, { useEffect, useId, useLayoutEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { Markdown } from '../components/ui';
import { API } from '../lib/api';
import { t } from '../lib/i18n';
import './bilingual.css';

// Course id -> { at, promise }: one request per course, refreshed after a few minutes
// (the Bangla cards are written in the background after the concept map is built).
const CACHE = new Map();
const CACHE_MS = 5 * 60 * 1000;

export function loadGlossary(courseId) {
    if (!courseId) return Promise.resolve([]);
    const hit = CACHE.get(courseId);
    if (hit && Date.now() - hit.at < CACHE_MS) return hit.promise;
    const promise = API.get('/learner/glossary/?course=' + encodeURIComponent(courseId))
        .then(d => (d && Array.isArray(d.terms) ? d.terms : []))
        .catch(() => { CACHE.delete(courseId); return []; });
    CACHE.set(courseId, { at: Date.now(), promise });
    return promise;
}

const norm = (s) => String(s || '').normalize('NFC').toLowerCase().replace(/\s+/g, ' ').trim();
const isLatin = (s) => /^[\x20-\x7e]+$/.test(s);
const escape = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&').replace(/ /g, '\\s+');

// One regular expression over every form of every term (English name, aliases, Bangla
// term), longest first. English forms may take a plural ending; Bangla forms may be
// followed by a case ending ("ক্লোরোফিলের" underlines "ক্লোরোফিল").
export function buildMatcher(terms) {
    const lookup = new Map();
    const add = (form, entry) => { const key = norm(form); if (key.length >= 3 && !lookup.has(key)) lookup.set(key, entry); };
    (terms || []).forEach(entry => {
        add(entry.term, entry);
        (entry.aliases || []).forEach(alias => add(alias, entry));
        if (entry.term_bn) add(entry.term_bn, entry);
    });
    const forms = Array.from(lookup.keys()).sort((a, b) => b.length - a.length);
    if (!forms.length) return null;
    const latin = forms.filter(isLatin).map(escape);
    const bangla = forms.filter(f => !isLatin(f)).map(escape);
    const parts = [];
    if (latin.length) parts.push(`(?<![\\p{L}\\p{M}\\p{N}])(?:${latin.join('|')})(?:e?s)?(?![\\p{L}\\p{M}\\p{N}])`);
    if (bangla.length) parts.push(`(?<![\\p{L}\\p{M}\\p{N}])(?:${bangla.join('|')})`);
    const regex = new RegExp(parts.join('|'), 'giu');
    const resolve = (text) => {
        const key = norm(text);
        return lookup.get(key) || lookup.get(key.replace(/es$/, '')) || lookup.get(key.replace(/s$/, '')) || null;
    };
    return { regex, resolve };
}

export function useGlossaryMatcher(courseId) {
    const [matcher, setMatcher] = useState(null);
    useEffect(() => {
        let alive = true;
        setMatcher(null);
        loadGlossary(courseId).then(terms => { if (alive) setMatcher(buildMatcher(terms)); });
        return () => { alive = false; };
    }, [courseId]);
    return matcher;
}

// The card of one term, shown on hover, keyboard focus or tap; Escape or a tap elsewhere
// closes it. It is fixed-positioned next to the term (in a portal) so it never widens the page.
export function GlossaryTerm({ entry, children }) {
    const [open, setOpen] = useState(false);
    const [pinned, setPinned] = useState(false);
    const [pos, setPos] = useState(null);
    const btnRef = useRef(null);
    const cardRef = useRef(null);
    const id = useId();

    // Fixed next to the term (below it, or above when there is no room), kept in place
    // while the page scrolls.
    const place = () => {
        if (!btnRef.current || !cardRef.current) return;
        const r = btnRef.current.getBoundingClientRect();
        const card = cardRef.current.getBoundingClientRect();
        const left = Math.max(8, Math.min(r.left, window.innerWidth - card.width - 8));
        const below = r.bottom + 6;
        const top = below + card.height > window.innerHeight - 8 && r.top - card.height - 6 > 8 ? r.top - card.height - 6 : below;
        setPos({ left, top });
    };

    useLayoutEffect(() => { if (open) place(); }, [open]);

    useEffect(() => {
        if (!open) return undefined;
        // A tap elsewhere closes it (Safari does not focus buttons, so blur is not enough).
        const away = (e) => { if (btnRef.current && !btnRef.current.contains(e.target)) { setOpen(false); setPinned(false); setPos(null); } };
        window.addEventListener('scroll', place, true);
        window.addEventListener('resize', place);
        document.addEventListener('pointerdown', away, true);
        return () => {
            window.removeEventListener('scroll', place, true);
            window.removeEventListener('resize', place);
            document.removeEventListener('pointerdown', away, true);
        };
    }, [open]);

    const hide = () => { setOpen(false); setPinned(false); setPos(null); };
    return (
        <>
            <button ref={btnRef} type="button" className="gloss-term" aria-expanded={open} aria-describedby={open ? id : undefined}
                    onMouseEnter={() => setOpen(true)} onMouseLeave={() => { if (!pinned) { setOpen(false); setPos(null); } }}
                    onFocus={() => setOpen(true)} onBlur={hide}
                    onClick={(e) => { e.stopPropagation(); if (pinned) hide(); else { setPinned(true); setOpen(true); } }}
                    onKeyDown={(e) => { if (e.key === 'Escape') hide(); }}>
                {children}
            </button>
            {open && createPortal(
                <span ref={cardRef} role="tooltip" id={id} className="gloss-card"
                      style={pos ? { left: pos.left + 'px', top: pos.top + 'px' } : { left: '-9999px', top: '0px' }}>
                    <span className="block font-semibold" lang="en">{entry.term}</span>
                    {entry.term_bn && <span className="block gloss-bn font-medium" lang="bn">{entry.term_bn}</span>}
                    {entry.explanation_bn && <span className="block mt-1" lang="bn">{entry.explanation_bn}</span>}
                    {entry.definition && <span className="block mt-1 gloss-muted" lang="en">{entry.definition}</span>}
                    {!entry.term_bn && !entry.explanation_bn && <span className="block mt-1 text-[11px] gloss-muted">{t('bilingual.noBanglaYet')}</span>}
                </span>,
                // On <body>: a glass (backdrop-filter) ancestor would otherwise become the
                // containing block of the fixed card and clip it.
                document.body,
            )}
        </>
    );
}

// Split a string at glossary terms; each term is underlined once per `seen` set.
export function glossText(text, matcher, seen, keyBase = 'g') {
    if (!matcher || !text) return text;
    const out = [];
    let last = 0;
    let n = 0;
    for (const m of String(text).matchAll(matcher.regex)) {
        const entry = matcher.resolve(m[0]);
        if (!entry || seen.has(entry.concept)) continue;
        seen.add(entry.concept);
        if (m.index > last) out.push(text.slice(last, m.index));
        out.push(<GlossaryTerm key={`${keyBase}-${n++}`} entry={entry}>{m[0]}</GlossaryTerm>);
        last = m.index + m[0].length;
    }
    if (!out.length) return text;
    if (last < text.length) out.push(text.slice(last));
    return out;
}

// Walk a rendered element tree and underline terms in its text (never in code, citation
// badges, links or buttons).
function glossTree(node, matcher, seen, key) {
    if (typeof node === 'string') return glossText(node, matcher, seen, key);
    if (Array.isArray(node)) return node.map((child, i) => glossTree(child, matcher, seen, `${key}.${i}`));
    if (!React.isValidElement(node) || ['code', 'sup', 'a', 'button'].includes(node.type)) return node;
    if (node.props.children == null) return node;
    return React.cloneElement(node, undefined, glossTree(node.props.children, matcher, seen, key));
}

// The shared Markdown renderer with the course's key terms underlined.
export function GlossaryMarkdown({ text, courseId, className = '' }) {
    const matcher = useGlossaryMatcher(courseId);
    // Markdown is a plain function of its props (no hooks), so its element tree can be
    // built here and its text decorated.
    const tree = Markdown({ text, className });
    return matcher ? glossTree(tree, matcher, new Set(), 'md') : tree;
}

// Plain text (a reader page, a flashcard answer) with the course's key terms underlined.
export function GlossaryText({ text, courseId }) {
    const matcher = useGlossaryMatcher(courseId);
    return <>{glossText(String(text || ''), matcher, new Set(), 'gt')}</>;
}

// "Key terms on this page" under a PDF page (its text layer is drawn by pdf.js, not React).
export function KeyTermsStrip({ text, courseId }) {
    const matcher = useGlossaryMatcher(courseId);
    if (!matcher || !text) return null;
    const found = [];
    const seen = new Set();
    for (const m of String(text).matchAll(matcher.regex)) {
        const entry = matcher.resolve(m[0]);
        if (entry && !seen.has(entry.concept)) { seen.add(entry.concept); found.push(entry); }
        if (found.length >= 12) break;
    }
    if (!found.length) return null;
    return (
        <div className="glass rounded-2xl px-4 py-3 text-sm flex flex-wrap items-center gap-x-3 gap-y-1.5" data-testid="key-terms">
            <span className="text-[11px] font-mono uppercase tracking-widest text-ink-muted">{t('bilingual.keyTermsOnThisPage')}</span>
            {found.map(entry => <GlossaryTerm key={entry.concept} entry={entry}>{entry.term}</GlossaryTerm>)}
        </div>
    );
}
