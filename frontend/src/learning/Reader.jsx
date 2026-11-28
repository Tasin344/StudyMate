// In-app document reader: #/read/<document_id>?page=N[&hl=<evidence sentence>]
// `hl` (from the self-checking tutor) highlights that sentence on the page and scrolls to it.
// PDFs render with pdfjs-dist (canvas + selectable text layer, no eval, same-origin
// worker, so it runs under the strict CSP); other types show the extracted page text.
import React, { useCallback, useEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import workerUrl from 'pdfjs-dist/build/pdf.worker.min.mjs?url';
import { EYEBROW, EmptyState, ICON_BTN, PANEL, btn, reducedMotion } from '../components/ui';
import { API } from '../lib/api';
import { useMediaQuery } from '../lib/hooks';
import './reader.css';
import { t } from '../lib/i18n';
import { findEvidence, highlightTextLayer, hlFromHash } from '../tutor/evidence';
import { KeyTermsStrip, glossText, useGlossaryMatcher } from '../bilingual/glossary';
import { ReaderTutor, SelectionAsk, storeOpen, storedOpen, useFocusTrap } from './ReaderTutor';

const ZOOMS = [0.5, 0.75, 1, 1.25, 1.5, 2, 2.5, 3, 4];

let pdfjsPromise = null;
function loadPdfjs() {
    if (!pdfjsPromise) {
        pdfjsPromise = import('pdfjs-dist').then((lib) => {
            lib.GlobalWorkerOptions.workerSrc = workerUrl;
            return lib;
        }).catch((e) => { pdfjsPromise = null; throw e; });
    }
    return pdfjsPromise;
}

export function pageFromHash(hash = window.location.hash) {
    const query = hash.split('?')[1] || '';
    const n = parseInt(new URLSearchParams(query).get('page'), 10);
    return Number.isFinite(n) && n > 0 ? n : 1;
}

function PageSkeleton() {
    return <div className="mx-auto w-full max-w-3xl aspect-[3/4] rounded-2xl bg-white/5 animate-pulse" aria-busy="true" aria-label={t('reader.loadingPage')} />;
}

function scrollToEvidence(el) {
    if (el) el.scrollIntoView({ block: 'center', behavior: reducedMotion() ? 'auto' : 'smooth' });
}

// The extracted text of a PDF page, for its "Key terms on this page" strip.
function usePageText(docId, page, enabled) {
    const [text, setText] = useState('');
    useEffect(() => {
        let alive = true;
        setText('');
        if (enabled) API.get(`/documents/${docId}/pages/?page=${page}`).then((d) => { if (alive && d) setText(d.text || ''); }).catch(() => {});
        return () => { alive = false; };
    }, [docId, page, enabled]);
    return text;
}

function PdfPage({ docId, page, zoom, hl, onHighlight, onPageCount, onFitScale, onError }) {
    const boxRef = useRef(null);
    const pageRef = useRef(null);
    const canvasRef = useRef(null);
    const textRef = useRef(null);
    const [pdf, setPdf] = useState(null);
    const [lib, setLib] = useState(null);
    const [width, setWidth] = useState(0);
    const [rendering, setRendering] = useState(true);

    useEffect(() => {
        let cancelled = false;
        let task = null;
        setPdf(null);
        loadPdfjs().then((pdfjs) => {
            if (cancelled) return null;
            setLib(pdfjs);
            task = pdfjs.getDocument({ url: `${API.base}/documents/${docId}/download/?inline=1`, isEvalSupported: false, withCredentials: true });
            return task.promise;
        }).then((doc) => {
            if (cancelled || !doc) return;
            setPdf(doc);
            onPageCount(doc.numPages);
        }).catch((e) => { if (!cancelled) onError(e && e.name === 'MissingPDFException' ? t('reader.theFileIsMissing') : t('reader.thePdfCouldNotBe')); });
        return () => { cancelled = true; if (task) task.destroy(); };
    }, [docId]);

    useEffect(() => {
        const el = boxRef.current;
        if (!el) return undefined;
        let raf = 0;
        const ro = new ResizeObserver(() => {
            cancelAnimationFrame(raf);
            raf = requestAnimationFrame(() => setWidth(el.clientWidth));
        });
        ro.observe(el);
        setWidth(el.clientWidth);
        return () => { cancelAnimationFrame(raf); ro.disconnect(); };
    }, []);

    useEffect(() => {
        if (!pdf || !lib || !width) return undefined;
        let cancelled = false;
        let renderTask = null;
        let textLayer = null;
        setRendering(true);
        (async () => {
            const p = await pdf.getPage(Math.min(Math.max(1, page), pdf.numPages));
            if (cancelled) return;
            const base = p.getViewport({ scale: 1 });
            const fit = Math.max(0.25, (width - 2) / base.width);
            onFitScale(fit);
            const scale = zoom === 'fit' ? fit : zoom;
            const viewport = p.getViewport({ scale });
            const dpr = window.devicePixelRatio || 1;
            const canvas = canvasRef.current;
            canvas.width = Math.floor(viewport.width * dpr);
            canvas.height = Math.floor(viewport.height * dpr);
            canvas.style.width = `${Math.floor(viewport.width)}px`;
            canvas.style.height = `${Math.floor(viewport.height)}px`;
            const wrap = pageRef.current;
            wrap.style.width = `${Math.floor(viewport.width)}px`;
            wrap.style.height = `${Math.floor(viewport.height)}px`;
            wrap.style.setProperty('--scale-factor', String(viewport.scale));
            renderTask = p.render({ canvasContext: canvas.getContext('2d'), viewport, transform: dpr !== 1 ? [dpr, 0, 0, dpr, 0, 0] : undefined });
            await renderTask.promise;
            if (cancelled) return;
            setRendering(false);
            const layer = textRef.current;
            layer.replaceChildren();
            textLayer = new lib.TextLayer({ textContentSource: p.streamTextContent(), container: layer, viewport });
            await textLayer.render();
            if (cancelled || !hl) return;
            const first = highlightTextLayer(layer, hl, 'reader-hl');
            onHighlight(!!first);
            scrollToEvidence(first);
        })().catch((e) => {
            if (!cancelled && !(e && e.name === 'RenderingCancelledException')) onError(t('reader.thisPageCouldNotBe'));
        });
        return () => { cancelled = true; if (renderTask) renderTask.cancel(); if (textLayer) textLayer.cancel(); };
    }, [pdf, lib, page, zoom, width, hl]);

    return (
        <div ref={boxRef} className="w-full overflow-x-auto">
            {(!pdf || rendering) && <PageSkeleton />}
            <div ref={pageRef} className={`reader-page rounded-sm ${!pdf || rendering ? 'invisible absolute' : 'fade-in'}`}>
                <canvas ref={canvasRef} aria-label={t('reader.pagePage', { page })} role="img" />
                <div ref={textRef} className="textLayer" />
            </div>
        </div>
    );
}

// The material's own language for screen readers: a page written mostly in Bengali script
// (a Bangla handout) is Bangla, anything else English - whatever the interface language.
function mostlyBengali(text) {
    const bengali = (text.match(/[\u0980-\u09ff]/g) || []).length;
    const latin = (text.match(/[A-Za-z]/g) || []).length;
    return bengali > latin;
}

function TextPage({ docId, courseId, page, label, hl, onHighlight, onPageCount, onError }) {
    const [data, setData] = useState(null);
    const markRef = useRef(null);
    // Key terms of the course get a dotted underline and their bilingual card.
    const glossary = useGlossaryMatcher(courseId);
    useEffect(() => {
        let alive = true;
        setData(null);
        API.get(`/documents/${docId}/pages/?page=${page}`)
            .then((d) => { if (alive && d) { setData(d); onPageCount(d.page_count); } })
            .catch((e) => { if (alive) onError(e.message || t('reader.thisPageCouldNotBe2')); });
        return () => { alive = false; };
    }, [docId, page]);
    const text = (data && data.text) || '';
    const range = hl && text ? findEvidence(text, hl) : null;
    useEffect(() => {
        if (!data || !hl) return;
        onHighlight(!!range);
        scrollToEvidence(markRef.current);
    }, [data, hl]);
    if (!data) return <div className="glass rounded-3xl p-6 space-y-3 animate-pulse" aria-busy="true" aria-label={t('reader.loadingPage')}>{[0, 1, 2, 3, 4].map(i => <div key={i} className="h-4 rounded bg-white/5" />)}</div>;
    const seen = new Set();
    const gloss = (part, key) => glossText(part, glossary, seen, key);
    return (
        <article className="glass rounded-3xl p-6 md:p-8 fade-in" aria-label={`${label} ${data.page_number}`}>
            <p className="text-[11px] font-mono uppercase tracking-widest text-ink-muted mb-4">{label} {data.page_number}</p>
            <div className="whitespace-pre-wrap break-words leading-relaxed text-[15px]" lang={text ? (mostlyBengali(text) ? 'bn' : 'en') : undefined}>
                {!text ? t('reader.thisPageHasNoExtractable') : range ? (
                    <>{gloss(text.slice(0, range[0]), 'a')}<mark ref={markRef} className="reader-hl">{text.slice(range[0], range[1])}</mark>{gloss(text.slice(range[1]), 'b')}</>
                ) : gloss(text, 'p')}
            </div>
        </article>
    );
}

export function ReaderPage({ docId }) {
    const [doc, setDoc] = useState(null);
    const [loadError, setLoadError] = useState('');
    const [viewError, setViewError] = useState('');
    const [page, setPage] = useState(() => pageFromHash());
    const [pageCount, setPageCount] = useState(0);
    const [zoom, setZoom] = useState('fit');
    const [pageInput, setPageInput] = useState(String(pageFromHash()));
    const [attempt, setAttempt] = useState(0);
    // Evidence to highlight (from a tutor verdict) and the page it belongs to.
    const [hl, setHl] = useState(() => hlFromHash());
    const hlPage = useRef(pageFromHash());
    const [hlFound, setHlFound] = useState(null);
    // Scale of "fit width" for the current page and width, so zooming from it steps sensibly.
    const fitScale = useRef(1);
    const onFitScale = useCallback((s) => { fitScale.current = s; }, []);

    useEffect(() => {
        let alive = true;
        setDoc(null); setLoadError('');
        API.get(`/documents/${docId}/`).then((d) => { if (alive && d) { setDoc(d); if (d.page_count) setPageCount(d.page_count); } })
            .catch((e) => { if (alive) setLoadError(e.message || t('reader.thisDocumentCouldNotBe')); });
        return () => { alive = false; };
    }, [docId]);

    // A citation link to another page of the same document changes only the hash.
    useEffect(() => {
        const onHash = () => {
            if (!window.location.hash.startsWith(`#/read/${docId}`)) return;
            const next = hlFromHash();
            if (next) { hlPage.current = pageFromHash(); setHl(next); setHlFound(null); }
            setPage(pageFromHash());
        };
        window.addEventListener('hashchange', onHash);
        return () => window.removeEventListener('hashchange', onHash);
    }, [docId]);

    useEffect(() => {
        setPageInput(String(page));
        // The highlight belongs to its page: leaving that page drops it.
        const keepHl = hl && page === hlPage.current;
        if (hl && !keepHl) setHl('');
        const want = `#/read/${docId}?page=${page}` + (keepHl ? `&hl=${encodeURIComponent(hl)}` : '');
        if (window.location.hash !== want) window.history.replaceState(null, '', want);
    }, [page, docId, hl]);

    useEffect(() => { if (pageCount && page > pageCount) setPage(pageCount); }, [pageCount, page]);

    const go = useCallback((n) => {
        setViewError('');
        setPage((cur) => {
            const target = typeof n === 'function' ? n(cur) : n;
            const max = pageCount || target;
            return Math.min(Math.max(1, target), Math.max(1, max));
        });
    }, [pageCount]);

    const zoomBy = useCallback((dir) => {
        setZoom((z) => {
            const cur = z === 'fit' ? fitScale.current : z;
            const next = dir > 0 ? ZOOMS.find(v => v > cur + 1e-6) : [...ZOOMS].reverse().find(v => v < cur - 1e-6);
            return next || cur;
        });
    }, []);

    useEffect(() => {
        const onKey = (e) => {
            if (e.defaultPrevented || e.metaKey || e.ctrlKey || e.altKey) return;
            if (e.target && /INPUT|TEXTAREA|SELECT/.test(e.target.tagName)) return;
            if (e.key === 'ArrowRight' || e.key === 'j') { e.preventDefault(); go(p => p + 1); }
            else if (e.key === 'ArrowLeft' || e.key === 'k') { e.preventDefault(); go(p => p - 1); }
            else if (e.key === '+' || e.key === '=') { e.preventDefault(); zoomBy(1); }
            else if (e.key === '-') { e.preventDefault(); zoomBy(-1); }
            else if (e.key === '0') { e.preventDefault(); setZoom('fit'); }
            else if (e.key === 'g') { e.preventDefault(); const el = document.getElementById('reader-page-input'); if (el) el.select(); }
        };
        window.addEventListener('keydown', onKey);
        return () => window.removeEventListener('keydown', onKey);
    }, [go, zoomBy]);

    // Read with the tutor (ReaderTutor.jsx): a pane beside the page on desktop (open state
    // remembered), a bottom sheet behind a floating button on phones.
    const isWide = useMediaQuery('(min-width: 1024px)');
    const [deskOpen, setDeskOpen] = useState(storedOpen);
    const [sheetOpen, setSheetOpen] = useState(false);
    const [tutorMounted, setTutorMounted] = useState(false);
    const [pending, setPending] = useState(null);
    const contentRef = useRef(null);
    const sheetRef = useRef(null);
    const fabRef = useRef(null);
    const tutorShown = isWide ? deskOpen : sheetOpen;
    useEffect(() => { if (tutorShown) setTutorMounted(true); }, [tutorShown]);
    useFocusTrap(!isWide && sheetOpen, sheetRef, fabRef, () => setSheetOpen(false));
    const toggleDesk = useCallback(() => setDeskOpen((open) => { storeOpen(!open); return !open; }), []);
    const askTutor = useCallback((text) => {
        setPending({ id: `${Date.now()}-${Math.random()}`, text });
        if (isWide) { setDeskOpen(true); storeOpen(true); } else setSheetOpen(true);
    }, [isWide]);
    const onPendingSent = useCallback((id) => setPending(p => (p && p.id === id ? null : p)), []);
    // A citation of this document turns the page (and on phones uncovers it); others open as links.
    const openCitation = useCallback((id, target) => {
        if (String(id) !== String(docId)) return false;
        go(Number(target) || 1);
        if (!isWide) setSheetOpen(false);
        return true;
    }, [docId, go, isWide]);

    const download = `${API.base}/documents/${docId}/download/`;
    const pdfText = usePageText(docId, page, !!doc && doc.file_type === 'pdf' && !viewError);
    if (loadError) return <EmptyState icon="bi-file-earmark-x" title={t('reader.couldnTOpenThisDocument')} desc={loadError} action={<a href="#/documents" className={btn('primary')}>{t('common.library')}</a>} />;
    if (!doc) return <div className="space-y-4"><div className="h-10 w-72 max-w-full rounded-xl bg-white/5 animate-pulse" /><PageSkeleton /></div>;

    const isPdf = doc.file_type === 'pdf';
    const label = doc.file_type === 'pptx' ? t('reader.slide') : t('reader.page');
    const jump = (e) => { e.preventDefault(); const n = parseInt(pageInput, 10); if (Number.isFinite(n)) go(n); else setPageInput(String(page)); };
    const zoomLabel = zoom === 'fit' ? t('reader.fitWidth') : `${Math.round(zoom * 100)}%`;

    return (
        <div className="space-y-4 page-enter">
            <div className={isWide && deskOpen ? 'grid grid-cols-[minmax(0,1fr)_minmax(360px,420px)] gap-5 items-start' : ''}>
            <div className="min-w-0 space-y-4">
            <header className="flex flex-col md:flex-row md:items-end justify-between gap-3">
                <div className="min-w-0">
                    <a href={`#/courses/${doc.course}`} className="text-sm text-ink-muted hover:text-ink transition inline-flex items-center gap-2 mb-3"><i className="bi bi-arrow-left" />{doc.course_code || t('common.course')}</a>
                    <p className={EYEBROW}>{t('reader.readerFileTypeDisplay', { file_type_display: doc.file_type_display || String(doc.file_type).toUpperCase() })}</p>
                    <h1 className="font-display text-2xl md:text-3xl font-semibold tracking-tight break-words">{doc.title}</h1>
                </div>
                <a href={download} className={btn('ghost', 'sm') + ' self-start md:self-auto'}><i className="bi bi-download" />{t('common.download')}</a>
            </header>

            <div className="sticky top-16 z-20 glass rounded-2xl px-2 py-2 flex flex-wrap items-center justify-between gap-2" role="toolbar" aria-label={t('reader.readerControls')}>
                <div className="flex items-center gap-1">
                    <button onClick={() => go(p => p - 1)} disabled={page <= 1} aria-label={t('reader.previousLabel', { label: label.toLowerCase() })} className={ICON_BTN + ' disabled:opacity-30'}><i className="bi bi-chevron-left" /></button>
                    <form onSubmit={jump} className="flex items-center gap-1.5 text-sm">
                        <label htmlFor="reader-page-input" className="sr-only">{t('reader.labelNumber', { label })}</label>
                        <input id="reader-page-input" inputMode="numeric" value={pageInput} onChange={e => setPageInput(e.target.value.replace(/[^0-9]/g, '').slice(0, 5))} onBlur={jump}
                               className="w-14 text-center px-2 py-1.5 rounded-lg bg-white/5 border border-white/10 focus:border-accent focus:outline-none tabular-nums" />
                        <span className="text-ink-muted tabular-nums whitespace-nowrap">{t('reader.ofPagecount', { pageCount: pageCount || '…' })}</span>
                    </form>
                    <button onClick={() => go(p => p + 1)} disabled={!!pageCount && page >= pageCount} aria-label={t('reader.nextLabel', { label: label.toLowerCase() })} className={ICON_BTN + ' disabled:opacity-30'}><i className="bi bi-chevron-right" /></button>
                </div>
                {isPdf && (
                    <div className="flex items-center gap-1">
                        <button onClick={() => zoomBy(-1)} aria-label={t('reader.zoomOut')} className={ICON_BTN}><i className="bi bi-zoom-out" /></button>
                        <button onClick={() => setZoom('fit')} aria-pressed={zoom === 'fit'} className="px-2 py-1.5 rounded-lg text-xs text-ink-muted hover:text-ink hover:bg-white/10 tabular-nums min-w-[72px]">{zoomLabel}</button>
                        <button onClick={() => zoomBy(1)} aria-label={t('reader.zoomIn')} className={ICON_BTN}><i className="bi bi-zoom-in" /></button>
                    </div>
                )}
                <p className={`${isWide && deskOpen ? 'hidden 2xl:block' : 'hidden lg:block'} text-[11px] text-ink-muted pr-2`}>{isPdf ? t('reader.shortcutsPdf') : t('reader.shortcuts')}</p>
                {isWide && (
                    <button type="button" onClick={toggleDesk} aria-expanded={deskOpen} aria-controls="reader-tutor-panel" data-testid="reader-tutor-toggle"
                            className={`inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg text-xs font-medium transition ${deskOpen ? 'bg-violet/15 text-violet' : 'text-ink-muted hover:text-ink hover:bg-white/10'}`}>
                        <i className="bi bi-stars" aria-hidden="true" />{t('readerTutor.toggle')}
                    </button>
                )}
            </div>

            {hl && (
                <div className="glass rounded-2xl px-4 py-3 flex items-start gap-3 fade-in" role="status" data-testid="reader-evidence">
                    <i className="bi bi-patch-check text-violet text-lg leading-none mt-0.5" aria-hidden="true" />
                    <div className="min-w-0 flex-1 text-sm">
                        <p className="font-medium">{t('selfCheck.evidenceHighlighted')}</p>
                        <blockquote className="mt-1 text-ink-muted break-words border-l-2 border-violet/50 pl-3">{hl}</blockquote>
                        {hlFound === false && <p className="mt-1 text-xs text-ink-muted">{t('selfCheck.evidenceNotLocated')}</p>}
                    </div>
                    <button type="button" onClick={() => setHl('')} aria-label={t('selfCheck.clearHighlight')} className={ICON_BTN}><i className="bi bi-x-lg" /></button>
                </div>
            )}

            <div ref={contentRef}>
            {viewError ? (
                <EmptyState icon="bi-exclamation-triangle" title={t('reader.couldnTShowThisLabel', { label: label.toLowerCase() })} desc={viewError}
                            action={<><button onClick={() => { setViewError(''); setAttempt(a => a + 1); }} className={btn('primary')}><i className="bi bi-arrow-repeat" />{t('common.tryAgain')}</button><a href={download} className={btn('ghost')}><i className="bi bi-download" />{t('reader.downloadInstead')}</a></>} />
            ) : isPdf ? (
                <div className="space-y-4">
                    <PdfPage key={attempt} docId={docId} page={page} zoom={zoom} hl={hl} onHighlight={setHlFound} onPageCount={setPageCount} onFitScale={onFitScale} onError={setViewError} />
                    <KeyTermsStrip text={pdfText} courseId={doc.course} />
                </div>
            ) : (
                <TextPage key={attempt} docId={docId} courseId={doc.course} page={page} label={label} hl={hl} onHighlight={setHlFound} onPageCount={setPageCount} onError={setViewError} />
            )}
            </div>
            </div>

            {isWide && (
                <aside id="reader-tutor-panel" aria-labelledby="reader-tutor-title"
                       className={deskOpen ? `${PANEL} sticky top-20 h-[calc(100dvh-7rem)] min-h-[420px] flex flex-col fade-in` : 'hidden'}>
                    {(tutorMounted || deskOpen) && (
                        <ReaderTutor doc={doc} page={page} label={label} headingId="reader-tutor-title" onOpenCitation={openCitation}
                                     onClose={toggleDesk} closeLabel={t('readerTutor.hide')} closeIcon="bi-layout-sidebar-inset-reverse"
                                     pending={pending} onPendingSent={onPendingSent} />
                    )}
                </aside>
            )}
            </div>

            {/* Portalled: .page-enter keeps a transform, which would pin "fixed" to the page, not the screen. */}
            {!isWide && createPortal(
                <>
                    <button ref={fabRef} type="button" onClick={() => setSheetOpen(true)} aria-expanded={sheetOpen} aria-haspopup="dialog" data-testid="reader-tutor-fab"
                            className="fixed right-4 bottom-[calc(5.25rem+env(safe-area-inset-bottom))] z-40 inline-flex items-center gap-2 px-4 py-3 rounded-full bg-[#6d28d9] text-white text-sm font-semibold shadow-lg shadow-violet/30 hover:bg-[#5b21b6] transition">
                        <i className="bi bi-stars" aria-hidden="true" />{t('readerTutor.open')}
                    </button>
                    {(tutorMounted || sheetOpen) && (
                        <div className={sheetOpen ? 'fixed inset-0 z-[60] bg-black/60 backdrop-blur-sm fade-in' : 'hidden'} onClick={() => setSheetOpen(false)}>
                            <section ref={sheetRef} role="dialog" aria-modal="true" aria-labelledby="reader-tutor-sheet-title" onClick={e => e.stopPropagation()}
                                     className="sheet-up absolute bottom-0 inset-x-0 h-[85dvh] menu-surface rounded-t-3xl p-4 pb-[calc(1rem+env(safe-area-inset-bottom))] flex flex-col">
                                <ReaderTutor doc={doc} page={page} label={label} headingId="reader-tutor-sheet-title" onOpenCitation={openCitation}
                                             onClose={() => setSheetOpen(false)} closeLabel={t('readerTutor.close')}
                                             pending={pending} onPendingSent={onPendingSent} />
                            </section>
                        </div>
                    )}
                </>,
                document.body,
            )}
            <SelectionAsk rootRef={contentRef} onAsk={(quote) => askTutor(t('readerTutor.selectionAsk', { text: quote }))} />
        </div>
    );
}
