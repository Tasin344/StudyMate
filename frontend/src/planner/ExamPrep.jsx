// Exam prep: study plans with a day-by-day schedule (#/exam-prep[/<planId>]).
import React, { useEffect, useState } from 'react';
import { EYEBROW, EmptyState, FIELD, H1, ICON_BTN_DANGER, LABEL, LoadingSkeleton, Modal, ProgressRing, btn, fmtDate, ui } from '../components/ui';
import { API, getAll } from '../lib/api';
import { t } from '../lib/i18n';

export const SESSION_KIND = {
    read: { icon: 'bi-book', get label() { return t('common.read'); }, tone: 'text-accent bg-accent/10' },
    quiz: { icon: 'bi-patch-question', get label() { return t('examPrep.practiceQuiz'); }, tone: 'text-accent bg-accent/10' },
    review: { icon: 'bi-stack', get label() { return t('common.flashcards'); }, tone: 'text-emerald bg-emerald/10' },
    practice: { icon: 'bi-chat-dots', get label() { return t('examPrep.tutorPractice'); }, tone: 'text-violet bg-violet/10' },
};
const MINUTE_CHOICES = [15, 30, 45, 60, 90, 120, 180, 240];

export const isoDay = (d) => {
    const p = (n) => String(n).padStart(2, '0');
    return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`;
};
const addDays = (iso, n) => { const d = new Date(iso + 'T00:00:00'); d.setDate(d.getDate() + n); return isoDay(d); };

export function dayLabel(iso) {
    const today = isoDay(new Date());
    if (iso === today) return t('common.today');
    if (iso === addDays(today, 1)) return t('common.tomorrow');
    if (iso === addDays(today, -1)) return t('examPrep.yesterday');
    return fmtDate(iso, { weekday: 'short', month: 'short', day: 'numeric' });
}

// PATCH one session; returns the saved session or throws.
export const saveSessionDone = (session, done) => API.patch(`/study-sessions/${session.id}/`, { done });

// A checkable session row, shared by the plan timeline and the Today cards.
export function SessionRow({ session, onToggle, showPlan }) {
    const meta = SESSION_KIND[session.kind] || SESSION_KIND.read;
    return (
        <li className={`group flex items-start gap-3 p-2.5 rounded-2xl transition hover:bg-white/5 ${session.done ? 'opacity-70' : ''}`}>
            <input type="checkbox" checked={!!session.done} onChange={() => onToggle(session)} id={'ses-' + session.id}
                   className="mt-1 w-4 h-4 rounded shrink-0 cursor-pointer" />
            <label htmlFor={'ses-' + session.id} className="flex-1 min-w-0 cursor-pointer">
                <span className={`block text-sm font-medium break-words ${session.done ? 'line-through text-ink-muted' : ''}`}>{session.topic}</span>
                <span className="flex items-center gap-2 mt-1 flex-wrap text-[11px] text-ink-muted">
                    <span className={`inline-flex items-center gap-1 px-1.5 py-0.5 rounded-md ${meta.tone}`}><i className={`bi ${meta.icon}`} aria-hidden="true" />{meta.label}</span>
                    <span>{t('examPrep.durationMinutesMin', { duration_minutes: session.duration_minutes })}</span>
                    {showPlan && session.plan_title && <span className="truncate">{[session.course_code, session.plan_title].filter(Boolean).join(' · ')}</span>}
                    {session.done && <i className="bi bi-check-circle-fill text-emerald pop-in" aria-hidden="true" />}
                </span>
            </label>
            <a href={session.link} className="hover-reveal shrink-0 text-xs text-accent hover:underline mt-1 inline-flex items-center gap-1" aria-label={t('examPrep.startLabelTopic', { label: meta.label, topic: session.topic })}>
                {t('common.start')}<i className="bi bi-arrow-right-short" aria-hidden="true" />
            </a>
        </li>
    );
}

// Optimistic toggle with rollback, for any list of sessions held in state.
export function useSessionToggle(setSessions) {
    return async (session) => {
        const done = !session.done;
        const flip = (value) => setSessions(prev => prev.map(s => (s.id === session.id ? { ...s, done: value } : s)));
        flip(done);
        try { const saved = await saveSessionDone(session, done); if (saved) setSessions(prev => prev.map(s => (s.id === saved.id ? { ...s, ...saved } : s))); }
        catch (e) { flip(!done); ui.toast(e.message, 'error'); }
    };
}

// Planner sidebar: today's study sessions across every running plan.
export function TodayStudyCard() {
    const [sessions, setSessions] = useState(null);
    const toggle = useSessionToggle(setSessions);
    useEffect(() => {
        let alive = true;
        API.get('/study-plans/today/').then(d => { if (alive) setSessions((d && d.sessions) || []); }).catch(() => { if (alive) setSessions([]); });
        return () => { alive = false; };
    }, []);
    if (sessions === null) return null;
    const left = sessions.filter(s => !s.done);
    return (
        <section className="glass rounded-3xl p-5" aria-labelledby="today-study-h">
            <div className="flex items-center justify-between mb-3">
                <h2 id="today-study-h" className="font-display text-lg font-semibold">{t('examPrep.todaySStudy')}</h2>
                <a href="#/exam-prep" className="text-xs text-accent hover:underline">{t('common.examPrep')}</a>
            </div>
            {sessions.length === 0 ? (
                <p className="text-sm text-ink-muted py-1">{t('examPrep.nothingScheduledPlan', { link: <a href="#/exam-prep" className="text-accent hover:underline">{t('examPrep.planForAnExam')}</a> })}</p>
            ) : (
                <>
                    <p className="text-xs text-ink-muted mb-2">{left.length ? t('examPrep.countSessionsLeftReduceMin', { count: left.length, reduce: left.reduce((m, s) => m + s.duration_minutes, 0) }) : t('examPrep.allDoneForToday')}</p>
                    <ul className="space-y-1">{sessions.map(s => <SessionRow key={s.id} session={s} onToggle={toggle} showPlan />)}</ul>
                </>
            )}
        </section>
    );
}

export function ExamPrepPage({ planId }) {
    return planId ? <PlanDetail key={planId} planId={planId} /> : <PlanList />;
}

function PlanList() {
    const [plans, setPlans] = useState(null);
    const [today, setToday] = useState([]);
    const [creating, setCreating] = useState(false);
    const toggle = useSessionToggle(setToday);

    useEffect(() => {
        let alive = true;
        Promise.all([getAll('/study-plans/').catch(() => null), API.get('/study-plans/today/').catch(() => null)]).then(([p, todayPlan]) => {
            if (!alive) return;
            if (p === null) ui.toast(t('examPrep.couldNotLoadYourStudy'), 'error');
            setPlans(p || []); setToday((todayPlan && todayPlan.sessions) || []);
        });
        return () => { alive = false; };
    }, []);

    if (plans === null) return <LoadingSkeleton />;
    const todayIso = isoDay(new Date());
    const active = plans.filter(p => p.exam_date >= todayIso);
    const past = plans.filter(p => p.exam_date < todayIso);
    return (
        <div className="space-y-6 page-enter">
            <header className="flex flex-col sm:flex-row sm:items-end justify-between gap-4">
                <div>
                    <p className={EYEBROW}>{t('common.examPrep')}</p>
                    <h1 className={H1}>{t('examPrep.studyPlans')}</h1>
                    <p className="text-ink-muted mt-2">{t('examPrep.aDayByDayPlan')}</p>
                </div>
                {plans.length > 0 && <button onClick={() => setCreating(true)} className={btn('primary')}><i className="bi bi-plus-lg" />{t('examPrep.newPlan')}</button>}
            </header>

            {plans.length === 0 ? (
                <EmptyState icon="bi-mortarboard" title={t('examPrep.noStudyPlansYet')}
                            desc={t('examPrep.pickAnExamAndHow')}
                            action={<button onClick={() => setCreating(true)} className={btn('primary')}><i className="bi bi-plus-lg" />{t('examPrep.planForAnExam')}</button>} />
            ) : (
                <div className="grid grid-cols-1 lg:grid-cols-[minmax(0,1fr)_360px] gap-6 items-start">
                    <section aria-label={t('examPrep.yourPlans')} className="space-y-3 stagger">
                        {[...active, ...past].map((p, i) => (
                            <a key={p.id} href={`#/exam-prep/${p.id}`} style={{ '--i': i }} className={`glass rounded-3xl p-5 flex items-center gap-4 lift ${p.exam_date < todayIso ? 'opacity-60' : ''}`}>
                                <ProgressRing value={p.progress.percent} size={56} stroke={6} tone="emerald" label={t('examPrep.percentDone', { percent: p.progress.percent })}>
                                    <span className="text-xs font-semibold tabular-nums">{p.progress.percent}%</span>
                                </ProgressRing>
                                <div className="flex-1 min-w-0">
                                    <p className="font-display text-lg font-semibold truncate">{p.title}</p>
                                    <p className="text-xs text-ink-muted mt-1 flex flex-wrap gap-x-2">
                                        {p.course_code && <span className="font-mono text-accent">{p.course_code}</span>}
                                        <span>{t('examPrep.examDate', { date: fmtDate(p.exam_date, { weekday: 'short', month: 'short', day: 'numeric' }) })}</span>
                                        <span>{p.exam_date < todayIso ? t('examPrep.finished') : p.days_left === 0 ? t('examPrep.examToday') : t('examPrep.daysLeft', { count: p.days_left })}</span>
                                    </p>
                                </div>
                                <i className="bi bi-chevron-right text-ink-muted" aria-hidden="true" />
                            </a>
                        ))}
                    </section>
                    <aside className="glass rounded-3xl p-5" aria-labelledby="prep-today-h">
                        <h2 id="prep-today-h" className="font-display text-lg font-semibold mb-3">{t('common.today')}</h2>
                        {today.length === 0 ? <p className="text-sm text-ink-muted">{t('examPrep.noSessionsScheduledForToday')}</p>
                            : <ul className="space-y-1">{today.map(s => <SessionRow key={s.id} session={s} onToggle={toggle} showPlan />)}</ul>}
                    </aside>
                </div>
            )}
            {creating && (
                <Modal title={t('examPrep.planForAnExam')} onClose={() => setCreating(false)}>
                    <PlanForm onCancel={() => setCreating(false)} onCreated={(p) => { setCreating(false); ui.toast(t('examPrep.studyPlanReady'), 'success'); window.location.hash = `#/exam-prep/${p.id}`; }} />
                </Modal>
            )}
        </div>
    );
}

export function PlanForm({ onCreated, onCancel }) {
    const [courses, setCourses] = useState([]);
    const [exams, setExams] = useState(null);
    const [mode, setMode] = useState('deadline');
    const [form, setForm] = useState({ exam: '', title: '', exam_date: '', course: '', daily_minutes: 60 });
    const [saving, setSaving] = useState(false);
    const [error, setError] = useState('');
    const set = (k, v) => setForm(f => ({ ...f, [k]: v }));

    useEffect(() => {
        let alive = true;
        Promise.all([getAll('/courses/').catch(() => []), getAll('/deadlines/').catch(() => [])]).then(([c, d]) => {
            if (!alive) return;
            const now = Date.now();
            const upcoming = d.filter(x => !x.completed && new Date(x.due_at).getTime() > now && ['exam', 'quiz'].includes(x.kind))
                .sort((a, b) => new Date(a.due_at) - new Date(b.due_at));
            setCourses(c); setExams(upcoming);
            if (!upcoming.length) setMode('custom'); else set('exam', upcoming[0].id);
        });
        return () => { alive = false; };
    }, []);

    const submit = async (e) => {
        e.preventDefault();
        setSaving(true); setError('');
        const body = mode === 'deadline'
            ? { exam: form.exam, daily_minutes: Number(form.daily_minutes), ...(form.course ? { course: form.course } : {}) }
            : { title: form.title.trim(), exam_date: form.exam_date, course: form.course || null, daily_minutes: Number(form.daily_minutes) };
        try { const plan = await API.post('/study-plans/', body); if (plan) onCreated(plan); }
        catch (err) { setError(err.message); }
        finally { setSaving(false); }
    };

    if (exams === null) return <div className="h-40 rounded-2xl bg-white/5 animate-pulse" aria-label={t('common.loading')} />;
    const examById = Object.fromEntries(exams.map(x => [x.id, x]));
    const courseCode = Object.fromEntries(courses.map(c => [c.id, c.code]));
    return (
        <form onSubmit={submit} className="space-y-4">
            {error && <div className="px-4 py-3 rounded-xl bg-rose/10 border border-rose/20 text-rose text-sm" role="alert">{error}</div>}
            {exams.length > 0 && (
                <div className="flex flex-wrap gap-2" role="radiogroup" aria-label={t('examPrep.examSource')}>
                    {[['deadline', t('examPrep.fromMyDeadlines'), 'bi-calendar-event'], ['custom', t('examPrep.nameAndDate'), 'bi-pencil']].map(([id, label, icon]) => (
                        <button key={id} type="button" role="radio" aria-checked={mode === id} onClick={() => setMode(id)}
                                className={`px-3 py-1.5 rounded-full text-xs font-medium border transition inline-flex items-center gap-1.5 ${mode === id ? 'bg-accent/15 border-accent/40 text-accent' : 'bg-white/5 border-white/10 text-ink-muted hover:text-ink'}`}>
                            <i className={`bi ${icon}`} />{label}
                        </button>
                    ))}
                </div>
            )}
            {mode === 'deadline' ? (
                <div>
                    <label className={LABEL} htmlFor="sp-exam">{t('examPrep.exam')}</label>
                    <select id="sp-exam" value={form.exam} onChange={e => set('exam', e.target.value)} className={FIELD} required>
                        {exams.map(x => <option key={x.id} value={x.id}>{x.title} · {fmtDate(x.due_at, { month: 'short', day: 'numeric' })}{courseCode[x.course] ? ` · ${courseCode[x.course]}` : ''}</option>)}
                    </select>
                    {form.exam && examById[form.exam] && !examById[form.exam].course && <p className="text-xs text-ink-muted mt-2">{t('examPrep.thisDeadlineHasNoCourse')}</p>}
                </div>
            ) : (
                <>
                    <div><label className={LABEL} htmlFor="sp-title">{t('examPrep.examName')}</label><input id="sp-title" autoFocus value={form.title} maxLength={200} onChange={e => set('title', e.target.value)} className={FIELD} placeholder={t('examPrep.eGAlgorithmsFinal')} required /></div>
                    <div><label className={LABEL} htmlFor="sp-date">{t('examPrep.examDate2')}</label><input id="sp-date" type="date" min={isoDay(new Date())} value={form.exam_date} onChange={e => set('exam_date', e.target.value)} className={FIELD} required /></div>
                </>
            )}
            <div>
                <label className={LABEL} htmlFor="sp-course">{t('common.course')}</label>
                <select id="sp-course" value={form.course} onChange={e => set('course', e.target.value)} className={FIELD}>
                    <option value="">{mode === 'deadline' ? t('examPrep.theExamSCourse') : t('examPrep.allMyCourses')}</option>
                    {courses.map(c => <option key={c.id} value={c.id}>{c.code} — {c.title}</option>)}
                </select>
            </div>
            <div>
                <label className={LABEL} htmlFor="sp-minutes">{t('examPrep.studyTimePerDay')}</label>
                <select id="sp-minutes" value={form.daily_minutes} onChange={e => set('daily_minutes', e.target.value)} className={FIELD}>
                    {MINUTE_CHOICES.map(m => <option key={m} value={m}>{m < 60 ? t('examPrep.mMinutes', { m }) : t('examPrep.nHours', { count: m / 60 })}</option>)}
                </select>
            </div>
            <div className="flex gap-3 pt-2">
                <button type="button" onClick={onCancel} className={btn('ghost') + ' flex-1'}>{t('common.cancel')}</button>
                <button type="submit" disabled={saving} className={btn('primary') + ' flex-1'}>{saving ? t('examPrep.buildingPlan') : t('examPrep.createPlan')}</button>
            </div>
        </form>
    );
}

function PlanDetail({ planId }) {
    const [plan, setPlan] = useState(null);
    const [sessions, setSessions] = useState([]);
    const [missing, setMissing] = useState(false);
    const [busy, setBusy] = useState(false);
    const [showPast, setShowPast] = useState(false);
    const toggle = useSessionToggle(setSessions);

    const apply = (p) => { setPlan(p); setSessions(p.sessions || []); };
    useEffect(() => {
        let alive = true;
        API.get(`/study-plans/${planId}/`).then(p => { if (alive && p) apply(p); }).catch(() => { if (alive) setMissing(true); });
        return () => { alive = false; };
    }, [planId]);

    const rebuild = async (changes) => {
        setBusy(true);
        try {
            const p = changes ? await API.patch(`/study-plans/${planId}/`, changes) : await API.post(`/study-plans/${planId}/regenerate/`);
            if (p) { apply(p); ui.toast(changes ? t('examPrep.planUpdated') : t('examPrep.planRebuiltFinishedSessionsWere'), 'success'); }
        } catch (e) { ui.toast(e.message, 'error'); }
        finally { setBusy(false); }
    };

    const remove = async () => {
        const ok = await ui.confirm({ title: t('examPrep.deleteThisStudyPlan'), body: t('examPrep.titleAndItsScheduleWill', { title: plan.title }), confirmLabel: t('examPrep.deletePlan'), danger: true });
        if (!ok) return;
        try { await API.delete(`/study-plans/${planId}/`); ui.toast(t('examPrep.studyPlanDeleted'), 'success'); window.location.hash = '#/exam-prep'; }
        catch (e) { ui.toast(e.message, 'error'); }
    };

    if (missing) return <EmptyState icon="bi-mortarboard" title={t('examPrep.planNotFound')} desc={t('common.itMayHaveBeenDeleted')} action={<a href="#/exam-prep" className={btn('primary')}>{t('examPrep.allPlans')}</a>} />;
    if (!plan) return <LoadingSkeleton />;

    const todayIso = isoDay(new Date());
    const done = sessions.filter(s => s.done).length;
    const percent = sessions.length ? Math.round((100 * done) / sessions.length) : 0;
    const days = [];
    sessions.forEach(s => { const last = days[days.length - 1]; if (last && last.date === s.date) last.items.push(s); else days.push({ date: s.date, items: [s] }); });
    const pastDays = days.filter(d => d.date < todayIso);
    const upcoming = days.filter(d => d.date >= todayIso);
    const todays = upcoming.length && upcoming[0].date === todayIso ? upcoming[0].items : [];
    const daysLeft = Math.max(0, Math.round((new Date(plan.exam_date + 'T00:00:00') - new Date(todayIso + 'T00:00:00')) / 86400000));
    const finished = plan.exam_date < todayIso;

    return (
        <div className="space-y-6 page-enter">
            <a href="#/exam-prep" className="text-sm text-ink-muted hover:text-ink inline-flex items-center gap-2"><i className="bi bi-arrow-left" />{t('examPrep.allPlans')}</a>
            <header className="glass rounded-3xl p-5 md:p-6 flex flex-col md:flex-row md:items-center gap-5">
                <ProgressRing value={percent} size={96} stroke={9} tone="emerald" label={t('examPrep.percentOfSessionsDone', { percent })}>
                    <div className="text-center"><div className="font-display text-2xl font-semibold tabular-nums">{percent}%</div><div className="text-[10px] uppercase tracking-widest text-ink-muted">{t('examPrep.done')}</div></div>
                </ProgressRing>
                <div className="flex-1 min-w-0">
                    <p className={EYEBROW}>{t('common.examPrep')}{plan.course_code ? ` · ${plan.course_code}` : ''}</p>
                    <h1 className="font-display text-3xl md:text-4xl font-semibold tracking-tight break-words">{plan.title}</h1>
                    <p className="text-ink-muted mt-2 text-sm">
                        {t('examPrep.examDate3', { date: fmtDate(plan.exam_date, { weekday: 'long', month: 'long', day: 'numeric' }) })} <strong className="text-ink">{finished ? t('examPrep.finished2') : daysLeft === 0 ? t('examPrep.today') : t('examPrep.daysLeft', { count: daysLeft })}</strong> {t('examPrep.doneSessionscountSessions', { done, sessionsCount: sessions.length })}
                    </p>
                </div>
                <div className="flex flex-wrap items-end gap-2">
                    <div>
                        <label htmlFor="plan-minutes" className={LABEL}>{t('examPrep.perDay')}</label>
                        <select id="plan-minutes" value={plan.daily_minutes} disabled={busy || finished} onChange={e => rebuild({ daily_minutes: Number(e.target.value) })} className={FIELD + ' py-2'}>
                            {[...new Set([...MINUTE_CHOICES, plan.daily_minutes])].sort((a, b) => a - b).map(m => <option key={m} value={m}>{t('examPrep.mMin', { m })}</option>)}
                        </select>
                    </div>
                    <button onClick={() => rebuild()} disabled={busy || finished} className={btn('ghost', 'sm')}><i className="bi bi-arrow-repeat" />{busy ? t('common.working') : t('examPrep.rebuild')}</button>
                    <button onClick={remove} aria-label={t('examPrep.deletePlan')} className={ICON_BTN_DANGER}><i className="bi bi-trash3" /></button>
                </div>
            </header>

            <div className="grid grid-cols-1 lg:grid-cols-[minmax(0,1fr)_340px] gap-6 items-start">
                <section aria-label={t('examPrep.schedule')} className="space-y-4">
                    {pastDays.length > 0 && (
                        <button onClick={() => setShowPast(v => !v)} aria-expanded={showPast} className="text-sm text-ink-muted hover:text-ink inline-flex items-center gap-2">
                            <i className={`bi ${showPast ? 'bi-chevron-up' : 'bi-chevron-down'}`} />{showPast ? t('examPrep.hideEarlierDays', { count: pastDays.length }) : t('examPrep.showEarlierDays', { count: pastDays.length })}
                        </button>
                    )}
                    {(showPast ? days : upcoming).map((day, i) => {
                        const reviewDay = day.items.every(s => /^(Full review|Mock exam|Mixed quiz)/.test(s.topic));
                        const dayDone = day.items.every(s => s.done);
                        return (
                            <div key={day.date} className="glass rounded-3xl p-4 fade-in" style={{ '--i': i }}>
                                <h2 className="flex items-center gap-2 px-1 pb-2 text-sm font-semibold">
                                    <span className={day.date === todayIso ? 'text-accent' : ''}>{dayLabel(day.date)}</span>
                                    {day.date !== todayIso && <span className="text-xs font-normal text-ink-muted">{fmtDate(day.date, { month: 'short', day: 'numeric' })}</span>}
                                    {reviewDay && <span className="text-[11px] px-1.5 py-0.5 rounded-md bg-violet/10 text-violet font-medium">{t('examPrep.reviewDay')}</span>}
                                    <span className="ml-auto text-xs font-normal text-ink-muted">{dayDone ? <i className="bi bi-check-circle-fill text-emerald pop-in" aria-label={t('examPrep.dayComplete')} /> : t('examPrep.reduceMin', { reduce: day.items.reduce((m, s) => m + s.duration_minutes, 0) })}</span>
                                </h2>
                                <ul className="space-y-1">{day.items.map(s => <SessionRow key={s.id} session={s} onToggle={toggle} />)}</ul>
                            </div>
                        );
                    })}
                    {upcoming.length === 0 && !showPast && <p className="text-sm text-ink-muted">{finished ? t('examPrep.thisExamIsBehindYou') : t('examPrep.noSessionsLeftRebuildThe')}</p>}
                </section>
                <aside className="space-y-4 lg:sticky lg:top-24">
                    <section className="glass rounded-3xl p-5" aria-labelledby="plan-today-h">
                        <h2 id="plan-today-h" className="font-display text-lg font-semibold mb-1">{t('common.today')}</h2>
                        {todays.length === 0 ? <p className="text-sm text-ink-muted">{t('examPrep.nothingScheduledTodayForThis')}</p> : (
                            <>
                                <p className="text-xs text-ink-muted mb-2">{todays.filter(s => !s.done).length ? t('examPrep.countSessionsToGo', { count: todays.filter(s => !s.done).length }) : t('examPrep.doneForTodayNiceWork')}</p>
                                <ul className="space-y-1">{todays.map(s => <SessionRow key={s.id} session={s} onToggle={toggle} />)}</ul>
                            </>
                        )}
                    </section>
                    <section className="glass rounded-3xl p-5 text-sm text-ink-muted space-y-2" aria-label={t('examPrep.howThisPlanWorks')}>
                        <p><i className="bi bi-book text-accent mr-2" aria-hidden="true" />{t('examPrep.readATopicQuizIt')}</p>
                        <p><i className="bi bi-bullseye text-accent mr-2" aria-hidden="true" />{t('examPrep.topicsYouAnsweredWronglyCome')}</p>
                        <p><i className="bi bi-stars text-violet mr-2" aria-hidden="true" />{t('examPrep.theLastDaysBeforeThe')}</p>
                    </section>
                </aside>
            </div>
        </div>
    );
}
