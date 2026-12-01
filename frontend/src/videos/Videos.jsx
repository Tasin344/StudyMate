// YouTube video suggestions: the cards the tutor shows for "youtube video on LDA",
// the "Videos on this" action under an answer and "Watch a video" for a weak concept.
// The list comes from GET /api/learner/videos/ (or the chat's {videos} event) and is
// ranked against the student's own notes; "Add to course" imports the transcript
// through the existing POST /api/documents/youtube/. Without YouTube (no key, over
// quota, offline) the payload is a "Search on YouTube" link instead.
import React, { useEffect, useRef, useState } from 'react';
import { btn } from '../components/ui';
import { API } from '../lib/api';
import { fmtNum, locale, t } from '../lib/i18n';

const pad2 = (n) => new Intl.NumberFormat(locale(), { minimumIntegerDigits: 2, useGrouping: false }).format(n);

/** 912 -> "15:12", 3723 -> "1:02:03" (digits in the interface language). */
export function fmtDuration(seconds) {
    const s = Math.max(0, Math.round(Number(seconds) || 0));
    const h = Math.floor(s / 3600);
    const m = Math.floor((s % 3600) / 60);
    const rest = s % 60;
    return h ? `${fmtNum(h)}:${pad2(m)}:${pad2(rest)}` : `${fmtNum(m)}:${pad2(rest)}`;
}

/** Views as "1.2M" / "১২ লাখ" style compact numbers. */
const fmtViews = (n) => new Intl.NumberFormat(locale(), { notation: 'compact', maximumFractionDigits: 1 }).format(Number(n) || 0);

// reading = {document, page}: asked from the reader - the open page names the topic (the server
// lists the page's `topics`; a request that only points at the page searches the first one).
export function videosUrl({ courseId, q, concept, language, shown, reading }) {
    const params = new URLSearchParams({ course: courseId });
    if (shown) params.set('shown', String(shown));
    if (q) params.set('q', String(q).slice(0, 300));
    if (concept) params.set('concept', concept);
    if (language) params.set('language', language);
    if (reading && reading.document) {
        params.set('document', reading.document);
        params.set('page', String(reading.page || 1));
    }
    return `/learner/videos/?${params.toString()}`;
}

export function Thumbnail({ video }) {
    const [failed, setFailed] = useState(false);
    return (
        <span className="relative block w-full sm:w-36 shrink-0 aspect-video rounded-xl overflow-hidden bg-white/5">
            {failed ? (
                <span className="absolute inset-0 flex items-center justify-center text-ink-muted" aria-hidden="true"><i className="bi bi-play-btn text-2xl" /></span>
            ) : (
                <img src={video.thumbnail} alt={t('videos.thumbnailAlt', { title: video.title })} loading="lazy" decoding="async"
                     width="320" height="180" referrerPolicy="no-referrer" onError={() => setFailed(true)}
                     className="absolute inset-0 w-full h-full object-cover" />
            )}
            {video.duration_seconds > 0 && (
                <span className="absolute bottom-1 right-1 px-1.5 py-0.5 rounded-md bg-black/80 text-white text-[11px] font-mono leading-none">
                    {fmtDuration(video.duration_seconds)}
                </span>
            )}
        </span>
    );
}

function AddToCourse({ video, courseId }) {
    // idle -> adding -> added | failed (failure: the server's error code, for the message)
    const [state, setState] = useState('idle');
    const [failure, setFailure] = useState(null);
    const mounted = useRef(true);
    useEffect(() => () => { mounted.current = false; }, []);
    if (!courseId) return null;
    const add = async () => {
        setState('adding');
        try {
            await API.post('/documents/youtube/', { course: courseId, url: video.url, title: video.title.slice(0, 255) });
            if (mounted.current) setState('added');
        } catch (err) {
            if (mounted.current) { setFailure(err && err.code); setState('failed'); }
        }
    };
    if (state === 'added') {
        return (
            <p className="text-xs text-emerald flex items-center gap-1.5 basis-full" role="status" data-testid="video-added">
                <i className="bi bi-check-circle-fill" aria-hidden="true" />
                <span>{t('videos.added')} <a href="#/documents" className="underline underline-offset-2">{t('videos.openLibrary')}</a></span>
            </p>
        );
    }
    return (
        <>
            <button type="button" onClick={add} disabled={state === 'adding'} className={btn('ghost', 'sm') + ' !px-3 !py-1.5 text-xs'}
                    aria-label={t('videos.addToCourseTitle', { title: video.title })} title={t('videos.addToCourseHint')}>
                {state === 'adding' ? <span className="spinner" aria-hidden="true" /> : <i className="bi bi-plus-lg" aria-hidden="true" />}
                {state === 'adding' ? t('videos.adding') : t('videos.addToCourse')}
            </button>
            {state === 'adding' && <span className="sr-only" role="status">{t('videos.adding')}</span>}
            {state === 'failed' && (
                <p className="text-xs text-rose basis-full flex items-start gap-1.5" role="alert">
                    <i className="bi bi-exclamation-circle mt-px" aria-hidden="true" />
                    {failure === 'youtube_unreachable' ? t('videos.addUnreachable')
                        : failure === 'no_captions' ? t('videos.addNoCaptions') : t('videos.addFailed')}
                </p>
            )}
        </>
    );
}

export function MatchNote({ video }) {
    const why = video.why || [];
    const quote = (video.quote || '').trim();
    if (!why.length && !quote) return null;
    const source = video.from && video.from.document
        ? (video.from.page ? t('videos.fromPage', { document: video.from.document, page: video.from.page }) : t('videos.fromDocument', { document: video.from.document }))
        : '';
    return (
        <div className="mt-1.5">
            <p className="text-[11px] text-ink-muted flex items-center gap-1"><i className="bi bi-stars text-violet" aria-hidden="true" />{t('videos.whyLabel')}</p>
            {why.length > 0 && (
                <ul className="flex flex-wrap gap-1 mt-1" aria-label={t('videos.whyLabel')}>
                    {why.map(term => (
                        <li key={term} className="px-1.5 py-0.5 rounded-md bg-violet/10 text-violet text-[11px]" lang="en">{term}</li>
                    ))}
                </ul>
            )}
            {quote && (
                <blockquote className="mt-1 border-l-2 border-violet/40 pl-2 text-[11px] text-ink-muted italic break-words" data-testid="video-quote">
                    “{quote}”
                </blockquote>
            )}
            {source && <p className="text-[11px] text-ink-muted mt-1 break-words">{source}</p>}
        </div>
    );
}

export function VideoCard({ video, courseId }) {
    const meta = [video.channel, video.views ? t('videos.views', { views: fmtViews(video.views) }) : ''].filter(Boolean).join(' · ');
    return (
        <li className="rounded-2xl bg-white/5 border border-white/10 p-2.5 flex flex-col sm:flex-row gap-3" data-testid="video-card">
            <Thumbnail video={video} />
            <div className="min-w-0 flex-1">
                <p className="text-sm font-semibold text-ink leading-snug break-words"
                   lang={/[\u0980-\u09ff]/.test(video.title || '') ? 'bn' : undefined}>{video.title}</p>
                {meta && <p className="text-xs text-ink-muted mt-0.5 truncate">{meta}</p>}
                <MatchNote video={video} />
                <div className="flex flex-wrap items-center gap-2 mt-2">
                    <a href={video.url} target="_blank" rel="noopener noreferrer" className={btn('primary', 'sm') + ' !px-3 !py-1.5 text-xs'}
                       aria-label={t('videos.watchTitle', { title: video.title })}>
                        <i className="bi bi-play-fill" aria-hidden="true" />{t('videos.watch')}
                    </a>
                    <AddToCourse video={video} courseId={courseId} />
                </div>
            </div>
        </li>
    );
}

export function SearchLinkCard({ payload }) {
    return (
        <div className="rounded-2xl bg-white/5 border border-white/10 p-3 flex flex-col sm:flex-row sm:items-center gap-3" data-testid="video-search-link">
            <span className="w-10 h-10 shrink-0 rounded-xl bg-violet/15 text-violet flex items-center justify-center" aria-hidden="true"><i className="bi bi-youtube text-lg" /></span>
            <p className="text-xs text-ink-muted flex-1 min-w-0 break-words">{t('videos.searchHint', { query: payload.query || payload.topic || '' })}</p>
            <a href={payload.search_url} target="_blank" rel="noopener noreferrer" className={btn('primary', 'sm') + ' !px-3 !py-1.5 text-xs shrink-0'}>
                <i className="bi bi-search" aria-hidden="true" />{t('videos.searchOnYouTube')}
            </a>
        </div>
    );
}

/**
 * "Topics on this page": the page's other topics (payload.topics, from the reader) as chips; picking
 * one loads its videos in place. A page often covers several topics (a question paper: polynomials,
 * logarithms, vectors) and the first one is only a guess.
 */
function PageTopics({ payload, current, onPick, busy }) {
    const topics = (payload && payload.topics) || [];
    if (topics.length < 2) return null;
    return (
        <div className="mb-2" data-testid="video-page-topics">
            <p className="text-[11px] text-ink-muted mb-1">{t('videos.pageTopics')}</p>
            <div className="flex flex-wrap gap-1.5" role="group" aria-label={t('videos.pageTopics')}>
                {topics.map(topic => (
                    <button key={topic} type="button" onClick={() => onPick(topic)} disabled={busy} aria-pressed={topic === current}
                            lang={/[\u0980-\u09ff]/.test(topic) ? 'bn' : undefined}
                            className={`px-2.5 py-1 rounded-full text-[11px] border transition-colors disabled:opacity-60 ${topic === current
                                ? 'bg-violet/15 border-violet/40 text-violet' : 'bg-white/5 border-white/10 text-ink-muted hover:text-ink hover:border-white/20'}`}>
                        {topic}
                    </button>
                ))}
            </div>
        </div>
    );
}

/** The cards of a suggestion payload ({source, videos, search_url, topics?, ...}); `reading` lets the page's topic chips reload it. */
export function VideoCards({ payload: initial, courseId, className = '', reading = null }) {
    const [payload, setPayload] = useState(initial);
    const [busy, setBusy] = useState(false);
    const mounted = useRef(true);
    useEffect(() => () => { mounted.current = false; }, []);
    useEffect(() => { setPayload(initial); }, [initial]);
    if (!payload) return null;
    const pick = async (topic) => {
        if (!reading || !courseId || topic === payload.topic) return;
        setBusy(true);
        try {
            const data = await API.get(videosUrl({ courseId, q: topic, reading }));
            if (mounted.current) setPayload({ ...data, topics: (data.topics && data.topics.length) ? data.topics : payload.topics });
        } catch { /* keep the current list */ } finally {
            if (mounted.current) setBusy(false);
        }
    };
    const chips = reading ? <PageTopics payload={payload} current={payload.topic} onPick={pick} busy={busy} /> : null;
    const videos = payload.videos || [];
    if (payload.source !== 'youtube' || !videos.length) return <div className={className}>{chips}<SearchLinkCard payload={payload} /></div>;
    return (
        <div className={className} aria-busy={busy || undefined}>
            {chips}
            <ul className="space-y-2" aria-label={t('videos.listLabel', { topic: payload.topic || '' })} data-testid="video-cards">
                {videos.map(v => <VideoCard key={v.id} video={v} courseId={courseId} />)}
            </ul>
            <p className="mt-2 text-[11px] text-ink-muted">
                <a href={payload.search_url} target="_blank" rel="noopener noreferrer" className="underline underline-offset-2 hover:text-ink">{t('videos.moreOnYouTube')}</a>
            </p>
        </div>
    );
}

/**
 * A button that loads suggestions on demand and shows them below it:
 * "Videos on this" under a tutor answer (q = the question) and "Watch a video"
 * for a concept (concept = its id).
 */
export function VideoSuggestButton({ courseId, q, concept, language, label, icon = 'bi-youtube', buttonClass, testId, reading = null }) {
    const [open, setOpen] = useState(false);
    const [payload, setPayload] = useState(null);
    const [state, setState] = useState('idle'); // idle | loading | error
    const mounted = useRef(true);
    useEffect(() => () => { mounted.current = false; }, []);
    if (!courseId || (!q && !concept)) return null;
    const load = async () => {
        setState('loading');
        try {
            const data = await API.get(videosUrl({ courseId, q, concept, language, reading }));
            if (mounted.current) { setPayload(data); setState('idle'); }
        } catch (err) {
            if (mounted.current) setState('error');
        }
    };
    const toggle = () => {
        const next = !open;
        setOpen(next);
        if (next && !payload && state !== 'loading') load();
    };
    const panelId = `videos-${concept || 'q'}-${String(q || '').length}-${String(courseId).slice(0, 8)}`;
    return (
        <div className="basis-full">
            <button type="button" onClick={toggle} aria-expanded={open} aria-controls={panelId} data-testid={testId}
                    className={buttonClass || 'inline-flex items-center gap-1.5 text-[11px] text-ink-muted hover:text-violet transition'}>
                <i className={`bi ${icon}`} aria-hidden="true" />{open ? t('videos.hide') : (label || t('videos.videosOnThis'))}
            </button>
            {open && (
                <div id={panelId} className="mt-2 fade-in">
                    {state === 'loading' && (
                        <p className="text-xs text-ink-muted flex items-center gap-2" role="status"><span className="spinner" aria-hidden="true" />{t('videos.finding')}</p>
                    )}
                    {state === 'error' && (
                        <p className="text-xs text-rose flex items-center gap-2" role="alert">
                            {t('videos.couldNotLoad')}
                            <button type="button" onClick={load} className="underline underline-offset-2">{t('common.tryAgain')}</button>
                        </p>
                    )}
                    {state === 'idle' && payload && <VideoCards payload={payload} courseId={courseId} reading={reading} />}
                </div>
            )}
        </div>
    );
}
