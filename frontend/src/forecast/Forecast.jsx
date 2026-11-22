// #/forecast/<course>: the past-paper exam forecast. The student uploads past exam papers;
// StudyMate splits them into questions with marks, links every question to the concepts of
// the course's own material and ranks the concepts by "likely to cost you marks"
// (marks share across the papers, newer papers weigh more, x (1 - mastery)). Each concept
// opens the past questions behind it; "Practise these" builds a quiz modelled on them.
import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { AnimatedBar, EYEBROW, EmptyState, FIELD, H1, ICON_BTN_DANGER, LABEL, LoadingSkeleton, btn, ui } from '../components/ui';
import { API, getAll } from '../lib/api';
import { fmtNum, t } from '../lib/i18n';
import { bandOf, pctText } from '../learner/ConceptMap';
import { mapLink } from '../learner/insight';
import { vivaLink } from '../viva/links';
import { VideoSuggestButton } from '../videos/Videos';
import { ExampleCard } from '../pages/Landing';
import './forecast.css';

const ACCEPT = '.pdf,.docx,.txt';
const BUSY = new Set(['pending', 'processing']);
const RISK = {
    high: { cls: 'fc-risk-high', icon: 'bi-exclamation-triangle-fill' },
    medium: { cls: 'fc-risk-medium', icon: 'bi-exclamation-circle' },
    low: { cls: 'fc-risk-low', icon: 'bi-check-circle' },
};

const pct1 = (share) => `${fmtNum(Math.round((Number(share) || 0) * 1000) / 10)}%`;
const paperLabel = (p) => [fmtNum(p.year, { useGrouping: false }), p.term].filter(Boolean).join(' ');
const questionLabel = (q) => t('forecast.row.question', { label: paperLabel(q), number: q.number });

export function RiskBadge({ band }) {
    const risk = RISK[band] || RISK.low;
    return (
        <span className={`fc-risk ${risk.cls}`}>
            <i className={`bi ${risk.icon}`} aria-hidden="true" />{t('forecast.risk.' + (RISK[band] ? band : 'low'))}
        </span>
    );
}

function PaperUpload({ courseId, onUploaded }) {
    const [file, setFile] = useState(null);
    const [over, setOver] = useState(false);
    const [year, setYear] = useState(() => String(new Date().getFullYear() - 1));
    const [term, setTerm] = useState('');
    const [busy, setBusy] = useState(false);
    const [error, setError] = useState('');
    const inputRef = useRef(null);

    const pick = (f) => { if (f) { setFile(f); setError(''); } };
    const submit = async (e) => {
        e.preventDefault();
        if (!file) { setError(t('forecast.upload.chooseFile')); return; }
        setBusy(true); setError('');
        try {
            const fd = new FormData();
            fd.append('course', courseId);
            fd.append('year', year);
            fd.append('term', term.trim());
            fd.append('file', file);
            const paper = await API.upload('/learner/papers/', fd);
            if (paper) {
                ui.toast(t('forecast.upload.done', { label: paperLabel(paper) }), 'success');
                setFile(null); setTerm('');
                if (inputRef.current) inputRef.current.value = '';
                onUploaded(paper);
            }
        } catch (err) { setError(err.message); }
        finally { setBusy(false); }
    };

    return (
        <form onSubmit={submit} className="space-y-4" aria-labelledby="fc-upload-h">
            <h3 id="fc-upload-h" className="font-display text-lg font-semibold">{t('forecast.upload.title')}</h3>
            {error && <div className="px-4 py-3 rounded-xl bg-rose/10 border border-rose/20 text-rose text-sm" role="alert">{error}</div>}
            <label onDragOver={e => { e.preventDefault(); setOver(true); }} onDragLeave={() => setOver(false)}
                   onDrop={e => { e.preventDefault(); setOver(false); pick(e.dataTransfer.files[0]); }}
                   className={`flex flex-col items-center justify-center text-center gap-2 p-6 rounded-2xl border-2 border-dashed cursor-pointer transition ${over ? 'border-accent bg-accent/5' : 'border-white/15 hover:border-white/30'}`}>
                <input ref={inputRef} type="file" className="sr-only" accept={ACCEPT} onChange={e => pick(e.target.files[0])} data-testid="paper-file" />
                <span className="w-11 h-11 rounded-2xl bg-accent/10 text-accent flex items-center justify-center"><i className={`bi ${file ? 'bi-file-earmark-check' : 'bi-cloud-arrow-up'} text-xl`} aria-hidden="true" /></span>
                {file ? <span className="font-medium break-all">{file.name}</span> : <span className="font-medium">{t('forecast.upload.drop')}</span>}
                <span className="text-xs text-ink-muted">{t('forecast.upload.types')}</span>
            </label>
            <div className="grid grid-cols-[7rem_minmax(0,1fr)] gap-3">
                <div>
                    <label htmlFor="fc-year" className={LABEL}>{t('forecast.upload.year')}</label>
                    <input id="fc-year" type="number" inputMode="numeric" min="1950" max={new Date().getFullYear() + 1} required
                           value={year} onChange={e => setYear(e.target.value)} className={FIELD} />
                </div>
                <div>
                    <label htmlFor="fc-term" className={LABEL}>{t('forecast.upload.term')}</label>
                    <input id="fc-term" maxLength={100} value={term} onChange={e => setTerm(e.target.value)} className={FIELD}
                           placeholder={t('forecast.upload.termPlaceholder')} />
                </div>
            </div>
            <button type="submit" disabled={busy || !file} className={btn('primary') + ' w-full'}>
                {busy ? <><span className="spinner" aria-hidden="true" />{t('forecast.upload.uploading')}</> : <><i className="bi bi-upload" aria-hidden="true" />{t('forecast.upload.submit')}</>}
            </button>
        </form>
    );
}

function PaperRow({ paper, onRemove, onRetry }) {
    const label = paperLabel(paper);
    let status;
    if (BUSY.has(paper.status)) {
        status = <span className="inline-flex items-center gap-2 text-ink-muted"><span className="spinner" aria-hidden="true" />{t(paper.status === 'pending' ? 'forecast.paper.pending' : 'forecast.paper.processing')}</span>;
    } else if (paper.status === 'failed') {
        status = (
            <span className="inline-flex flex-wrap items-center gap-2 text-rose">
                <i className="bi bi-x-circle" aria-hidden="true" />{paper.status_message || t('forecast.paper.failed')}
                <button type="button" onClick={() => onRetry(paper)} className="text-accent hover:underline">{t('forecast.paper.retry')}</button>
            </span>
        );
    } else {
        status = <span className="text-ink-muted">{t('forecast.paper.ready', { count: paper.question_count, marks: fmtNum(paper.total_marks) })}</span>;
    }
    return (
        <li className="flex items-start gap-3 py-3" data-testid="paper-row">
            <span className="w-9 h-9 shrink-0 rounded-xl bg-white/5 flex items-center justify-center text-ink-muted"><i className="bi bi-file-earmark-text" aria-hidden="true" /></span>
            <div className="min-w-0 flex-1">
                <p className="font-medium">{label}</p>
                <p className="text-xs text-ink-muted break-all">{paper.filename}</p>
                <p className="text-sm mt-1" role={BUSY.has(paper.status) ? 'status' : undefined}>{status}</p>
            </div>
            <button type="button" onClick={() => onRemove(paper)} className={ICON_BTN_DANGER} aria-label={t('forecast.paper.remove', { label })}>
                <i className="bi bi-trash3" aria-hidden="true" />
            </button>
        </li>
    );
}

function HeatStrip({ concepts }) {
    const total = concepts.reduce((s, c) => s + c.weight, 0) || 1;
    return (
        <div className="fc-heat" aria-hidden="true">
            {concepts.map(c => <span key={c.id} className={`fc-heat-cell fc-heat-${c.band}`} style={{ width: `${(c.weight / total) * 100}%` }} title={c.name} />)}
        </div>
    );
}

function QuestionList({ questions, more, courseId }) {
    return (
        <ul className="space-y-2">
            {questions.map(q => (
                <li key={q.id} className="rounded-xl bg-white/5 px-3 py-2">
                    <p className="text-xs text-ink-muted flex flex-wrap gap-x-3">
                        <span className="font-mono">{questionLabel(q)}</span>
                        {q.marks != null && <span>{t('forecast.row.marks', { count: q.marks })}</span>}
                    </p>
                    <p className="text-sm mt-1">{q.text}</p>
                    {courseId && (
                        <a href={`#/mark/${courseId}?q=${q.id}`} className="mt-1.5 inline-flex items-center gap-1 text-xs font-medium text-violet hover:underline">
                            <i className="bi bi-pen" aria-hidden="true" />{t('marking.answerIt')}
                        </a>
                    )}
                </li>
            ))}
            {more > 0 && <li className="text-xs text-ink-muted">{t('forecast.row.more', { count: more })}</li>}
        </ul>
    );
}

const MASTERY_TONE = { mastered: 'emerald', learning: 'accent', weak: 'rose', unknown: 'rose' };

function MiniBar({ label, value, text, tone }) {
    return (
        <div className="min-w-0">
            <p className="flex justify-between gap-2 text-[11px] text-ink-muted"><span>{label}</span><span className="text-ink font-medium">{text}</span></p>
            <div className="mt-1"><AnimatedBar value={value} tone={tone} /></div>
        </div>
    );
}

function ConceptRow({ row, rank, total, maxWeight, papers, courseId, open, onToggle, onPractise, practising }) {
    const panelId = `fc-q-${row.id}`;
    const last = row.last_seen && row.last_seen.year ? paperLabel(row.last_seen) : '';
    const band = bandOf(row.mastery);
    return (
        <li className={`glass rounded-2xl p-4 transition ${open ? 'ring-1 ring-white/10' : ''}`} style={{ '--i': Math.min(rank, 12) }} data-testid="forecast-concept">
            <div className="grid grid-cols-[2rem_minmax(0,1fr)_auto] md:grid-cols-[2rem_minmax(0,1fr)_15rem_6.5rem] gap-x-3 md:gap-x-5 gap-y-3 items-start md:items-center">
                <span className="fc-rank" aria-hidden="true">{fmtNum(rank)}</span>
                <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
                        <h3 className="font-semibold text-base leading-snug">{row.name}</h3>
                        <RiskBadge band={row.band} />
                    </div>
                    <p className="text-xs text-ink-muted mt-1">
                        {t('forecast.row.frequency', { count: row.frequency, total: papers })}
                        {last && <> · {t('forecast.row.lastSeen', { label: last })}</>}
                    </p>
                    <button type="button" onClick={onToggle} aria-expanded={open} aria-controls={panelId}
                            className="mt-1.5 inline-flex items-center gap-1 text-xs font-medium text-accent hover:underline">
                        {t(open ? 'forecast.row.hideQuestions' : 'forecast.row.showQuestions', { count: row.question_count })}
                        <i className={`bi ${open ? 'bi-chevron-up' : 'bi-chevron-down'}`} aria-hidden="true" />
                    </button>
                </div>
                <div className="col-span-3 row-start-2 md:col-span-1 md:row-start-1 md:col-start-3 grid grid-cols-2 md:grid-cols-1 gap-x-4 gap-y-2">
                    <MiniBar label={t('forecast.row.share')} text={pct1(row.weight)} tone="neutral"
                             value={maxWeight > 0 ? (row.weight / maxWeight) * 100 : 0} />
                    <MiniBar label={t('forecast.row.mastery')} text={`${pctText(row.mastery)} · ${t('learner.band.' + band)}`}
                             tone={MASTERY_TONE[band]} value={row.mastery * 100} />
                </div>
                {total > 0 ? (
                    <p className="text-right leading-tight" title={t('forecast.row.riskMarks', { marks: fmtNum(row.risk_marks) })}>
                        <span className={`block font-display text-2xl font-semibold ${row.band === 'high' ? 'text-rose-soft' : 'text-ink'}`}>{fmtNum(row.risk_marks)}</span>
                        <span className="block text-[11px] text-ink-muted">{t('forecast.row.atRiskShort')}</span>
                    </p>
                ) : <span />}
            </div>
            {open && (
                <div id={panelId} className="mt-4 pt-4 border-t border-white/10 space-y-4 fade-in md:pl-[3.25rem]">
                    {total > 0 && <p className="text-xs text-ink-muted">{t('forecast.row.shareValue', { pct: pct1(row.weight), marks: fmtNum(row.expected_marks) })}</p>}
                    <QuestionList questions={row.questions} more={row.question_count - row.questions.length} courseId={courseId} />
                    <div className="flex flex-wrap items-center gap-2">
                        <button type="button" onClick={() => onPractise([row.id])} disabled={practising} className={btn('ai', 'sm')}>
                            <i className="bi bi-stars" aria-hidden="true" />{t('forecast.row.practise')}
                        </button>
                        {(row.band === 'high' || row.band === 'medium') && (
                            <VideoSuggestButton courseId={courseId} concept={row.id} label={t('videos.watchAVideo')} icon="bi-play-btn"
                                                buttonClass={btn('ghost', 'sm')} testId="forecast-video" />
                        )}
                        <a href={mapLink(courseId, row.id)} className={btn('ghost', 'sm')}><i className="bi bi-diagram-3" aria-hidden="true" />{t('forecast.row.onMap')}</a>
                        <a href={`#/teach/${row.id}`} className={btn('ghost', 'sm')}><i className="bi bi-chat-square-quote" aria-hidden="true" />{t('forecast.row.teach')}</a>
                    </div>
                </div>
            )}
        </li>
    );
}

/** "≈ 29.2 of 60 marks at risk" with the number set large, in any language's word order. */
function AtRisk({ marks, total }) {
    const MARK = '\u0000';
    const [before, after] = t('forecast.summary.atRisk', { marks: MARK, total: fmtNum(total) }).split(MARK);
    return (
        <p data-testid="at-risk" className="flex flex-wrap items-baseline gap-x-2">
            {before.trim() && <><span className="font-display text-4xl md:text-5xl text-ink-muted leading-none">{before.trim()}</span>{' '}</>}
            <span className="font-display text-6xl md:text-7xl font-semibold text-rose-soft leading-none tabular-nums">{fmtNum(marks)}</span>
            {' '}<span className="text-lg text-ink">{(after || '').trim()}</span>
        </p>
    );
}

function RiskLegend({ concepts }) {
    const count = (band) => concepts.filter(c => c.band === band).length;
    return (
        <ul className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-ink-muted" aria-label={t('forecast.legend')}>
            {['high', 'medium', 'low'].map(band => (
                <li key={band} className="inline-flex items-center gap-1.5">
                    <span className={`w-2.5 h-2.5 rounded-full fc-heat-${band}`} aria-hidden="true" />
                    {t('forecast.legendItem', { label: t('forecast.risk.' + band), count: count(band) })}
                </li>
            ))}
        </ul>
    );
}

const TOP = 8;

function EmptyForecast() {
    return (
        <div className="glass rounded-3xl p-6 md:p-8 grid md:grid-cols-[minmax(0,1fr)_minmax(0,1fr)] gap-8 items-center" data-testid="forecast-empty">
            <div className="space-y-4">
                <span className="w-12 h-12 rounded-2xl bg-accent/10 text-accent flex items-center justify-center"><i className="bi bi-graph-up-arrow text-xl" aria-hidden="true" /></span>
                <h2 className="font-display text-2xl font-semibold">{t('forecast.empty.title')}</h2>
                <p className="text-ink-muted">{t('forecast.empty.desc')}</p>
                <ol className="space-y-3 text-sm">
                    {['step1', 'step2', 'step3'].map((k, i) => (
                        <li key={k} className="flex gap-3">
                            <span className="w-6 h-6 shrink-0 rounded-lg bg-white/5 font-mono text-xs flex items-center justify-center text-accent">{i + 1}</span>
                            <span>{t('forecast.empty.' + k)}</span>
                        </li>
                    ))}
                </ol>
            </div>
            <ExampleCard caption={t('forecast.empty.example')} />
        </div>
    );
}

export function ForecastPage({ courseId: routeCourseId }) {
    const [courses, setCourses] = useState(null);
    const [courseId, setCourseId] = useState(routeCourseId || '');
    const [papers, setPapers] = useState(null);
    const [data, setData] = useState(null);
    const [failed, setFailed] = useState(false);
    const [open, setOpen] = useState(() => new Set());
    const [practising, setPractising] = useState(false);
    const [showAll, setShowAll] = useState(false);
    const alive = useRef(true);

    useEffect(() => { alive.current = true; return () => { alive.current = false; }; }, []);
    useEffect(() => {
        getAll('/courses/').then(list => {
            if (!alive.current) return;
            setCourses(list);
            if (!routeCourseId && list.length) setCourseId(String(list[0].id));
        }).catch(() => { if (alive.current) setCourses([]); });
    }, [routeCourseId]);

    const load = useCallback((quiet) => {
        if (!courseId) return Promise.resolve();
        if (!quiet) { setData(null); setPapers(null); setFailed(false); }
        const q = encodeURIComponent(courseId);
        return Promise.all([API.get(`/learner/papers/?course=${q}`), API.get(`/learner/forecast/?course=${q}`)])
            .then(([p, f]) => { if (alive.current) { setPapers((p && p.results) || []); setData(f); } })
            .catch(() => { if (alive.current && !quiet) setFailed(true); });
    }, [courseId]);
    useEffect(() => { load(false); }, [load]);

    // While a paper is being split, check again every few seconds.
    const busy = (papers || []).some(p => BUSY.has(p.status));
    useEffect(() => {
        if (!busy) return undefined;
        const timer = setInterval(() => { load(true); }, 3000);
        return () => clearInterval(timer);
    }, [busy, load]);
    // The papers and the forecast are fetched side by side: a paper that became ready
    // between the two showed as ready over a forecast still without it, and the polling
    // stopped there. Once nothing is busy any more, fetch the forecast once again.
    const wasBusy = useRef(false);
    useEffect(() => {
        if (wasBusy.current && !busy) load(true);
        wasBusy.current = busy;
    }, [busy, load]);

    const course = useMemo(() => (courses || []).find(c => String(c.id) === String(courseId)), [courses, courseId]);

    const removePaper = async (paper) => {
        const label = paperLabel(paper);
        const ok = await ui.confirm({ title: t('forecast.paper.removeTitle'), body: t('forecast.paper.removeBody', { label }), confirmLabel: t('common.delete'), danger: true });
        if (!ok) return;
        try { await API.delete(`/learner/papers/${paper.id}/`); ui.toast(t('forecast.paper.removed'), 'success'); load(true); }
        catch (e) { ui.toast(e.message, 'error'); }
    };
    const retryPaper = async (paper) => {
        try { await API.post(`/learner/papers/${paper.id}/reprocess/`, {}); load(true); }
        catch (e) { ui.toast(e.message, 'error'); }
    };
    const practise = async (concepts) => {
        setPractising(true);
        try {
            const body = { course: courseId };
            if (concepts) body.concepts = concepts;
            const result = await API.post('/learner/forecast/practice/', body);
            if (result && result.quiz) {
                ui.toast(t(result.method === 'generated' ? 'forecast.practice.generated' : 'forecast.practice.past', { count: result.quiz.question_count }), 'success');
                window.location.hash = `#/quizzes/${result.quiz.id}`;
            }
        } catch (e) { ui.toast(e.message, 'error'); }
        finally { if (alive.current) setPractising(false); }
    };
    const toggle = (id) => setOpen(prev => { const next = new Set(prev); if (next.has(id)) next.delete(id); else next.add(id); return next; });

    const header = (
        <header>
            {routeCourseId && course && (
                <a href={`#/courses/${courseId}`} className="text-sm text-ink-muted hover:text-ink transition inline-flex items-center gap-2 mb-4">
                    <i className="bi bi-arrow-left" aria-hidden="true" />{t('forecast.backToCourse', { code: course.code || course.title })}
                </a>
            )}
            <p className={EYEBROW}>{t('forecast.eyebrow')}{course && course.code ? ` · ${course.code}` : ''}</p>
            <h1 className={H1}>{t('forecast.title')}</h1>
            <p className="text-ink-muted mt-2">{t('forecast.subtitle')}</p>
        </header>
    );
    if (courses === null) return <div className="space-y-6 page-enter">{header}<LoadingSkeleton /></div>;
    if (!courses.length) return <div className="space-y-6 page-enter">{header}<EmptyState icon="bi-journal-bookmark" title={t('forecast.noCourses')} desc={t('forecast.noCoursesDesc')} action={<a href="#/courses" className={btn('primary')}>{t('forecast.goToCourses')}</a>} /></div>;
    if (routeCourseId && !course) return <div className="space-y-6 page-enter">{header}<EmptyState icon="bi-journal-x" title={t('forecast.courseNotFound')} action={<a href="#/forecast" className={btn('primary')}>{t('forecast.chooseCourse')}</a>} /></div>;

    const concepts = (data && data.concepts) || [];
    const unlinked = data && data.unlinked;
    const ready = (papers || []).filter(p => p.status === 'ready').length;
    const maxWeight = concepts.reduce((m, c) => Math.max(m, c.weight), 0);
    const years = (data && data.years) || [];
    const yearsText = years.length ? (years.length > 1 ? `${fmtNum(years[0], { useGrouping: false })}–${fmtNum(years[years.length - 1], { useGrouping: false })}` : fmtNum(years[0], { useGrouping: false })) : '';

    return (
        <div className="space-y-6 page-enter">
            {header}
            {!routeCourseId && (
                <div className="sm:w-80">
                    <label htmlFor="fc-course" className={LABEL}>{t('forecast.course')}</label>
                    <select id="fc-course" value={courseId} onChange={e => { setOpen(new Set()); setShowAll(false); setCourseId(e.target.value); }} className={FIELD}>
                        {courses.map(c => <option key={c.id} value={c.id}>{c.code ? `${c.code} · ${c.title}` : c.title}</option>)}
                    </select>
                </div>
            )}
            {failed && <EmptyState icon="bi-exclamation-circle" title={t('forecast.loadFailed')} action={<button type="button" onClick={() => load(false)} className={btn('primary')}>{t('common.reload')}</button>} />}
            {!failed && (papers === null || data === null) && <LoadingSkeleton />}
            {!failed && papers !== null && data !== null && (
                <div className="grid grid-cols-1 lg:grid-cols-[minmax(0,1fr)_360px] gap-6 items-start">
                    <section className={ready ? 'space-y-4 min-w-0' : 'space-y-4 min-w-0 order-2 lg:order-1'} aria-labelledby={ready ? 'fc-rank-h' : undefined}>
                        {ready === 0 ? <EmptyForecast /> : (
                            <>
                                <div className="glass rounded-3xl p-6 space-y-5 relative overflow-hidden">
                                    <div className="flex flex-col md:flex-row md:items-end justify-between gap-5">
                                        <div className="min-w-0">
                                            <h2 id="fc-rank-h" className="text-sm font-medium text-ink-muted mb-2">{t('forecast.ranking.title')}</h2>
                                            {data.typical_total > 0
                                                ? <AtRisk marks={data.at_risk_marks} total={data.typical_total} />
                                                : <p className="font-display text-3xl font-semibold">{t('forecast.ranking.title')}</p>}
                                            <p className="text-sm text-ink-muted mt-3">
                                                {t('forecast.summary.papers', { count: data.papers, years: yearsText })} · {t('forecast.summary.questions', { count: data.questions })}
                                            </p>
                                        </div>
                                        {concepts.length > 0 && (
                                            <div className="flex flex-wrap gap-2 shrink-0">
                                                <button type="button" onClick={() => practise(null)} disabled={practising} className={btn('ai')} data-testid="practise-these">
                                                    {practising ? <><span className="spinner" aria-hidden="true" />{t('forecast.practice.building')}</> : <><i className="bi bi-stars" aria-hidden="true" />{t('forecast.practice.button')}</>}
                                                </button>
                                                <a href={vivaLink(courseId)} className={btn('ghost')} data-testid="forecast-viva"><i className="bi bi-mic" aria-hidden="true" />{t('viva.rehearseRisky')}</a>
                                            </div>
                                        )}
                                    </div>
                                    {concepts.length > 0 && (
                                        <div className="space-y-2">
                                            <HeatStrip concepts={concepts} />
                                            <RiskLegend concepts={concepts} />
                                        </div>
                                    )}
                                    <p className="text-xs text-ink-muted">{t('forecast.ranking.hint')}</p>
                                </div>
                                {concepts.length === 0 && (
                                    <EmptyState icon="bi-diagram-3" title={t('forecast.noConcepts')} desc={t('forecast.noConceptsDesc')}
                                                action={<a href={`#/courses/${courseId}`} className={btn('primary')}>{t('forecast.openCourse')}</a>} />
                                )}
                                <ol className="space-y-3 stagger" aria-labelledby="fc-rank-h">
                                    {(showAll ? concepts : concepts.slice(0, TOP)).map((row, i) => (
                                        <ConceptRow key={row.id} row={row} rank={i + 1} total={data.typical_total} maxWeight={maxWeight} papers={data.papers} courseId={courseId}
                                                    open={open.has(row.id)} onToggle={() => toggle(row.id)} onPractise={practise} practising={practising} />
                                    ))}
                                </ol>
                                {concepts.length > TOP && (
                                    <button type="button" onClick={() => setShowAll(v => !v)} aria-expanded={showAll} className={btn('ghost') + ' w-full'} data-testid="forecast-all">
                                        <i className={`bi ${showAll ? 'bi-chevron-up' : 'bi-chevron-down'}`} aria-hidden="true" />
                                        {showAll ? t('forecast.list.showTop', { count: TOP }) : t('forecast.list.showAll', { count: concepts.length })}
                                    </button>
                                )}
                                {unlinked && unlinked.count > 0 && (
                                    <section className="glass rounded-3xl p-5 space-y-3" aria-labelledby="fc-unlinked-h" data-testid="forecast-unlinked">
                                        <h2 id="fc-unlinked-h" className="font-display text-xl font-semibold flex items-center gap-2"><i className="bi bi-question-diamond text-ink-muted" aria-hidden="true" />{t('forecast.unlinked.title')}</h2>
                                        <p className="text-sm text-ink-muted">{t('forecast.unlinked.desc', { pct: pct1(unlinked.weight) })}</p>
                                        <QuestionList questions={unlinked.questions} more={unlinked.count - unlinked.questions.length} />
                                    </section>
                                )}
                            </>
                        )}
                    </section>
                    <aside className={ready ? 'glass rounded-3xl p-5 space-y-5' : 'glass rounded-3xl p-5 space-y-5 order-1 lg:order-2'} aria-labelledby="fc-papers-h">
                        <div>
                            <h2 id="fc-papers-h" className="font-display text-xl font-semibold">{t('forecast.papers.title')}</h2>
                            <p className="text-sm text-ink-muted mt-1">{t('forecast.papers.count', { count: papers.length })}</p>
                        </div>
                        {papers.length > 0 && (
                            <ul className="divide-y divide-white/10" aria-label={t('forecast.papers.title')}>
                                {papers.map(p => <PaperRow key={p.id} paper={p} onRemove={removePaper} onRetry={retryPaper} />)}
                            </ul>
                        )}
                        <PaperUpload courseId={courseId} onUploaded={() => load(true)} />
                    </aside>
                </div>
            )}
        </div>
    );
}
