import React, { useState, useEffect } from 'react';
import { AnimatedBar, CountUp, EYEBROW, EmptyState, H1, LoadingSkeleton, ProgressRing, btn, fmtDate } from '../components/ui';
import { API } from '../lib/api';
import { t } from '../lib/i18n';

// ─── Analytics ─────────────────────────────────────────────────────────────────
export function ActivityCalendar({ days }) {
    if (!days.length) return <p className="text-sm text-ink-muted">{t('analytics.noActivityRecordedYet')}</p>;
    const max = Math.max(1, ...days.map(d => d.count || 0));
    const level = (n) => (!n ? 0 : Math.min(4, Math.ceil((n / max) * 4)));
    const first = new Date(days[0].date + 'T00:00:00');
    const lead = (first.getDay() + 6) % 7; // Monday-first rows
    const cells = Array(lead).fill(null).concat(days);
    const active = days.filter(d => d.count > 0).length;
    const total = days.reduce((s, d) => s + (d.count || 0), 0);
    const best = days.reduce((b, d) => (d.count > (b ? b.count : 0) ? d : b), null);
    return (
        <div>
            <div className="flex gap-3 overflow-x-auto pb-1">
                <div className="cal-labels text-[10px] text-ink-muted" aria-hidden="true">
                    {[t('analytics.mon'), '', t('analytics.wed'), '', t('analytics.fri'), '', t('analytics.sun')].map((d, i) => <span key={i}>{d}</span>)}
                </div>
                <div className="cal-grid" role="img" aria-label={t('analytics.activeActiveDaysInThe', { active, daysCount: days.length })}>
                    {cells.map((d, i) => d ? (
                        <span key={i} className={`cal-cell cal-${level(d.count)}`} title={`${fmtDate(d.date, { weekday: 'short', month: 'short', day: 'numeric' })}: ${t('analytics.countActivities', { count: d.count || 0 })}`} />
                    ) : <span key={i} />)}
                </div>
            </div>
            <div className="flex flex-wrap items-center justify-between gap-3 mt-4 text-xs text-ink-muted">
                <span>{t('analytics.activeDays', { count: active })} · {t('analytics.activities', { count: total })}{best ? ' · ' + t('analytics.busiest', { date: fmtDate(best.date) }) : ''}</span>
                <span className="inline-flex items-center gap-1.5">{t('analytics.less')}{[0, 1, 2, 3, 4].map(l => <span key={l} className={`cal-cell cal-${l}`} />)}{t('common.more')}</span>
            </div>
        </div>
    );
}

export function StudyMix({ study }) {
    const quiz = Math.round((study.quiz_seconds || 0) / 60);
    const reading = Math.round((study.reading_seconds || 0) / 60);
    const total = quiz + reading;
    const quizPct = total ? (quiz / total) * 100 : 0;
    return (
        <section className="glass rounded-3xl p-5 md:p-6" aria-labelledby="mix-h">
            <h2 id="mix-h" className="font-display text-xl font-semibold mb-4">{t('analytics.studyMix')}</h2>
            {total === 0 ? <p className="text-sm text-ink-muted">{t('analytics.noStudyTimeRecordedYet')}</p> : (
                <div className="flex items-center gap-6">
                    <ProgressRing value={quizPct} size={120} stroke={12} tone="accent" label={t('analytics.quizpctPercentOfStudyTime', { quizPct: Math.round(quizPct) })}>
                        <div className="text-center"><p className="font-display text-2xl font-semibold"><CountUp value={total} suffix={t('analytics.minutesSuffix')} /></p><p className="text-[10px] uppercase tracking-widest text-ink-muted">{t('analytics.total')}</p></div>
                    </ProgressRing>
                    <ul className="space-y-3 text-sm">
                        <li className="flex items-center gap-2"><span className="w-2.5 h-2.5 rounded-full bg-accent" /><span className="text-ink-muted">{t('common.quizzes')}</span><span className="font-semibold ml-auto pl-4">{t('analytics.quizMin', { quiz })}</span></li>
                        <li className="flex items-center gap-2"><span className="w-2.5 h-2.5 rounded-full bg-white/20" /><span className="text-ink-muted">{t('analytics.reading')}</span><span className="font-semibold ml-auto pl-4">{t('analytics.readingMin', { reading })}</span></li>
                        <li className="text-xs text-ink-muted pt-1">{t('analytics.readingTimeIsEstimatedFrom')}</li>
                    </ul>
                </div>
            )}
        </section>
    );
}

export function AnalyticsPage() {
    const [data, setData] = useState(null);
    const [loading, setLoading] = useState(true);
    useEffect(() => {
        let alive = true;
        API.get('/dashboard/analytics/').then(d => { if (alive) { setData(d); setLoading(false); } }).catch(() => { if (alive) setLoading(false); });
        return () => { alive = false; };
    }, []);
    if (loading) return <LoadingSkeleton />;
    if (!data) return <EmptyState icon="bi-graph-up" title={t('analytics.couldnTLoadAnalytics')} desc={t('analytics.tryAgainInAMoment')} action={<button onClick={() => window.location.reload()} className={btn('primary')}>{t('common.reload')}</button>} />;

    const courses = data.courses || [];
    const activity = data.streak_calendar || [];
    const study = data.study_time || {};
    const docs = (data.document_counts && data.document_counts.total) || data.total_documents || 0;
    const attempted = courses.filter(c => (c.attempt_count || 0) > 0);
    const overall = attempted.length ? attempted.reduce((s, c) => s + (c.average_score || 0) * c.attempt_count, 0) / attempted.reduce((s, c) => s + c.attempt_count, 0) : 0;
    const maxMins = Math.max(1, ...courses.map(c => c.study_time_minutes || 0));
    const toneFor = (v) => (v >= 80 ? 'emerald' : v >= 50 ? 'accent' : 'rose');
    const weakest = attempted.slice().sort((a, b) => a.average_score - b.average_score)[0];

    return (
        <div className="space-y-6">
            <header>
                <p className={EYEBROW}>{t('common.analytics')}</p>
                <h1 className={H1}>{t('analytics.howYouReDoing')}</h1>
                {weakest && weakest.average_score < 60 && (
                    <p className="text-ink-muted mt-2">{t('analytics.focusAreaText', { course: <a href={`#/courses/${weakest.course_id}`} className="text-accent hover:underline">{weakest.course_code}</a>, score: Math.round(weakest.average_score) })}</p>
                )}
            </header>

            <div className="grid grid-cols-2 lg:grid-cols-4 gap-4 stagger">
                {[
                    ['bi-bullseye', 'bg-accent/10 text-accent', overall, '%', t('analytics.averageScore')],
                    ['bi-clock-history', 'bg-violet/10 text-violet', study.total_minutes || 0, 'm', t('analytics.studyTime')],
                    ['bi-fire', 'bg-accent/10 text-accent', data.streak_days || 0, '', t('analytics.dayStreak')],
                    ['bi-file-earmark-text', 'bg-emerald/10 text-emerald', docs, '', t('analytics.documents')],
                ].map(([icon, toneCls, v, suffix, label], i) => (
                    <div key={label} style={{ '--i': i }} className="glass rounded-3xl p-5">
                        <span className={`w-9 h-9 rounded-xl flex items-center justify-center mb-3 ${toneCls}`}><i className={`bi ${icon}`} /></span>
                        <p className="font-display text-3xl md:text-4xl font-semibold"><CountUp value={v} suffix={suffix} /></p>
                        <p className="text-xs text-ink-muted mt-1">{label}</p>
                    </div>
                ))}
            </div>

            <div className="grid grid-cols-1 lg:grid-cols-[minmax(0,1.4fr)_minmax(0,1fr)] gap-4">
                <section className="glass rounded-3xl p-5 md:p-6" aria-labelledby="act-h">
                    <h2 id="act-h" className="font-display text-xl font-semibold mb-4">{t('analytics.activityLastActivitycountDays', { activityCount: activity.length || 30 })}</h2>
                    <ActivityCalendar days={activity} />
                </section>
                <StudyMix study={study} />
            </div>

            <section className="glass rounded-3xl p-5 md:p-6" aria-labelledby="course-h">
                <h2 id="course-h" className="font-display text-xl font-semibold mb-5">{t('analytics.byCourse')}</h2>
                {courses.length === 0 ? <p className="text-sm text-ink-muted">{t('analytics.noCoursesYet')}</p> : (
                    <div className="space-y-5">
                        {courses.map(c => {
                            const score = c.attempt_count ? (c.average_score || 0) : null;
                            return (
                                <a key={c.course_id} href={`#/courses/${c.course_id}`} className="grid grid-cols-1 md:grid-cols-[180px_minmax(0,1fr)_minmax(0,1fr)] gap-3 md:gap-6 items-center rounded-2xl -mx-2 px-2 py-2 hover:bg-white/5 transition">
                                    <div className="min-w-0">
                                        <p className="font-mono text-xs text-accent">{c.course_code}</p>
                                        <p className="text-sm font-medium truncate">{c.title}</p>
                                        <p className="text-[11px] text-ink-muted">{t('analytics.nDocs', { count: c.document_count || 0 })} · {t('common.nQuizzes', { count: c.quiz_count || 0 })}</p>
                                    </div>
                                    <div>
                                        <div className="flex justify-between text-xs mb-1.5"><span className="text-ink-muted">{t('analytics.mastery')}</span><span className="font-semibold">{score == null ? t('analytics.noAttempts') : Math.round(score) + '%'}</span></div>
                                        <AnimatedBar value={score || 0} tone={score == null ? 'accent' : toneFor(score)} />
                                    </div>
                                    <div>
                                        <div className="flex justify-between text-xs mb-1.5"><span className="text-ink-muted">{t('analytics.studyTime')}</span><span className="font-semibold">{t('analytics.studyTimeMinutesMin', { study_time_minutes: Math.round(c.study_time_minutes || 0) })}</span></div>
                                        <AnimatedBar value={((c.study_time_minutes || 0) / maxMins) * 100} tone="violet" />
                                    </div>
                                </a>
                            );
                        })}
                    </div>
                )}
            </section>
        </div>
    );
}

// ─── Knowledge map ─────────────────────────────────────────────────────────────
export function KnowledgeMapPage() {
    const [data, setData] = useState(null);
    const [loading, setLoading] = useState(true);
    useEffect(() => {
        let alive = true;
        API.get('/dashboard/knowledge-map/').then(d => { if (alive) { setData(d); setLoading(false); } }).catch(() => { if (alive) setLoading(false); });
        return () => { alive = false; };
    }, []);
    if (loading) return <LoadingSkeleton />;
    if (!data) return <EmptyState icon="bi-diagram-3" title={t('analytics.couldnTLoadTheKnowledge')} />;

    const nodes = data.nodes || [];
    const groups = [
        { key: 'course', label: t('common.courses'), icon: 'bi-journal-bookmark', cls: 'bg-accent/10 text-accent' },
        { key: 'topic', label: t('common.topics'), icon: 'bi-lightbulb', cls: 'bg-violet/10 text-violet' },
        { key: 'document', label: t('analytics.documents'), icon: 'bi-file-earmark-text', cls: 'bg-emerald/10 text-emerald' },
    ];
    return (
        <div className="space-y-6">
            <header>
                <p className={EYEBROW}>{t('common.knowledgeMap')}</p>
                <h1 className={H1}>{t('analytics.whatYouReLearning')}</h1>
                <p className="text-ink-muted mt-2">{t('analytics.countConnectionsBetweenYourCourses', { count: (data.links || []).length })}</p>
            </header>
            {nodes.length === 0 ? <EmptyState icon="bi-diagram-3" title={t('analytics.nothingMappedYet')} desc={t('analytics.uploadMaterialToACourse')} /> : (
                <div className="grid grid-cols-1 md:grid-cols-3 gap-4 stagger">
                    {groups.map((g, gi) => {
                        const items = nodes.filter(n => n.group === g.key);
                        return (
                            <section key={g.key} style={{ '--i': gi }} className="glass rounded-3xl p-5">
                                <h2 className="font-display text-lg font-semibold mb-4 flex items-center gap-2"><i className={`bi ${g.icon}`} />{g.label}<span className="text-xs text-ink-muted font-sans font-normal">{items.length}</span></h2>
                                <div className="flex flex-wrap gap-2">
                                    {items.map(n => <span key={n.id} className={`px-3 py-1.5 rounded-xl text-sm max-w-full truncate ${g.cls}`}>{n.label}</span>)}
                                    {items.length === 0 && <p className="text-sm text-ink-muted">{t('analytics.noneYet')}</p>}
                                </div>
                            </section>
                        );
                    })}
                </div>
            )}
        </div>
    );
}
