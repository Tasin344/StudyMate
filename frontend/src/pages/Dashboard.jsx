import React, { useState, useEffect } from 'react';
import { AnimatedBar, CountUp, DueChip, EYEBROW, EmptyState, H1, KIND_ICON, LoadingSkeleton, ProgressRing, btn, firstName } from '../components/ui';
import { API, getAll } from '../lib/api';
import { OnboardingCard } from '../account/Onboarding';
import { FocusCard } from '../learner/insight';
import { StudyInvite } from '../research/StudyInvite';
import { locale, t, tEnum } from '../lib/i18n';
import { ClassBadge } from '../courses/ClassMode';

export function DashboardPage({ user }) {
    const [state, setState] = useState({ loading: true });
    useEffect(() => {
        let alive = true;
        Promise.all([
            API.get('/dashboard/summary/').catch(() => null),
            getAll('/deadlines/').catch(() => []),
            getAll('/assignments/').catch(() => []),
            getAll('/courses/').catch(() => []),
            API.get('/dashboard/analytics/').catch(() => null),
        ]).then(([summary, deadlines, assignments, courses, analytics]) => {
            if (alive) setState({ loading: false, summary: summary || {}, deadlines, assignments, courses, mastery: ((analytics && analytics.courses) || []).filter(c => c.attempt_count > 0) });
        });
        return () => { alive = false; };
    }, []);

    if (state.loading) return <LoadingSkeleton />;
    const s = state.summary;
    const codeOf = Object.fromEntries(state.courses.map(c => [c.id, c.code]));
    const upcoming = [
        ...state.deadlines.filter(d => !d.completed).map(d => ({ key: 'd' + d.id, title: d.title, due: d.due_at, meta: [codeOf[d.course], tEnum('deadlineKind', d.kind)], icon: KIND_ICON[d.kind] || 'bi-flag' })),
        ...state.assignments.filter(a => a.status === 'todo' || a.status === 'in_progress')
            .map(a => ({ key: 'a' + a.id, title: a.title, due: a.due_at, meta: [codeOf[a.course], a.status === 'in_progress' ? t('common.inProgress') : t('common.assignment')], icon: 'bi-journal-check' })),
    ].filter(x => x.due).sort((x, y) => new Date(x.due) - new Date(y.due)).slice(0, 5);
    const weekAhead = Date.now() + 7 * 86400000;
    const dueThisWeek = upcoming.filter(u => new Date(u.due).getTime() <= weekAhead).length;
    const cardsDue = s.flashcards_due || 0;
    const now = new Date();
    const hour = now.getHours();
    const greet = hour < 5 ? t('dashboard.goodNight') : hour < 12 ? t('dashboard.goodMorning') : hour < 18 ? t('dashboard.goodAfternoon') : t('dashboard.goodEvening');
    const name = firstName(user);
    const recent = [...state.courses].sort((a, b) => new Date(b.updated_at) - new Date(a.updated_at)).slice(0, 3);
    const summaryLine = (dueThisWeek || cardsDue)
        ? [dueThisWeek ? t('dashboard.dueThisWeek', { count: dueThisWeek }) : null, cardsDue ? t('dashboard.toReview', { count: cardsDue }) : null].filter(Boolean).join(' · ')
        : t('dashboard.youReAllCaughtUp');

    return (
        <div className="space-y-6">
            <header className="flex flex-col md:flex-row md:items-end justify-between gap-4">
                <div>
                    <p className={EYEBROW}>{now.toLocaleDateString(locale(), { weekday: 'long', month: 'long', day: 'numeric' })}</p>
                    <h1 className={H1}>{greet}{name ? ', ' : ''}<span className="text-accent">{name}</span></h1>
                    <p className="text-ink-muted mt-2">{summaryLine}</p>
                </div>
                <div className="flex flex-wrap gap-3">
                    <a href="#/chat" className={btn('ai')}><i className="bi bi-stars" />{t('dashboard.askTheTutor')}</a>
                    <a href="#/viva" className={btn('ghost')} data-testid="dashboard-viva"><i className="bi bi-mic" aria-hidden="true" />{t('viva.openViva')}</a>
                    <a href="#/courses" className={btn('ghost')}><i className="bi bi-plus-lg" />{t('common.newCourse')}</a>
                </div>
            </header>

            <OnboardingCard />
            <StudyInvite />
            <FocusCard />

            <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
                <section className="lg:col-span-2 glass rounded-3xl p-5 md:p-6" aria-labelledby="today-h">
                    <div className="flex items-center justify-between mb-4">
                        <h2 id="today-h" className="font-display text-xl font-semibold">{t('common.today')}</h2>
                        <a href="#/planner" className="text-sm text-ink-muted hover:text-ink">{t('common.planner')} <i className="bi bi-arrow-right" /></a>
                    </div>
                    <ul className="space-y-2 stagger">
                        {cardsDue > 0 && (
                            <li style={{ '--i': 0 }}>
                                <a href="#/review" className="flex items-center gap-4 p-4 rounded-2xl bg-violet/10 border border-violet/20 hover:border-violet/40 transition">
                                    <span className="w-11 h-11 shrink-0 rounded-xl bg-violet/20 text-violet flex items-center justify-center"><i className="bi bi-layers text-lg" /></span>
                                    <span className="flex-1 min-w-0">
                                        <span className="block font-medium">{t('dashboard.countFlashcardsDueForReview', { count: cardsDue })}</span>
                                        <span className="block text-xs text-ink-muted">{t('dashboard.aboutMinutes', { count: Math.max(1, Math.round(cardsDue * 0.2)) })}</span>
                                    </span>
                                    <span className={btn('primary', 'sm')}>{t('common.review')}</span>
                                </a>
                            </li>
                        )}
                        {upcoming.map((u, i) => (
                            <li key={u.key} style={{ '--i': i + 1 }}>
                                <a href="#/planner" className="flex items-center gap-4 p-3 rounded-2xl hover:bg-white/5 transition">
                                    <span className="w-10 h-10 shrink-0 rounded-xl bg-white/5 text-ink-muted flex items-center justify-center"><i className={`bi ${u.icon}`} /></span>
                                    <span className="flex-1 min-w-0">
                                        <span className="block text-sm font-medium truncate">{u.title}</span>
                                        <span className="block text-xs text-ink-muted">{u.meta.filter(Boolean).join(' · ')}</span>
                                    </span>
                                    <DueChip iso={u.due} />
                                </a>
                            </li>
                        ))}
                        {cardsDue === 0 && upcoming.length === 0 && (
                            <li className="flex flex-col items-center text-center py-8">
                                <span className="w-12 h-12 rounded-2xl bg-emerald/10 text-emerald flex items-center justify-center mb-3 pop-in"><i className="bi bi-check2-all text-xl" /></span>
                                <p className="font-medium">{t('dashboard.nothingDueSoon')}</p>
                                <p className="text-sm text-ink-muted mt-1 mb-4">{t('dashboard.planAheadOrTestYourself')}</p>
                                <div className="flex gap-2"><a href="#/planner" className={btn('ghost', 'sm')}>{t('dashboard.addADeadline')}</a><a href="#/quizzes" className={btn('primary', 'sm')}>{t('dashboard.takeAQuiz')}</a></div>
                            </li>
                        )}
                    </ul>
                </section>

                <aside className="glass rounded-3xl p-5 md:p-6 flex flex-col gap-5" aria-labelledby="progress-h">
                    <h2 id="progress-h" className="font-display text-xl font-semibold">{t('dashboard.yourProgress')}</h2>
                    <div className="flex items-center gap-5">
                        <ProgressRing value={s.average_score || 0} size={96} stroke={9} label={t('dashboard.averageQuizScoreAverageScore', { average_score: Math.round(s.average_score || 0) })}>
                            <span className="font-display text-2xl font-semibold"><CountUp value={s.average_score || 0} suffix="%" /></span>
                        </ProgressRing>
                        <div className="min-w-0">
                            <p className="text-sm font-medium">{t('dashboard.averageQuizScore')}</p>
                            <p className="text-xs text-ink-muted mt-1">{t('dashboard.bestBestScoreCountAttempts', { best_score: Math.round(s.best_score || 0), count: s.attempts || 0 })}</p>
                            <a href="#/analytics" className="text-xs text-accent hover:underline mt-2 inline-block">{t('dashboard.viewAnalytics')}</a>
                        </div>
                    </div>
                    <div className="grid grid-cols-3 gap-2 text-center">
                        {[['bi-fire', 'text-accent', s.streak_days, t('common.dayStreakLower')], ['bi-file-earmark-text', 'text-ink-muted', s.documents, t('dashboard.documentsLower')], ['bi-chat-dots', 'text-violet', s.questions_asked, t('dashboard.questionsLower')]].map(([icon, tone, v, label]) => (
                            <div key={label} className="rounded-2xl bg-white/5 py-3">
                                <i className={`bi ${icon} ${tone}`} />
                                <p className="font-display text-2xl font-semibold mt-1"><CountUp value={v || 0} /></p>
                                <p className="text-[11px] text-ink-muted">{label}</p>
                            </div>
                        ))}
                    </div>
                    {state.mastery.length > 0 && (
                        <div className="pt-4 border-t border-white/5 space-y-3">
                            <p className="text-xs font-semibold text-ink-muted uppercase tracking-widest">{t('dashboard.masteryByCourse')}</p>
                            {state.mastery.slice(0, 4).map(c => (
                                <a key={c.course_id} href={`#/courses/${c.course_id}`} className="block group">
                                    <div className="flex justify-between text-xs mb-1.5">
                                        <span className="font-mono text-ink-muted group-hover:text-accent transition">{c.course_code}</span>
                                        <span className="font-semibold">{Math.round(c.average_score || 0)}%</span>
                                    </div>
                                    <AnimatedBar value={c.average_score || 0} tone={c.average_score >= 80 ? 'emerald' : c.average_score >= 50 ? 'accent' : 'rose'} />
                                </a>
                            ))}
                        </div>
                    )}
                </aside>
            </div>

            <section aria-labelledby="continue-h">
                <div className="flex items-center justify-between mb-3">
                    <h2 id="continue-h" className="font-display text-xl font-semibold">{t('dashboard.continueLearning')}</h2>
                    <a href="#/courses" className="text-sm text-ink-muted hover:text-ink">{t('common.allCourses')} <i className="bi bi-arrow-right" /></a>
                </div>
                {recent.length === 0 ? (
                    <EmptyState icon="bi-journal-bookmark" title={t('common.noCoursesYet')} desc={t('dashboard.createACourseUploadYour')}
                                action={<a href="#/courses" className={btn('primary')}><i className="bi bi-plus-lg" />{t('common.createACourse')}</a>} />
                ) : (
                    <div className="grid grid-cols-1 md:grid-cols-3 gap-4 stagger">
                        {recent.map((c, i) => <CourseCard key={c.id} c={c} index={i} />)}
                    </div>
                )}
            </section>

            <nav aria-label={t('dashboard.shortcuts')} className="flex flex-wrap gap-2">
                {[['#/documents/clip', 'bi-scissors', t('common.clipAWebPage')], ['#/notes/new', 'bi-journal-plus', t('common.newNote')], ['#/review', 'bi-layers', t('common.flashcards')], ['#/knowledge-map', 'bi-diagram-3', t('common.knowledgeMap')]].map(([href, icon, label]) => (
                    <a key={href} href={href} className="inline-flex items-center gap-2 px-3.5 py-2 rounded-full bg-white/5 border border-white/5 text-sm text-ink-muted hover:text-ink hover:border-accent/30 transition">
                        <i className={`bi ${icon} text-accent`} />{label}
                    </a>
                ))}
            </nav>
        </div>
    );
}

export function CourseCard({ c, index = 0 }) {
    return (
        <a href={`#/courses/${c.id}`} style={{ '--i': index }} className="glass rounded-3xl p-5 lift group block">
            <div className="flex items-center gap-3 mb-5">
                <span className="w-11 h-11 shrink-0 rounded-xl bg-gradient-to-br from-accent/25 to-violet/20 text-accent font-display font-semibold flex items-center justify-center">
                    {(c.code || '?').replace(/\s+/g, '').slice(0, 2).toUpperCase()}
                </span>
                <span className="min-w-0">
                    <span className="block font-mono text-xs text-accent">{c.code}</span>
                    <span className="block font-medium truncate">{c.title}</span>
                </span>
            </div>
            {(c.role === 'member' || c.join_code) && <ClassBadge course={c} className="-mt-3 mb-3" />}
            <div className="flex items-center justify-between text-xs text-ink-muted">
                <span>{t('common.nDocuments', { count: c.document_count || 0 })} · {t('common.nQuizzes', { count: c.quiz_count || 0 })}</span>
                <i className="bi bi-arrow-right transition group-hover:translate-x-1 group-hover:text-accent" />
            </div>
        </a>
    );
}
