// Answer marking (apps/learner/marking.py): answer a past-paper question - on
// paper (photos) or typed - and get it marked out of the question's marks
// against the student's own material: a marking scheme point by point, the
// student's own words that earned each mark, what was wrong, a model answer.
// Photos are read first and the student fixes misread words before marking.
import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { EYEBROW, H1, LoadingSkeleton, PANEL, PanelHeader, Tabs, btn, ui } from '../components/ui';
import { API, getAll } from '../lib/api';
import { fmtNum, t } from '../lib/i18n';

const MAX_ANSWER = 12000;
const query = () => new URLSearchParams(window.location.hash.split('?')[1] || '');
const pct = (a) => (a && a.marks ? a.awarded / a.marks : 0);
const tone = (share) => (share >= 0.7 ? 'text-emerald' : share >= 0.4 ? 'text-accent' : 'text-rose-soft');
const STATUS = {
    made: { icon: 'bi-check-circle-fill', tone: 'text-emerald' },
    partial: { icon: 'bi-circle-half', tone: 'text-accent' },
    missing: { icon: 'bi-x-circle', tone: 'text-rose-soft' },
};

async function postPhotos(courseId, files) {
    const form = new FormData();
    form.append('course', courseId);
    files.forEach(f => form.append('photos', f));
    return API.upload('/learner/answers/read/', form);
}

function ScoreRing({ awarded, marks }) {
    const share = marks ? awarded / marks : 0;
    const r = 44; const c = 2 * Math.PI * r;
    return (
        <div className="relative w-28 h-28 shrink-0" role="img" aria-label={t('marking.scoreLabel', { awarded: fmtNum(awarded), marks: fmtNum(marks) })}>
            <svg viewBox="0 0 100 100" className="w-full h-full -rotate-90" aria-hidden="true">
                <circle cx="50" cy="50" r={r} className="ring-track" fill="none" stroke="rgba(255,255,255,.08)" strokeWidth="8" />
                <circle cx="50" cy="50" r={r} fill="none" stroke="currentColor" strokeWidth="8" strokeLinecap="round"
                        className={tone(share)} strokeDasharray={c} strokeDashoffset={c * (1 - share)} style={{ transition: 'stroke-dashoffset .8s ease' }} />
            </svg>
            <div className="absolute inset-0 flex flex-col items-center justify-center" aria-hidden="true">
                <span className={`font-display text-3xl font-semibold ${tone(share)}`}>{fmtNum(awarded)}</span>
                <span className="text-xs text-ink-muted">/ {fmtNum(marks)}</span>
            </div>
        </div>
    );
}

function Result({ result, onAgain, onNew }) {
    const share = pct(result);
    return (
        <div className="space-y-6 fade-in" data-testid="marking-result">
            <section className={`${PANEL} relative overflow-hidden`} aria-labelledby="mk-score-h">
                <div className="absolute -top-24 -right-20 w-64 h-64 rounded-full bg-violet/10 blur-3xl pointer-events-none" aria-hidden="true" />
                <div className="relative flex flex-col sm:flex-row gap-5 sm:items-center">
                    <ScoreRing awarded={result.awarded} marks={result.marks} />
                    <div className="min-w-0 flex-1">
                        <p className="text-xs font-mono uppercase tracking-widest text-ink-muted">{result.label || t('marking.ownQuestion')}</p>
                        <h2 id="mk-score-h" className="font-display text-2xl font-semibold mt-1">
                            {t('marking.scoreTitle', { awarded: fmtNum(result.awarded), marks: fmtNum(result.marks) })}
                            <span className={`ml-2 text-base ${tone(share)}`}>{fmtNum(Math.round(share * 100))}%</span>
                        </h2>
                        <p className="text-sm text-ink-muted mt-1 line-clamp-2">{result.question}</p>
                        {result.comment && <p className="mt-3 text-sm">{result.comment}</p>}
                    </div>
                </div>
            </section>

            <section className={PANEL} aria-labelledby="mk-scheme-h">
                <PanelHeader id="mk-scheme-h" icon="bi-list-check" title={t('marking.scheme')} count={(result.points || []).length} />
                <ol className="space-y-3">
                    {(result.points || []).map((p, i) => {
                        const s = STATUS[p.status] || STATUS.missing;
                        return (
                            <li key={i} className="rounded-2xl bg-white/5 border border-white/5 p-4" data-status={p.status}>
                                <div className="flex items-start gap-3">
                                    <i className={`bi ${s.icon} ${s.tone} mt-0.5`} aria-hidden="true" />
                                    <div className="min-w-0 flex-1">
                                        <p className="text-sm font-medium"><span className="sr-only">{t(`marking.status.${p.status}`)}: </span>{p.point}</p>
                                        {p.quote && <p className="text-sm text-ink-muted mt-1.5 italic">“{p.quote}”</p>}
                                        {p.source && p.source.document && (
                                            <a href={`#/read/${p.source.document}?page=${p.source.page || 1}`} className="mt-1.5 inline-flex items-center gap-1 text-xs text-ink-muted hover:text-accent">
                                                <i className="bi bi-file-earmark-text" aria-hidden="true" />{t('marking.source', { title: p.source.title, page: p.source.page || 1 })}
                                            </a>
                                        )}
                                    </div>
                                    <span className={`shrink-0 text-sm font-semibold tabular-nums ${s.tone}`}>{t('marking.pointMarks', { awarded: fmtNum(p.awarded), marks: fmtNum(p.marks) })}</span>
                                </div>
                            </li>
                        );
                    })}
                </ol>
            </section>

            <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
                {(result.errors || []).length > 0 && (
                    <section className={PANEL} aria-labelledby="mk-err-h">
                        <PanelHeader id="mk-err-h" icon="bi-exclamation-octagon" tone="text-rose-soft" title={t('marking.errors')} />
                        <ul className="space-y-2 text-sm">{result.errors.map((e, i) => <li key={i} className="flex gap-2"><i className="bi bi-dash text-rose-soft" aria-hidden="true" />{e}</li>)}</ul>
                    </section>
                )}
                {result.next_time && (
                    <section className={PANEL} aria-labelledby="mk-next-h">
                        <PanelHeader id="mk-next-h" icon="bi-lightbulb" tone="text-violet" title={t('marking.nextTime')} />
                        <p className="text-sm">{result.next_time}</p>
                    </section>
                )}
            </div>

            {result.model_answer && (
                <details className={`${PANEL} group`}>
                    <summary className="cursor-pointer font-display text-lg font-semibold flex items-center gap-2">
                        <i className="bi bi-journal-check text-emerald" aria-hidden="true" />{t('marking.modelAnswer')}
                    </summary>
                    <p className="text-sm mt-3 whitespace-pre-line leading-relaxed">{result.model_answer}</p>
                </details>
            )}
            <details className={PANEL}>
                <summary className="cursor-pointer font-display text-lg font-semibold flex items-center gap-2">
                    <i className="bi bi-pencil" aria-hidden="true" />{t('marking.yourAnswer')}
                </summary>
                <p className="text-sm mt-3 whitespace-pre-line text-ink-muted">{result.answer}</p>
            </details>

            {(result.concepts || []).length > 0 && (
                <p className="text-sm text-ink-muted">
                    <i className="bi bi-diagram-3 mr-1.5 text-violet" aria-hidden="true" />
                    {t('marking.mastery', { names: result.concepts.map(c => c.name).join(', ') })}{' '}
                    <a href={`#/knowledge-map?course=${result.course}`} className="text-accent hover:underline">{t('marking.openMap')}</a>
                </p>
            )}
            <div className="flex flex-wrap gap-3">
                <button type="button" onClick={onAgain} className={btn('primary')}><i className="bi bi-arrow-repeat" aria-hidden="true" />{t('marking.again')}</button>
                <button type="button" onClick={onNew} className={btn('ghost')}><i className="bi bi-plus-lg" aria-hidden="true" />{t('marking.another')}</button>
            </div>
        </div>
    );
}

export function MarkingPage({ courseId: routeCourseId }) {
    const [courses, setCourses] = useState(null);
    const [courseId, setCourseId] = useState(routeCourseId || '');
    const [info, setInfo] = useState(null);
    const [history, setHistory] = useState([]);
    const [mode, setMode] = useState('past');           // the question: past | own
    const [pastId, setPastId] = useState(() => query().get('q') || '');
    const [own, setOwn] = useState('');
    const [ownMarks, setOwnMarks] = useState('');
    const [filter, setFilter] = useState('');
    const [input, setInput] = useState('photo');         // the answer: photo | type
    const [photos, setPhotos] = useState([]);
    const [answer, setAnswer] = useState('');
    const [read, setRead] = useState(false);              // the text came from photos (check it)
    const [busy, setBusy] = useState('');                 // '' | 'read' | 'mark'
    const [result, setResult] = useState(null);
    const fileRef = useRef(null);
    const resultRef = useRef(null);
    const alive = useRef(true);
    useEffect(() => { alive.current = true; return () => { alive.current = false; }; }, []);

    useEffect(() => {
        getAll('/courses/').then(list => {
            if (!alive.current) return;
            setCourses(list);
            if (!routeCourseId && list.length) setCourseId(String(list[0].id));
        }).catch(() => { if (alive.current) setCourses([]); });
    }, [routeCourseId]);

    const loadHistory = useCallback(() => {
        if (!courseId) return;
        API.get(`/learner/answers/?course=${encodeURIComponent(courseId)}`).then(d => { if (alive.current) setHistory(d.results || []); }).catch(() => {});
    }, [courseId]);
    useEffect(() => {
        if (!courseId) return;
        setInfo(null);
        API.get(`/learner/answers/questions/?course=${encodeURIComponent(courseId)}`).then(d => {
            if (!alive.current) return;
            setInfo(d);
            if (!d.questions.length) setMode('own');
            if (!d.photos.available) setInput('type');
        }).catch(() => { if (alive.current) setInfo({ questions: [], photos: { available: false, max: 4, max_mb: 8 }, default_marks: 10 }); });
        loadHistory();
    }, [courseId, loadHistory]);

    const questions = (info && info.questions) || [];
    const picked = questions.find(q => String(q.id) === String(pastId));
    const shown = useMemo(() => {
        const f = filter.trim().toLowerCase();
        return f ? questions.filter(q => `${q.label} ${q.text} ${q.concepts.join(' ')}`.toLowerCase().includes(f)) : questions;
    }, [questions, filter]);
    const course = (courses || []).find(c => String(c.id) === String(courseId));
    const marks = mode === 'past' ? (picked && picked.marks) || (info && info.default_marks) : Number(ownMarks) || (info && info.default_marks);
    const ready = (mode === 'past' ? !!picked : own.trim().length > 4) && answer.trim().length > 0 && !busy;

    const addPhotos = (list) => {
        const max = (info && info.photos.max) || 4;
        const next = photos.concat(Array.from(list || [])).slice(0, max);
        if (photos.length + (list || []).length > max) ui.toast(t('marking.tooManyPhotos', { count: max }), 'error');
        setPhotos(next);
    };
    const readPhotos = async () => {
        setBusy('read');
        try {
            const res = await postPhotos(courseId, photos);
            if (!alive.current) return;
            setAnswer(res.text); setRead(true);
        } catch (e) { ui.toast(e.message || t('marking.readFailed'), 'error'); }
        finally { if (alive.current) setBusy(''); }
    };
    const submit = async (e) => {
        e.preventDefault();
        if (!ready) return;
        setBusy('mark');
        try {
            const body = { course: courseId, answer: answer.trim(), source: read ? 'photo' : 'typed' };
            if (mode === 'past') body.past_question = picked.id;
            else { body.question = own.trim(); body.marks = Number(ownMarks) || info.default_marks; }
            const res = await API.post('/learner/answers/', body);
            if (!alive.current) return;
            setResult(res); loadHistory();
            window.requestAnimationFrame(() => { if (resultRef.current) { resultRef.current.focus(); window.scrollTo(0, 0); } });
        } catch (err) { ui.toast(err.message || t('marking.failed'), 'error'); }
        finally { if (alive.current) setBusy(''); }
    };
    const openPast = async (id) => {
        try { const res = await API.get(`/learner/answers/${id}/`); if (alive.current) setResult(res); window.scrollTo(0, 0); }
        catch (e) { ui.toast(e.message, 'error'); }
    };
    const again = () => {
        if (result.past_question) { setMode('past'); setPastId(String(result.past_question)); }
        else { setMode('own'); setOwn(result.question); setOwnMarks(String(result.marks)); }
        setAnswer(''); setPhotos([]); setRead(false); setResult(null);
    };
    const another = () => { setAnswer(''); setPhotos([]); setRead(false); setResult(null); setPastId(''); };

    const header = (
        <header>
            {routeCourseId && course && (
                <a href={`#/courses/${courseId}`} className="text-sm text-ink-muted hover:text-ink transition inline-flex items-center gap-2 mb-4">
                    <i className="bi bi-arrow-left" aria-hidden="true" />{t('marking.backToCourse', { code: course.code || course.title })}
                </a>
            )}
            <p className={EYEBROW}><i className="bi bi-pen mr-1.5" aria-hidden="true" />{t('marking.eyebrow')}{course && course.code ? ` · ${course.code}` : ''}</p>
            <h1 className={H1}>{t('marking.title')}</h1>
            <p className="text-ink-muted mt-2 max-w-2xl">{t('marking.subtitle')}</p>
        </header>
    );
    if (!courses) return <div className="space-y-6">{header}<LoadingSkeleton /></div>;
    if (!courses.length) {
        return <div className="space-y-6">{header}<p className="text-ink-muted">{t('marking.noCourses')} <a className="text-accent" href="#/courses">{t('common.courses')}</a></p></div>;
    }

    return (
        <div className="space-y-8">
            {header}
            {!routeCourseId && courses.length > 1 && (
                <label className="flex items-center gap-3 text-sm">
                    <span className="text-ink-muted">{t('marking.course')}</span>
                    <select value={courseId} onChange={e => { setCourseId(e.target.value); setResult(null); setPastId(''); }} className="bg-white/5 border border-white/10 rounded-xl px-3 py-2 text-ink">
                        {courses.map(c => <option key={c.id} value={c.id}>{c.code ? `${c.code} · ${c.title}` : c.title}</option>)}
                    </select>
                </label>
            )}
            <div className="grid grid-cols-1 lg:grid-cols-[minmax(0,1fr)_340px] gap-6 items-start">
                <div className="min-w-0 focus:outline-none" ref={resultRef} tabIndex={-1}>
                    {result ? <Result result={result} onAgain={again} onNew={another} /> : !info ? <LoadingSkeleton /> : (
                        <form onSubmit={submit} className="space-y-6">
                            <section className={PANEL} aria-labelledby="mk-q-h">
                                <PanelHeader id="mk-q-h" icon="bi-question-circle" title={t('marking.step1')} />
                                <Tabs stretch value={mode} onChange={setMode} label={t('marking.step1')} tabs={[
                                    { id: 'past', icon: 'bi-archive', label: t('marking.pastTab'), count: questions.length },
                                    { id: 'own', icon: 'bi-pencil-square', label: t('marking.ownTab') },
                                ]} />
                                {mode === 'past' ? (
                                    questions.length === 0 ? (
                                        <p className="text-sm text-ink-muted mt-4">{t('marking.noPapers')} <a className="text-accent hover:underline" href={`#/forecast/${courseId}`}>{t('marking.uploadPapers')}</a></p>
                                    ) : (
                                        <div className="mt-4 space-y-3">
                                            {questions.length > 6 && (
                                                <input type="search" value={filter} onChange={e => setFilter(e.target.value)} placeholder={t('marking.filter')} aria-label={t('marking.filter')}
                                                       className="w-full bg-white/5 border border-white/10 rounded-xl px-3 py-2 text-sm" />
                                            )}
                                            <div role="radiogroup" aria-label={t('marking.pastTab')} className="max-h-80 overflow-y-auto space-y-2 pr-1">
                                                {shown.map(q => {
                                                    const on = String(q.id) === String(pastId);
                                                    return (
                                                        <label key={q.id} className={`block rounded-2xl border p-3 cursor-pointer transition ${on ? 'border-accent/60 bg-accent/10' : 'border-white/5 bg-white/5 hover:bg-white/10'}`}>
                                                            <input type="radio" name="past-question" value={q.id} checked={on} onChange={() => setPastId(String(q.id))} className="sr-only" />
                                                            <span className="flex items-center justify-between gap-2 text-xs">
                                                                <span className="font-mono text-ink-muted">{q.label}</span>
                                                                {q.marks != null && <span className="px-2 py-0.5 rounded-full bg-white/10 tabular-nums">{t('marking.marks', { count: q.marks })}</span>}
                                                            </span>
                                                            <span className="block text-sm mt-1">{q.text}</span>
                                                        </label>
                                                    );
                                                })}
                                            </div>
                                        </div>
                                    )
                                ) : (
                                    <div className="mt-4 grid sm:grid-cols-[minmax(0,1fr)_120px] gap-3">
                                        <label className="text-sm">
                                            <span className="block text-ink-muted mb-1">{t('marking.ownQuestion')}</span>
                                            <textarea value={own} onChange={e => setOwn(e.target.value)} rows={3} maxLength={2000} placeholder={t('marking.ownPlaceholder')}
                                                      className="w-full bg-white/5 border border-white/10 rounded-xl px-3 py-2" />
                                        </label>
                                        <label className="text-sm">
                                            <span className="block text-ink-muted mb-1">{t('marking.marksLabel')}</span>
                                            <input type="number" min="1" max="100" step="0.5" inputMode="decimal" value={ownMarks} onChange={e => setOwnMarks(e.target.value)}
                                                   placeholder={String(info.default_marks)} className="w-full bg-white/5 border border-white/10 rounded-xl px-3 py-2" />
                                        </label>
                                    </div>
                                )}
                            </section>

                            <section className={PANEL} aria-labelledby="mk-a-h">
                                <PanelHeader id="mk-a-h" icon="bi-pen" title={t('marking.step2')} />
                                <Tabs stretch value={input} onChange={setInput} label={t('marking.step2')} tabs={[
                                    { id: 'photo', icon: 'bi-camera', label: t('marking.photoTab') },
                                    { id: 'type', icon: 'bi-keyboard', label: t('marking.typeTab') },
                                ]} />
                                {input === 'photo' && !read && (
                                    <div className="mt-4 space-y-3">
                                        {!info.photos.available ? (
                                            <p className="text-sm text-ink-muted">{t('marking.photosOff')}</p>
                                        ) : (
                                            <>
                                                <p className="text-sm text-ink-muted">{t('marking.photoHelp', { count: info.photos.max })}</p>
                                                <input ref={fileRef} type="file" accept="image/*" capture="environment" multiple className="sr-only" id="mk-photos"
                                                       onChange={e => { addPhotos(e.target.files); e.target.value = ''; }} />
                                                <div className="flex flex-wrap gap-3">
                                                    {photos.map((f, i) => (
                                                        <div key={`${f.name}-${i}`} className="relative">
                                                            <img src={URL.createObjectURL(f)} alt={t('marking.pageN', { n: i + 1 })} className="w-24 h-32 object-cover rounded-xl border border-white/10" />
                                                            <button type="button" onClick={() => setPhotos(photos.filter((_, k) => k !== i))} aria-label={t('marking.removePage', { n: i + 1 })}
                                                                    className="absolute -top-2 -right-2 w-7 h-7 rounded-full bg-zinc-900 border border-white/10 text-ink-muted hover:text-rose flex items-center justify-center"><i className="bi bi-x" aria-hidden="true" /></button>
                                                        </div>
                                                    ))}
                                                    {photos.length < info.photos.max && (
                                                        <label htmlFor="mk-photos" className="w-24 h-32 rounded-xl border-2 border-dashed border-white/15 hover:border-accent/50 flex flex-col items-center justify-center gap-1 text-xs text-ink-muted cursor-pointer text-center px-1">
                                                            <i className="bi bi-camera text-xl" aria-hidden="true" />{photos.length ? t('marking.addPage') : t('marking.takePhoto')}
                                                        </label>
                                                    )}
                                                </div>
                                                <button type="button" onClick={readPhotos} disabled={!photos.length || !!busy} className={btn('ai')} data-testid="marking-read">
                                                    {busy === 'read' ? <><span className="spinner" aria-hidden="true" />{t('marking.reading')}</> : <><i className="bi bi-eye" aria-hidden="true" />{t('marking.read')}</>}
                                                </button>
                                            </>
                                        )}
                                    </div>
                                )}
                                {(input === 'type' || read) && (
                                    <div className="mt-4 space-y-2">
                                        {read && (
                                            <p className="text-sm rounded-xl bg-violet/10 border border-violet/20 px-3 py-2" role="status">
                                                <i className="bi bi-info-circle mr-1.5 text-violet" aria-hidden="true" />{t('marking.checkRead')}
                                            </p>
                                        )}
                                        <label className="block text-sm">
                                            <span className="sr-only">{t('marking.answerLabel')}</span>
                                            <textarea value={answer} onChange={e => setAnswer(e.target.value)} rows={12} maxLength={MAX_ANSWER} placeholder={t('marking.answerPlaceholder')}
                                                      aria-label={t('marking.answerLabel')} className="w-full bg-white/5 border border-white/10 rounded-xl px-3 py-2 leading-relaxed" />
                                        </label>
                                        <p className="text-xs text-ink-muted flex justify-between">
                                            <span>{t('marking.words', { count: answer.trim() ? answer.trim().split(/\s+/).length : 0 })}</span>
                                            {read && <button type="button" className="hover:text-ink" onClick={() => { setRead(false); setAnswer(''); }}>{t('marking.retake')}</button>}
                                        </p>
                                    </div>
                                )}
                            </section>

                            <div className="flex flex-wrap items-center gap-3">
                                <button type="submit" disabled={!ready} className={btn('ai', 'lg')} data-testid="marking-submit">
                                    {busy === 'mark' ? <><span className="spinner" aria-hidden="true" />{t('marking.marking')}</> : <><i className="bi bi-check2-square" aria-hidden="true" />{t('marking.submit', { count: marks || 0 })}</>}
                                </button>
                                <span className="text-xs text-ink-muted">{t('marking.privacy')}</span>
                            </div>
                        </form>
                    )}
                </div>

                <aside className={PANEL} aria-labelledby="mk-hist-h">
                    <PanelHeader id="mk-hist-h" icon="bi-clock-history" title={t('marking.history')} count={history.length} />
                    {history.length === 0 ? <p className="text-sm text-ink-muted">{t('marking.noHistory')}</p> : (
                        <ul className="space-y-2">
                            {history.map(h => (
                                <li key={h.id}>
                                    <button type="button" onClick={() => openPast(h.id)} data-answer={h.id} className="w-full text-left rounded-xl bg-white/5 hover:bg-white/10 px-3 py-2 transition">
                                        <span className="flex items-center justify-between gap-2">
                                            <span className="text-xs font-mono text-ink-muted truncate">{h.label || t('marking.ownQuestion')}</span>
                                            <span className={`text-sm font-semibold tabular-nums ${tone(pct(h))}`}>{fmtNum(h.awarded)}/{fmtNum(h.marks)}</span>
                                        </span>
                                        <span className="block text-sm truncate mt-0.5">{h.question}</span>
                                    </button>
                                </li>
                            ))}
                        </ul>
                    )}
                </aside>
            </div>
        </div>
    );
}
