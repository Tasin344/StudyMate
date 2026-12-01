// Read with the tutor: the AI tutor beside the reader (#/read/<id>?page=N).
// Desktop (>= 1024px): a pane to the right of the page, collapsible (state kept in localStorage).
// Phones: a floating "Ask tutor" button opens the chat in a bottom sheet over the page.
// Every question carries the open document and page (apps/api/chat_reading.py): "this page" is
// the page on screen, quick actions ask about it, and selected text can be asked about directly.
// The chat is the student's own chat for this document (POST /api/chats/reading/), listed with
// the other chats as "Reading: <title>".
import React, { useEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { ICON_BTN } from '../components/ui';
import { API } from '../lib/api';
import { t } from '../lib/i18n';
import { ChatThread } from '../pages/Tutor';

const STORE_KEY = 'sm_reader_tutor';
/** The most of a text selection quoted in a question. */
export const SELECTION_LIMIT = 600;

export function storedOpen() {
    try { return localStorage.getItem(STORE_KEY) !== '0'; } catch (e) { return true; }
}

export function storeOpen(open) {
    try { localStorage.setItem(STORE_KEY, open ? '1' : '0'); } catch (e) { /* private mode */ }
}

/** The quoted selection, whitespace collapsed and capped (on a word boundary when it can). */
export function quoteSelection(text) {
    const clean = String(text || '').replace(/\s+/g, ' ').trim();
    if (clean.length <= SELECTION_LIMIT) return clean;
    const cut = clean.slice(0, SELECTION_LIMIT);
    const space = cut.lastIndexOf(' ');
    return (space > SELECTION_LIMIT * 0.7 ? cut.slice(0, space) : cut) + '…';
}

const QUICK = [
    { id: 'explain', icon: 'bi-lightbulb' },
    { id: 'summarise', icon: 'bi-card-text' },
    { id: 'keyTerms', icon: 'bi-bookmark-star' },
    { id: 'quiz', icon: 'bi-patch-question' },
    // Videos on the page's own topics (the server reads them off the page: apps/learner/videos.page_topics).
    { id: 'videos', icon: 'bi-youtube' },
];

function useReadingChat(docId) {
    const [session, setSession] = useState(null);
    const [failed, setFailed] = useState(false);
    useEffect(() => {
        let alive = true;
        setSession(null); setFailed(false);
        API.post('/chats/reading/', { document: docId })
            .then((s) => { if (alive) setSession(s); })
            .catch(() => { if (alive) setFailed(true); });
        return () => { alive = false; };
    }, [docId]);
    return [session, failed];
}

/**
 * The panel itself (the same in the desktop pane and the phone sheet).
 * `pending` = {id, text}: a question to send as soon as the chat can take it (the selection
 * chip or a quick action used while the panel was closed); `onPendingSent` clears it.
 */
export function ReaderTutor({ doc, page, label, headingId, onClose, closeLabel, closeIcon = 'bi-x-lg', onOpenCitation, pending, onPendingSent }) {
    const [session, failed] = useReadingChat(doc.id);
    const askRef = useRef(null);
    const [busy, setBusy] = useState(true);

    useEffect(() => {
        if (!pending || busy || !askRef.current) return;
        askRef.current(pending.text);
        onPendingSent(pending.id);
    }, [pending, busy]);

    const quick = (id) => { if (askRef.current && !busy) askRef.current(t(`readerTutor.${id}Ask`)); };

    return (
        <div className="flex flex-col min-h-0 h-full" data-testid="reader-tutor">
            <div className="flex items-start gap-3 mb-3">
                <span className="w-8 h-8 shrink-0 rounded-xl bg-violet/15 text-violet flex items-center justify-center" aria-hidden="true"><i className="bi bi-stars" /></span>
                <div className="min-w-0 flex-1">
                    <h2 id={headingId} className="font-display text-lg font-semibold leading-tight">{t('readerTutor.title')}</h2>
                    <p className="text-xs text-ink-muted mt-0.5 line-clamp-2 break-words" data-testid="reader-tutor-context">
                        {t('readerTutor.reading', { title: doc.title, label: label.toLowerCase(), page })}
                    </p>
                </div>
                {onClose && <button type="button" onClick={onClose} aria-label={closeLabel} className={ICON_BTN}><i className={`bi ${closeIcon}`} /></button>}
            </div>
            {failed ? (
                <p className="text-sm text-ink-muted" role="alert">{t('readerTutor.couldNotStart')}</p>
            ) : (
                <>
                    {/* One swipeable row on phones (more room for the chat), wrapped in the desktop pane. */}
                    <div role="group" aria-label={t('readerTutor.quickActions')} className="reader-chips flex gap-1.5 mb-1 -mx-1 px-1 pb-1 overflow-x-auto snap-x lg:flex-wrap lg:overflow-visible">
                        {QUICK.map(q => (
                            <button key={q.id} type="button" onClick={() => quick(q.id)} disabled={busy} data-testid={`reader-quick-${q.id}`}
                                    className="shrink-0 snap-start inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full bg-white/5 border border-white/10 text-xs font-medium text-ink hover:border-violet/40 hover:text-violet transition-colors disabled:opacity-50 disabled:cursor-not-allowed whitespace-nowrap">
                                <i className={`bi ${q.icon} text-violet`} aria-hidden="true" />{t(`readerTutor.${q.id}`)}
                            </button>
                        ))}
                    </div>
                    <ChatThread session={session || { pending: true }} courseId={doc.course} className="flex-1 mt-3"
                                placeholder={t('readerTutor.placeholder')} reading={{ document: doc.id, page }}
                                askRef={askRef} onBusyChange={setBusy} onOpenCitation={onOpenCitation} />
                </>
            )}
        </div>
    );
}

/** A small "Ask the tutor" chip next to text selected on the page (PDF text layer or text page). */
export function SelectionAsk({ rootRef, onAsk }) {
    const [sel, setSel] = useState(null);
    useEffect(() => {
        let timer = 0;
        const update = () => {
            clearTimeout(timer);
            // A timeout, not requestAnimationFrame: rAF stops in background tabs.
            timer = setTimeout(() => {
                const s = window.getSelection && window.getSelection();
                const root = rootRef.current;
                if (!s || s.isCollapsed || !s.rangeCount || !root) { setSel(null); return; }
                const range = s.getRangeAt(0);
                if (!root.contains(range.commonAncestorContainer)) { setSel(null); return; }
                const text = s.toString().replace(/\s+/g, ' ').trim();
                const rect = range.getBoundingClientRect();
                if (text.length < 2 || !rect || (!rect.width && !rect.height)) { setSel(null); return; }
                setSel({ text, rect: { top: rect.top, bottom: rect.bottom, left: rect.left, width: rect.width } });
            }, 120);
        };
        document.addEventListener('selectionchange', update);
        window.addEventListener('scroll', update, true);
        window.addEventListener('resize', update);
        return () => {
            clearTimeout(timer);
            document.removeEventListener('selectionchange', update);
            window.removeEventListener('scroll', update, true);
            window.removeEventListener('resize', update);
        };
    }, [rootRef]);
    if (!sel) return null;
    const vw = window.innerWidth || 0;
    const vh = window.innerHeight || 0;
    const center = Math.min(Math.max(sel.rect.left + sel.rect.width / 2, 96), Math.max(96, vw - 96));
    // Below the selection (phones put their own copy/paste bar above it); above when there is no room.
    const below = sel.rect.bottom + 10;
    const top = below + 44 < vh - 72 ? below : Math.max(72, sel.rect.top - 54);
    // Portalled: a "fixed" chip inside the page (whose entrance animation leaves a transform) would be
    // placed against the page instead of the screen.
    return createPortal(
        <button type="button" data-testid="reader-ask-selection"
                onMouseDown={e => e.preventDefault()} onPointerDown={e => e.preventDefault()}
                onClick={() => {
                    const text = sel.text;
                    setSel(null);
                    // The question is on its way: the page's selection (and this chip) are done.
                    try { window.getSelection().removeAllRanges(); } catch (e) { /* nothing selected */ }
                    onAsk(quoteSelection(text));
                }}
                style={{ top, left: center }}
                className="fixed z-[55] -translate-x-1/2 inline-flex items-center gap-1.5 px-3.5 py-2 rounded-full bg-[#6d28d9] text-white text-sm font-semibold shadow-lg shadow-violet/30 hover:bg-[#5b21b6] fade-in">
            <i className="bi bi-stars" aria-hidden="true" />{t('readerTutor.askSelection')}
        </button>,
        document.body,
    );
}

/** Tab stays inside ``box`` while it is open; returns the focus to ``back`` when it closes. */
export function useFocusTrap(open, boxRef, backRef, onEscape) {
    useEffect(() => {
        if (!open) return undefined;
        const box = boxRef.current;
        const focusables = () => Array.from(box ? box.querySelectorAll(
            'a[href], button:not([disabled]), textarea:not([disabled]), input:not([disabled]), select:not([disabled]), [tabindex]:not([tabindex="-1"])',
        ) : []).filter(el => el.offsetParent !== null || el === document.activeElement);
        const first = focusables()[0];
        if (first) first.focus();
        const onKey = (e) => {
            if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); onEscape(); return; }
            if (e.key !== 'Tab' || !box) return;
            const items = focusables();
            if (!items.length) return;
            const head = items[0];
            const tail = items[items.length - 1];
            if (e.shiftKey && (document.activeElement === head || !box.contains(document.activeElement))) { e.preventDefault(); tail.focus(); }
            else if (!e.shiftKey && (document.activeElement === tail || !box.contains(document.activeElement))) { e.preventDefault(); head.focus(); }
        };
        document.addEventListener('keydown', onKey, true);
        const back = backRef.current;
        return () => {
            document.removeEventListener('keydown', onKey, true);
            if (back && back.isConnected) back.focus();
        };
    }, [open]);
}
