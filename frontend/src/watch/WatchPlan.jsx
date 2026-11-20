// Watch plan (#/watch/<course>): a few short videos for what is costing the student
// marks - picked from their quiz mistakes, past-paper marks at risk and mastery -
// each with the minute that explains the concept and a three-question check.
// API: /api/learner/watch-plan/ (apps/learner/watchplan.py). "Browse all topics"
// lists every concept of the course and searches YouTube only when one is opened.
import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { AnimatedBar, EYEBROW, EmptyState, H1, LoadingSkeleton, btn, ui } from '../components/ui';
import { API, getAll } from '../lib/api';
import { fmtNum, t } from '../lib/i18n';
import { QuizRunner } from '../pages/Courses';
import { MatchNote, SearchLinkCard, Thumbnail, VideoCard, fmtDuration, videosUrl } from '../videos/Videos';

const LANGUAGE_NAMES = new Set(['hi', 'ur', 'ta', 'te']);
const pct = (p) => (p === null || p === undefined ? null : Math.round(Number(p) * 100));

const REASON_TONE = {
    missed: 'bg-rose/10 text-rose-soft border-rose/20',
    exam: 'bg-accent/10 text-accent border-accent/20',
    weak: 'bg-violet/10 text-violet border-violet/20',
    start: 'bg-emerald/10 text-emerald border-emerald/20',
};
const REASON_ICON = { missed: 'bi-x-circle', exam: 'bi-mortarboard', weak: 'bi-activity', start: 'bi-flag' };

function reasonText(reason) {
    if (!reason) return '';
    if (reason.kind === 'missed') return t('watch.reason.missed', { count: reason.missed || 1 });
    if (reason.kind === 'exam') return t('watch.reason.exam', { marks: fmtNum(reason.marks || 0) });
    if (reason.kind === 'weak') return t('watch.reason.weak', { pct: fmtNum(pct(reason.mastery) || 0) });
    return t('watch.reason.start');
}

function ReasonChip({ reason }) {
    const kind = (reason && reason.kind) || 'start';
    const extra = kind === 'missed' && reason.marks ? ` · ${t('watch.reason.exam', { marks: fmtNum(reason.marks) })}` : '';
    return (
        <span className={`inline-flex items-center gap-1.5 text-xs font-medium px-2.5 py-1 rounded-full border ${REASON_TONE[kind] || REASON_TONE.start}`}
              data-testid="watch-reason">
            <i className={`bi ${REASON_ICON[kind] || 'bi-flag'}`} aria-hidden="true" />{reasonText(reason)}{extra}
        </span>
    );
}

function Moment({ item }) {
    const m = item.moment;
    if (!m) return null;
    if (!m.found) {
        return (
            <p className="text-xs text-ink-muted mt-2 flex items-start gap-1.5" data-testid="watch-moment">
                <i className="bi bi-info-circle mt-0.5" aria-hidden="true" />
                {m.no_captions ? t('watch.moment.noCaptions')
                    : m.language ? t('watch.moment.otherLanguage', { language: t(`watch.moment.languageNames.${LANGUAGE_NAMES.has(m.language) ? m.language : 'other'}`) })
                        : t('watch.moment.notNamed', { topic: item.topic })}
            </p>
        );
    }
    return (
        <div className="mt-3 rounded-2xl border border-violet/25 bg-violet/10 p-3" data-testid="watch-moment">
            <p className="text-sm font-semibold text-ink flex items-center gap-2">
                <i className="bi bi-skip-forward-fill text-violet" aria-hidden="true" />
                {t('watch.moment.range', { start: fmtDuration(m.start), end: fmtDuration(m.end) })}
            </p>
            {m.quote && <blockquote className="mt-1.5 text-xs text-ink-muted italic leading-relaxed break-words">“{m.quote}”</blockquote>}
        </div>
    );
}

function CheckResult({ item }) {
    if (!item.check) return null;
    const before = pct(item.mastery_before);
    const now = pct(item.mastery_now);
    const up = before !== null && now !== null && now > before;
    return (
        <p className="mt-3 text-sm rounded-2xl bg-emerald/10 border border-emerald/20 text-ink px-3 py-2 flex flex-wrap items-center gap-x-3 gap-y-1"
           data-testid="watch-check-result">
            <span><i className="bi bi-check2-circle text-emerald mr-1.5" aria-hidden="true" />{t('watch.check.score', { correct: fmtNum(item.check.correct), total: fmtNum(item.check.total) })}</span>
            {before !== null && now !== null && (
                <span className="text-ink-muted">
                    {t('watch.check.mastery', { before: fmtNum(before), now: fmtNum(now) })}
                    {up && <i className="bi bi-arrow-up-right text-emerald ml-1" aria-hidden="true" />}
                </span>
            )}
        </p>
    );
}

function WatchItem({ item, index, onItem, onCheck }) {
    const [busy, setBusy] = useState('');
    const [momentError, setMomentError] = useState('');
    const alive = useRef(true);
    useEffect(() => () => { alive.current = false; }, []);
    const act = async (action) => {
        setBusy(action);
        if (action === 'moment') setMomentError('');
        try {
            const res = await API.post(`/learner/watch-plan/items/${item.id}/${action}/`, {});
            if (action === 'check') onCheck(res);
            else onItem(res.item);
        } catch (e) {
            if (action === 'moment') { if (alive.current) setMomentError(e.message || t('watch.moment.failed')); }
            else ui.toast(e.message || t('watch.failed'), 'error');
        } finally { if (alive.current) setBusy(''); }
    };
    const v = item.video;
    const watched = item.status !== 'todo';
    // The accessible name starts with the visible label (WCAG 2.5.3 label in name).
    const playLabel = item.moment && item.moment.found && item.moment.start > 0
        ? t('watch.watchFrom', { start: fmtDuration(item.moment.start) }) : t('videos.watch');
    return (
        <li style={{ '--i': index }} className="glass rounded-3xl p-5" data-testid="watch-item">
            <div className="flex flex-wrap items-start justify-between gap-3 mb-3">
                <h2 className="font-display text-lg font-semibold flex items-center gap-3 min-w-0">
                    <span className={`w-8 h-8 shrink-0 rounded-xl flex items-center justify-center text-sm ${watched ? 'bg-emerald/15 text-emerald' : 'bg-accent/15 text-accent'}`} aria-hidden="true">
                        {watched ? <i className="bi bi-check-lg" /> : fmtNum(index + 1)}
                    </span>
                    <span className="break-words min-w-0">{item.topic}</span>
                    {watched && <span className="sr-only">{t('watch.watchedLabel')}</span>}
                </h2>
                <ReasonChip reason={item.reason} />
            </div>
            {v ? (
                <div className="flex flex-col sm:flex-row gap-4">
                    <Thumbnail video={v} />
                    <div className="min-w-0 flex-1">
                        <p className="text-sm font-semibold text-ink leading-snug break-words" lang={/[\u0980-\u09ff]/.test(v.title || '') ? 'bn' : undefined}>{v.title}</p>
                        <p className="text-xs text-ink-muted mt-0.5 truncate">{[v.channel, v.duration_seconds ? fmtDuration(v.duration_seconds) : ''].filter(Boolean).join(' · ')}</p>
                        <MatchNote video={v} />
                        <Moment item={item} />
                        {momentError && <p className="text-xs text-rose-soft mt-2" role="alert">{momentError}</p>}
                        <div className="flex flex-wrap items-center gap-2 mt-3">
                            <a href={item.watch_url} target="_blank" rel="noopener noreferrer" className={btn('primary', 'sm')}
                               aria-label={t('watch.playLabel', { label: playLabel, title: v.title })} data-testid="watch-play">
                                <i className="bi bi-play-fill" aria-hidden="true" />{playLabel}
                            </a>
                            {!item.moment && (
                                <button type="button" onClick={() => act('moment')} disabled={!!busy} className={btn('ghost', 'sm')} data-testid="watch-find-moment">
                                    {busy === 'moment' ? <><span className="spinner" aria-hidden="true" />{t('watch.moment.reading')}</> : <><i className="bi bi-search text-violet" aria-hidden="true" />{t('watch.moment.find', { topic: item.topic })}</>}
                                </button>
                            )}
                            {item.alternatives > 0 && (
                                <button type="button" onClick={() => act('swap')} disabled={!!busy} className={btn('ghost', 'sm')} data-testid="watch-swap">
                                    <i className="bi bi-arrow-repeat" aria-hidden="true" />{t('watch.another')}
                                </button>
                            )}
                        </div>
                    </div>
                </div>
            ) : (
                <SearchLinkCard payload={{ search_url: item.search_url, topic: item.topic, query: item.topic }} />
            )}
            <div className="mt-4 pt-4 border-t border-white/10 flex flex-wrap items-center gap-2">
                <button type="button" onClick={() => act('check')} disabled={!!busy || !item.concept} className={btn('ai', 'sm')} data-testid="watch-check">
                    {busy === 'check' ? <><span className="spinner" aria-hidden="true" />{t('watch.check.preparing')}</> : <><i className="bi bi-patch-question" aria-hidden="true" />{item.check ? t('watch.check.again') : t('watch.check.start')}</>}
                </button>
                {!watched && (
                    <button type="button" onClick={() => act('watched')} disabled={!!busy} className={btn('subtle', 'sm')} data-testid="watch-mark">
                        <i className="bi bi-check2" aria-hidden="true" />{t('watch.markWatched')}
                    </button>
                )}
                {watched && !item.check && <span className="text-xs text-emerald"><i className="bi bi-check2 mr-1" aria-hidden="true" />{t('watch.watchedLabel')}</span>}
            </div>
            <CheckResult item={item} />
        </li>
    );
}

const SORTS = ['match', 'views', 'newest'];

function sortVideos(videos, sort) {
    const list = [...(videos || [])];
    if (sort === 'views') list.sort((a, b) => (b.views || 0) - (a.views || 0));
    else if (sort === 'newest') list.sort((a, b) => String(b.published_at || '').localeCompare(String(a.published_at || '')));
    return list;
}

function BrowseTopic({ topic, courseId, language }) {
    const [open, setOpen] = useState(false);
    const [payload, setPayload] = useState(null);
    const [failed, setFailed] = useState(false);
    const [sort, setSort] = useState('match');
    const toggle = async () => {
        const next = !open;
        setOpen(next);
        if (!next || payload) return;
        setFailed(false);
        try { setPayload(await API.get(videosUrl({ courseId, concept: topic.id, language, shown: 6 }))); }
        catch { setFailed(true); }
    };
    const videos = useMemo(() => sortVideos(payload && payload.videos, sort), [payload, sort]);
    const panel = `browse-${topic.id}`;
    const m = pct(topic.mastery);
    return (
        <li className="rounded-2xl bg-white/[0.03] border border-white/10" data-testid="watch-topic">
            <button type="button" onClick={toggle} aria-expanded={open} aria-controls={panel}
                    className="w-full flex items-center gap-3 px-4 py-3 text-left hover:bg-white/5 rounded-2xl transition">
                <i className={`bi ${open ? 'bi-chevron-down' : 'bi-chevron-right'} text-ink-muted`} aria-hidden="true" />
                <span className="flex-1 min-w-0 truncate text-sm font-medium">{topic.name}</span>
                {topic.in_plan && <span className="text-[11px] px-2 py-0.5 rounded-full bg-accent/10 text-accent">{t('watch.browse.inPlan')}</span>}
                <span className="text-xs text-ink-muted shrink-0">{m === null ? t('watch.browse.notPractised') : t('watch.browse.mastery', { pct: fmtNum(m) })}</span>
            </button>
            {open && (
                <div id={panel} className="px-4 pb-4">
                    {!payload && !failed && <p className="text-xs text-ink-muted flex items-center gap-2" role="status"><span className="spinner" aria-hidden="true" />{t('watch.browse.searching')}</p>}
                    {failed && <p className="text-xs text-rose-soft" role="alert">{t('watch.failed')}</p>}
                    {payload && (payload.source !== 'youtube' || !videos.length) && <SearchLinkCard payload={payload} />}
                    {payload && payload.source === 'youtube' && videos.length > 0 && (
                        <>
                            <div className="flex items-center gap-2 mb-2" role="group" aria-label={t('watch.browse.sortLabel')}>
                                {SORTS.map(s => (
                                    <button key={s} type="button" onClick={() => setSort(s)} aria-pressed={sort === s}
                                            className={`text-xs px-2.5 py-1 rounded-full border transition ${sort === s ? 'bg-accent/15 text-accent border-accent/30' : 'border-white/10 text-ink-muted hover:text-ink'}`}>
                                        {t(`watch.browse.sort.${s}`)}
                                    </button>
                                ))}
                            </div>
                            <ul className="space-y-2" aria-label={t('videos.listLabel', { topic: topic.name })}>
                                {videos.map(v => <VideoCard key={v.id} video={v} courseId={courseId} />)}
                            </ul>
                        </>
                    )}
                </div>
            )}
        </li>
    );
}

export function WatchPlanPage({ courseId: routeCourseId }) {
    const [courses, setCourses] = useState(null);
    const [courseId, setCourseId] = useState(routeCourseId || '');
    const [data, setData] = useState(null);
    const [failed, setFailed] = useState('');
    const [building, setBuilding] = useState(false);
    const [language, setLanguage] = useState('auto');
    const [quiz, setQuiz] = useState(null);
    const alive = useRef(true);
    useEffect(() => { alive.current = true; return () => { alive.current = false; }; }, []);

    useEffect(() => {
        getAll('/courses/').then(list => {
            if (!alive.current) return;
            setCourses(list);
            if (!routeCourseId && list.length) setCourseId(String(list[0].id));
        }).catch(() => { if (alive.current) setCourses([]); });
    }, [routeCourseId]);

    const load = useCallback(() => {
        if (!courseId) return Promise.resolve();
        return API.get(`/learner/watch-plan/?course=${encodeURIComponent(courseId)}`)
            .then(d => { if (alive.current) { setData(d); setFailed(''); if (d.plan) setLanguage(d.plan.language || 'auto'); } })
            .catch(e => { if (alive.current) setFailed(e.message || t('watch.failed')); });
    }, [courseId]);
    useEffect(() => { setData(null); load(); }, [load]);

    const build = async () => {
        setBuilding(true);
        try {
            const d = await API.post('/learner/watch-plan/', { course: courseId, language });
            if (alive.current) setData(d);
        } catch (e) { ui.toast(e.message || t('watch.failed'), 'error'); }
        finally { if (alive.current) setBuilding(false); }
    };
    const updateItem = (item) => setData(d => (d && d.plan ? {
        ...d, plan: { ...d.plan, items: d.plan.items.map(i => (i.id === item.id ? item : i)) },
    } : d));
    const startCheck = (res) => {
        if (res.item) updateItem(res.item);
        if (res.quiz) setQuiz(res.quiz);
        else if (res.reader) window.location.hash = `#/read/${res.reader.document}?page=${res.reader.page || 1}`;
    };

    const course = (data && data.course) || (courses || []).find(c => String(c.id) === String(courseId));
    if (quiz) {
        return <QuizRunner quizId={quiz.id} exitLabel={t('watch.backToPlan')} onExit={() => { setQuiz(null); load(); }} />;
    }

    const header = (
        <header>
            {routeCourseId && course && (
                <a href={`#/courses/${courseId}`} className="text-sm text-ink-muted hover:text-ink transition inline-flex items-center gap-2 mb-4">
                    <i className="bi bi-arrow-left" aria-hidden="true" />{t('watch.backToCourse', { code: course.code || course.title })}
                </a>
            )}
            <p className={EYEBROW}><i className="bi bi-play-btn mr-1.5" aria-hidden="true" />{t('watch.eyebrow')}{course && course.code ? ` · ${course.code}` : ''}</p>
            <h1 className={H1}>{t('watch.title')}</h1>
            <p className="text-ink-muted mt-2 max-w-2xl">{t('watch.subtitle')}</p>
        </header>
    );
    const picker = !routeCourseId && courses && courses.length > 1 && (
        <label className="flex items-center gap-3 text-sm">
            <span className="text-ink-muted">{t('watch.course')}</span>
            <select value={courseId} onChange={e => setCourseId(e.target.value)} className="bg-white/5 border border-white/10 rounded-xl px-3 py-2 text-ink">
                {courses.map(c => <option key={c.id} value={c.id}>{c.code ? `${c.code} · ${c.title}` : c.title}</option>)}
            </select>
        </label>
    );
    const languagePicker = (
        <label className="flex items-center gap-2 text-xs text-ink-muted">
            {t('watch.language')}
            <select value={language} onChange={e => setLanguage(e.target.value)} className="bg-white/5 border border-white/10 rounded-lg px-2 py-1.5 text-ink text-xs" data-testid="watch-language">
                <option value="auto">{t('watch.languages.en')}</option>
                <option value="bn">{t('watch.languages.bn')}</option>
            </select>
        </label>
    );
    const buildButton = (label, kind = 'ai') => (
        <button type="button" onClick={build} disabled={building} className={btn(kind)} data-testid="watch-build">
            {building ? <><span className="spinner" aria-hidden="true" />{t('watch.building')}</> : <><i className={`bi ${kind === 'ai' ? 'bi-stars' : 'bi-arrow-clockwise'}`} aria-hidden="true" />{label}</>}
        </button>
    );

    if (courses && !courses.length) {
        return <div className="space-y-6">{header}<EmptyState icon="bi-collection" title={t('watch.noCourses')} desc={t('watch.noCoursesDesc')} action={<a href="#/courses" className={btn('primary')}>{t('common.courses')}</a>} /></div>;
    }
    if (failed) return <div className="space-y-6">{header}{picker}<EmptyState icon="bi-exclamation-triangle" title={t('watch.failed')} desc={failed} /></div>;
    if (!data) return <div className="space-y-6">{header}{picker}<LoadingSkeleton /></div>;

    const { plan, topics } = data;
    const progress = plan ? plan.progress : null;
    return (
        <div className="space-y-6">
            {header}
            {picker}
            {!plan && (
                <section className="glass rounded-3xl p-6 space-y-5" aria-labelledby="watch-how">
                    <h2 id="watch-how" className="font-display text-xl font-semibold">{t('watch.how.title')}</h2>
                    <ul className="grid gap-3 sm:grid-cols-3">
                        {[['bi-x-circle', 'text-rose-soft', 'missed'], ['bi-mortarboard', 'text-accent', 'exam'], ['bi-journal-text', 'text-violet', 'notes']].map(([icon, tone, key]) => (
                            <li key={key} className="rounded-2xl bg-white/5 border border-white/10 p-4 text-sm">
                                <i className={`bi ${icon} ${tone} text-lg`} aria-hidden="true" />
                                <p className="font-semibold mt-2">{t(`watch.how.${key}`)}</p>
                                <p className="text-ink-muted text-xs mt-1 leading-relaxed">{t(`watch.how.${key}Desc`)}</p>
                            </li>
                        ))}
                    </ul>
                    {topics.length ? (
                        <div className="flex flex-wrap items-center gap-3">
                            {buildButton(t('watch.build'))}
                            {languagePicker}
                            {building && <span className="text-xs text-ink-muted" role="status">{t('watch.buildingHint')}</span>}
                        </div>
                    ) : (
                        <p className="text-sm text-ink-muted">{t('watch.noTopics')}</p>
                    )}
                </section>
            )}
            {plan && (
                <section aria-labelledby="watch-plan-heading" className="space-y-4">
                    <div className="glass rounded-3xl p-5 flex flex-col md:flex-row md:items-center gap-4">
                        <div className="flex-1 min-w-0">
                            <h2 id="watch-plan-heading" className="font-display text-lg font-semibold">{t('watch.yourPlan')}</h2>
                            {progress.total > 0 && (
                                <>
                                    <p className="text-sm text-ink-muted mt-1" data-testid="watch-progress">{t('watch.progress', { done: fmtNum(progress.done), total: fmtNum(progress.total), minutes: fmtNum(progress.minutes) })}</p>
                                    <div className="mt-2" role="progressbar" aria-valuemin={0} aria-valuemax={progress.total} aria-valuenow={progress.done} aria-label={t('watch.progressLabel')}>
                                        <AnimatedBar value={progress.total ? (100 * progress.done) / progress.total : 0} tone="emerald" />
                                    </div>
                                </>
                            )}
                        </div>
                        <div className="flex flex-wrap items-center gap-3">
                            {languagePicker}
                            {buildButton(t('watch.refresh'), 'ghost')}
                        </div>
                    </div>
                    {building && <p className="text-xs text-ink-muted" role="status">{t('watch.buildingHint')}</p>}
                    {plan.items.length ? (
                        <ol className="space-y-4 stagger" aria-label={t('watch.yourPlan')}>
                            {plan.items.map((item, i) => <WatchItem key={item.id} item={item} index={i} onItem={updateItem} onCheck={startCheck} />)}
                        </ol>
                    ) : (
                        <EmptyState icon="bi-trophy" title={t('watch.nothingToFix')} desc={t('watch.nothingToFixDesc')} />
                    )}
                </section>
            )}
            {topics.length > 0 && (
                <section className="space-y-3" aria-labelledby="watch-browse">
                    <div>
                        <h2 id="watch-browse" className="font-display text-lg font-semibold">{t('watch.browse.title')}</h2>
                        <p className="text-xs text-ink-muted mt-1">{t('watch.browse.subtitle', { count: topics.length })}</p>
                    </div>
                    <ul className="space-y-2" data-testid="watch-topics">
                        {topics.map(topic => <BrowseTopic key={topic.id} topic={topic} courseId={courseId} language={language} />)}
                    </ul>
                </section>
            )}
        </div>
    );
}
