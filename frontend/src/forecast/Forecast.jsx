// #/forecast/<course>: the past-paper exam forecast. The student uploads past exam papers;
// StudyMate splits them into questions with marks, links every question to the concepts of
// the course's own material and ranks the concepts by "likely to cost you marks"
// (marks share across the papers, newer papers weigh more, x (1 - mastery)). Each concept
// opens the past questions behind it; "Practise these" builds a quiz modelled on them.
import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { AnimatedBar, EYEBROW, EmptyState, FIELD, H1, ICON_BTN_DANGER, LABEL, LoadingSkeleton, btn, ui } from '../components/ui';
import { API, getAll } from '../lib/api';
import { fmtNum, t } from '../lib/i18n';
import { BandBadge, bandOf, pctText } from '../learner/ConceptMap';
import { mapLink } from '../learner/insight';
import { vivaLink } from '../viva/links';
import { VideoSuggestButton } from '../videos/Videos';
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

function ConceptRow({ row, rank, total, maxWeight, papers, courseId, open, onToggle, onPractise, practising }) {
    const panelId = `fc-q-${row.id}`;
    const last = row.last_seen && row.last_seen.year ? paperLabel(row.last_seen) : '';
    return (
        <li className="glass rounded-2xl p-4" style={{ '--i': Math.min(rank, 12) }} data-testid="forecast-concept">
            <div className="flex items-start gap-3">
                <span className="fc-rank" aria-hidden="true">{fmtNum(rank)}</span>
                <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2">
                        <h3 className="font-semibold text-base">{row.name}</h3>
                        <RiskBadge band={row.band} />
                    </div>
                    <p className="text-xs text-ink-muted mt-1">
                        {t('forecast.row.frequency', { count: row.frequency, total: papers })}
                        {last && <> · {t('forecast.row.lastSeen', { label: last })}</>}
                        {total > 0 && <> · <span className="text-ink">{t('forecast.row.riskMarks', { marks: fmtNum(row.risk_marks) })}</span></>}
                    </p>
                    <dl className="grid grid-cols-1 sm:grid-cols-2 gap-x-5 gap-y-2 mt-3 text-sm">
                        <div>
                            <dt className="flex justify-between gap-2 text-xs text-ink-muted"><span>{t('forecast.row.share')}</span>
                                <span className="text-ink">{total > 0 ? t('forecast.row.shareValue', { pct: pct1(row.weight), marks: fmtNum(row.expected_marks) }) : pct1(row.weight)}</span></dt>
                            <dd className="mt-1"><AnimatedBar value={maxWeight > 0 ? (row.weight / maxWeight) * 100 : 0} tone="accent" /></dd>
                        </div>
                        <div>
                            <dt className="flex justify-between gap-2 text-xs text-ink-muted"><span>{t('forecast.row.mastery')}</span>
                                <span className="inline-flex items-center gap-2 text-ink">{pctText(row.mastery)}<BandBadge band={bandOf(row.mastery)} /></span></dt>
                            <dd className="mt-1"><AnimatedBar value={row.mastery * 100} tone="emerald" /></dd>
                        </div>
                    </dl>
                    <div className="flex flex-wrap items-center gap-2 mt-3">
                        <button type="button" onClick={onToggle} aria-expanded={open} aria-controls={panelId} className={btn('subtle', 'sm')}>
                            <i className={`bi ${open ? 'bi-chevron-up' : 'bi-chevron-down'}`} aria-hidden="true" />
                            {t(open ? 'forecast.row.hideQuestions' : 'forecast.row.showQuestions', { count: row.question_count })}
                        </button>
                        <button type="button" onClick={() => onPractise([row.id])} disabled={practising} className={btn('ghost', 'sm')}>
                            <i className="bi bi-pencil-square" aria-hidden="true" />{t('forecast.row.practise')}
                        </button>
                        {(row.band === 'high' || row.band === 'medium') && (
                            <VideoSuggestButton courseId={courseId} concept={row.id} label={t('videos.watchAVideo')} icon="bi-play-btn"
                                                buttonClass={btn('ghost', 'sm')} testId="forecast-video" />
                        )}
                    </div>
                    {open && (
                        <div id={panelId} className="mt-3 space-y-3 fade-in">
                            <QuestionList questions={row.questions} more={row.question_count - row.questions.length} courseId={courseId} />
                            <div className="flex flex-wrap gap-x-4 gap-y-2 text-sm">
                                <a href={mapLink(courseId, row.id)} className="text-accent hover:underline inline-flex items-center gap-1.5"><i className="bi bi-diagram-3" aria-hidden="true" />{t('forecast.row.onMap')}</a>
                                <a href={`#/teach/${row.id}`} className="text-accent hover:underline inline-flex items-center gap-1.5"><i className="bi bi-chat-square-quote" aria-hidden="true" />{t('forecast.row.teach')}</a>
                            </div>
                        </div>
                    )}
                </div>
            </div>
        </li>
    );
}

function EmptyForecast() {
    return (
        <div className="glass rounded-3xl p-6 space-y-4" data-testid="forecast-empty">
            <span className="w-12 h-12 rounded-2xl bg-violet/10 text-violet flex items-center justify-center"><i className="bi bi-graph-up-arrow text-xl" aria-hidden="true" /></span>
            <h2 className="font-display text-2xl font-semibold">{t('forecast.empty.title')}</h2>
            <p className="text-ink-muted">{t('forecast.empty.desc')}</p>
            <ol className="space-y-2 text-sm list-decimal pl-5">
                <li>{t('forecast.empty.step1')}</li>
                <li>{t('forecast.empty.step2')}</li>
                <li>{t('forecast.empty.step3')}</li>
            </ol>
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
                    <select id="fc-course" value={courseId} onChange={e => { setOpen(new Set()); setCourseId(e.target.value); }} className={FIELD}>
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
                                <div className="glass rounded-3xl p-5 space-y-4">
                                    <div className="flex flex-col sm:flex-row sm:items-end justify-between gap-4">
                                        <div>
                                            <h2 id="fc-rank-h" className="font-display text-2xl font-semibold">{t('forecast.ranking.title')}</h2>
                                            <p className="text-sm text-ink-muted mt-1">{t('forecast.ranking.hint')}</p>
                                        </div>
                                        {concepts.length > 0 && (
                                            <div className="flex flex-wrap gap-2 shrink-0">
                                                <button type="button" onClick={() => practise(null)} disabled={practising} className={btn('ai') + ' shrink-0'} data-testid="practise-these">
                                                    {practising ? <><span className="spinner" aria-hidden="true" />{t('forecast.practice.building')}</> : <><i className="bi bi-stars" aria-hidden="true" />{t('forecast.practice.button')}</>}
                                                </button>
                                                <a href={vivaLink(courseId)} className={btn('ghost') + ' shrink-0'} data-testid="forecast-viva"><i className="bi bi-mic" aria-hidden="true" />{t('viva.rehearseRisky')}</a>
                                            </div>
                                        )}
                                    </div>
                                    <p className="text-sm flex flex-wrap gap-x-4 gap-y-1">
                                        {data.typical_total > 0 && <span className="font-semibold text-ink" data-testid="at-risk">{t('forecast.summary.atRisk', { marks: fmtNum(data.at_risk_marks), total: fmtNum(data.typical_total) })}</span>}
                                        <span className="text-ink-muted">{t('forecast.summary.papers', { count: data.papers, years: yearsText })}</span>
                                        <span className="text-ink-muted">{t('forecast.summary.questions', { count: data.questions })}</span>
                                    </p>
                                    {concepts.length > 0 && <HeatStrip concepts={concepts} />}
                                </div>
                                {concepts.length === 0 && (
                                    <EmptyState icon="bi-diagram-3" title={t('forecast.noConcepts')} desc={t('forecast.noConceptsDesc')}
                                                action={<a href={`#/courses/${courseId}`} className={btn('primary')}>{t('forecast.openCourse')}</a>} />
                                )}
                                <ol className="space-y-3 stagger" aria-labelledby="fc-rank-h">
                                    {concepts.map((row, i) => (
                                        <ConceptRow key={row.id} row={row} rank={i + 1} total={data.typical_total} maxWeight={maxWeight} papers={data.papers} courseId={courseId}
                                                    open={open.has(row.id)} onToggle={() => toggle(row.id)} onPractise={practise} practising={practising} />
                                    ))}
                                </ol>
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
