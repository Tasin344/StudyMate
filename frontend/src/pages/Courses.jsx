import React, { useState, useEffect, useCallback, useRef } from 'react';
import { AnimatedBar, CountUp, DocStatus, EYEBROW, EmptyState, FIELD, H1, ICON_BTN, ICON_BTN_DANGER, LABEL, LoadingSkeleton, MenuButton, Modal, ProgressRing, Tabs, btn, fmtDate, reducedMotion, ui } from '../components/ui';
import { API, getAll } from '../lib/api';
import { useDocPolling, useMediaQuery } from '../lib/hooks';
import { CourseCard } from './Dashboard';
import { ClipUrlModal, DocumentUploadModal, YouTubeClipModal } from './Library';
import { CourseTutor } from './Tutor';
import { ShortAnswerField, ShortAnswerResult, TYPE_LABEL, TrueFalseChoice, isAnswered, toneStyles } from '../learning/questions';
import { PracticeMistakesButton } from '../learning/practice';
import { ShareModal } from '../learning/sharing';
import { QuizInsight } from '../learner/insight';
import { t, tEnum } from '../lib/i18n';
import { DiagnosticCard } from '../learner/Diagnostic';
import { ClassBadge, ClassShareModal, JoinClassModal, MemberBar } from '../courses/ClassMode';
import { CourseTools } from '../courses/CourseTools';
import { cleanSnippet } from '../courses/snippet';
import { FreshQuizPanel, NewQuestionsButton, freshQuizError, makeFreshQuiz, savedQuizSettings } from '../learning/freshQuiz';

// ─── Courses ───────────────────────────────────────────────────────────────────
/** New course, or (``course`` given) edit its details and delete it - the owner's only. */
export function CourseCreateModal({ onClose, onCreated, course = null, onSaved, onDeleted }) {
    const editing = !!course;
    const [form, setForm] = useState(() => {
        const blank = { code: '', title: '', description: '', semester: '', instructor: '', color: 'indigo' };
        if (!editing) return blank;
        return Object.fromEntries(Object.keys(blank).map(k => [k, course[k] ?? blank[k]]));
    });
    const [loading, setLoading] = useState(false);
    const [error, setError] = useState('');
    const set = (k, v) => setForm(f => ({ ...f, [k]: v }));

    const submit = async (e) => {
        e.preventDefault();
        setLoading(true); setError('');
        try {
            if (editing) {
                const saved = await API.patch(`/courses/${course.id}/`, form);
                onSaved(saved); onClose(); ui.toast(t('courses.saved'), 'success');
            } else {
                const created = await API.post('/courses/', form);
                if (created) { onCreated(created); onClose(); ui.toast(t('courses.codeCreated', { code: created.code }), 'success'); }
            }
        } catch (err) { setError(err.message); }
        finally { setLoading(false); }
    };

    const remove = async () => {
        const members = course.member_count || 0;
        const ok = await ui.confirm({
            title: t('courses.deleteTitle', { code: course.code }),
            body: t('courses.deleteBody') + (members ? ' ' + t('courses.deleteBodyClass', { count: members }) : ''),
            confirmLabel: t('courses.deleteCourse'), danger: true,
        });
        if (!ok) return;
        setLoading(true);
        try {
            await API.delete(`/courses/${course.id}/`);
            ui.toast(t('courses.deleted', { code: course.code }), 'success');
            onClose(); onDeleted();
        } catch (err) { setError(err.message); setLoading(false); }
    };

    return (
        <Modal title={editing ? t('courses.editTitle', { code: course.code }) : t('common.newCourse')} onClose={onClose} width="max-w-lg">
            {error && <div className="mb-4 px-4 py-3 rounded-xl bg-rose/10 border border-rose/20 text-rose text-sm" role="alert">{error}</div>}
            <form onSubmit={submit} className="space-y-4">
                <div className="grid grid-cols-2 gap-3">
                    <div><label className={LABEL} htmlFor="c-code">{t('courses.code')}</label><input id="c-code" autoFocus value={form.code} onChange={e => set('code', e.target.value)} className={FIELD} placeholder={t('courses.cse401')} required /></div>
                    <div><label className={LABEL} htmlFor="c-sem">{t('courses.semester')}</label><input id="c-sem" value={form.semester} onChange={e => set('semester', e.target.value)} className={FIELD} placeholder={t('courses.fall2026')} /></div>
                </div>
                <div><label className={LABEL} htmlFor="c-title">{t('common.title')}</label><input id="c-title" value={form.title} onChange={e => set('title', e.target.value)} className={FIELD} placeholder={t('courses.softwareDevelopmentIv')} required /></div>
                <div><label className={LABEL} htmlFor="c-inst">{t('courses.instructor')}</label><input id="c-inst" value={form.instructor} onChange={e => set('instructor', e.target.value)} className={FIELD} placeholder={t('courses.profName')} /></div>
                <div><label className={LABEL} htmlFor="c-desc">{t('courses.description')}</label><textarea id="c-desc" value={form.description} onChange={e => set('description', e.target.value)} className={FIELD} rows={3} placeholder={t('courses.whatTheCourseCovers')} /></div>
                <div className="flex gap-3 pt-2">
                    <button type="button" onClick={onClose} className={btn('ghost') + ' flex-1'}>{t('common.cancel')}</button>
                    <button type="submit" disabled={loading} className={btn('primary') + ' flex-1'}>
                        {editing ? (loading ? t('courses.saving') : t('courses.saveChanges')) : (loading ? t('common.creating') : t('courses.createCourse'))}
                    </button>
                </div>
            </form>
            {editing && (
                <section aria-labelledby="c-danger-h" className="mt-6 pt-5 border-t border-white/10">
                    <h3 id="c-danger-h" className="text-sm font-medium text-rose">{t('courses.deleteCourse')}</h3>
                    <p className="text-xs text-ink-muted mt-1 mb-3">
                        {t('courses.deleteHint')}{course.member_count ? ' ' + t('courses.deleteBodyClass', { count: course.member_count }) : ''}
                    </p>
                    <button type="button" onClick={remove} disabled={loading} className={btn('subtle', 'sm') + ' text-rose'} data-testid="course-delete">
                        <i className="bi bi-trash3" aria-hidden="true" />{t('courses.deleteCourse')}
                    </button>
                </section>
            )}
        </Modal>
    );
}

export function DocumentRow({ d, showCourse, onRemove, index = 0 }) {
    const icon = { pdf: 'bi-file-earmark-pdf', docx: 'bi-file-earmark-word', pptx: 'bi-file-earmark-slides', txt: 'bi-file-earmark-text', md: 'bi-markdown' }[d.file_type] || 'bi-file-earmark';
    const meta = [showCourse && d.course_code, d.page_count ? t('courses.countPages', { count: d.page_count }) : null, d.file_type_display || String(d.file_type || '').toUpperCase(), fmtDate(d.created_at)].filter(Boolean).join(' · ');
    // The summary without the course code / title / heading it often starts with (offline summaries
    // are the document's first words).
    const snippet = cleanSnippet(d.summary, { title: d.title, code: d.course_code });
    const canRemove = onRemove && d.is_mine !== false;
    // Read stays visible; downloading and removing live in the row's options menu.
    const options = [
        d.status === 'ready' && { label: t('common.download'), icon: 'bi-download', href: `/api/documents/${d.id}/download/`, download: true, testId: 'document-download' },
        canRemove && { label: t('common.remove'), icon: 'bi-trash3', danger: true, onSelect: () => onRemove(d), testId: 'document-remove' },
    ].filter(Boolean);
    // Phones: title and summary get the full width, the actions a row of their own underneath.
    return (
        <div style={{ '--i': index }} className="glass rounded-2xl p-4 grid grid-cols-[auto_minmax(0,1fr)] sm:grid-cols-[auto_minmax(0,1fr)_auto] gap-x-4 gap-y-2 items-start group" data-testid="document-row">
            <span className="w-11 h-11 shrink-0 rounded-xl bg-accent/10 text-accent flex items-center justify-center sm:row-span-2"><i className={`bi ${icon} text-lg`} aria-hidden="true" /></span>
            <div className="min-w-0 self-center sm:self-start">
                <div className="flex items-center gap-x-2 gap-y-1 flex-wrap">
                    <h3 className="font-medium line-clamp-2 break-words min-w-0">{d.status === 'ready' ? <a href={`#/read/${d.id}`} className="hover:text-accent transition">{d.title}</a> : d.title}</h3>
                    <DocStatus status={d.status} />
                </div>
                <p className="text-xs text-ink-muted mt-0.5">{meta}</p>
            </div>
            {(snippet || (d.status === 'failed' && d.status_message)) && (
                <div className="col-span-2 sm:col-span-1 sm:col-start-2 min-w-0">
                    {snippet && <p className="text-sm text-ink-muted line-clamp-3 sm:line-clamp-2" data-testid="document-snippet">{snippet}</p>}
                    {d.status === 'failed' && d.status_message && <p className="text-xs text-rose mt-1">{d.status_message}</p>}
                </div>
            )}
            <div className="col-span-2 sm:col-span-1 sm:col-start-3 sm:row-start-1 flex items-center justify-end gap-1 shrink-0 -mb-1 sm:mb-0">
                {d.status === 'ready' && <a href={`#/read/${d.id}`} className={btn('subtle', 'sm')}><i className="bi bi-book" aria-hidden="true" />{t('common.read')}</a>}
                {options.length > 0 && (
                    <MenuButton label={t('courses.optionsForTitle', { title: d.title })} title={t('courses.materialOptions')} icon="bi-three-dots-vertical"
                                iconOnly items={options} testId="document-options" triggerClassName={ICON_BTN + ' !w-9 !h-9'} />
                )}
            </div>
        </div>
    );
}

export function QuizCard({ q, onStart, onRemove, onShare, showCourse, index = 0 }) {
    const best = q.best_score;
    const tone = best >= 80 ? 'emerald' : best >= 50 ? 'accent' : 'rose';
    return (
        <div style={{ '--i': index }} className="glass rounded-3xl p-5 flex flex-col gap-4 lift group">
            <div className="flex items-start gap-4">
                {best != null ? (
                    <ProgressRing value={best} size={52} stroke={5} tone={tone} label={t('courses.bestScoreBestPercent', { best: Math.round(best) })}>
                        <span className="text-xs font-semibold">{Math.round(best)}%</span>
                    </ProgressRing>
                ) : (
                    <span className="w-[52px] h-[52px] shrink-0 rounded-full border border-dashed border-white/15 flex items-center justify-center text-ink-muted" title={t('courses.notAttemptedYet')}><i className="bi bi-hourglass" /></span>
                )}
                <div className="flex-1 min-w-0">
                    <h3 className="font-display text-lg font-semibold leading-snug">{q.title}</h3>
                    <p className="text-xs text-ink-muted mt-1">{[showCourse && q.course_code, t('courses.countQuestions', { count: q.question_count || 0 }), tEnum('difficulty', q.difficulty), fmtDate(q.created_at)].filter(Boolean).join(' · ')}</p>
                </div>
                {onShare && <button onClick={() => onShare(q)} aria-label={t('courses.shareQuizTitle', { title: q.title })} className={ICON_BTN + ' hover-reveal'}><i className="bi bi-share" /></button>}
                {onRemove && <button onClick={() => onRemove(q)} aria-label={t('courses.deleteQuizTitle', { title: q.title })} className={ICON_BTN_DANGER + ' hover-reveal'}><i className="bi bi-trash3" /></button>}
            </div>
            <button onClick={() => onStart(q)} className={btn(best != null ? 'subtle' : 'primary', 'sm') + ' self-start'}>
                <i className={`bi ${best != null ? 'bi-arrow-repeat' : 'bi-play-fill'}`} />{best != null ? t('courses.retake') : t('common.startQuiz')}
            </button>
        </div>
    );
}

/** ``onOpenQuiz(quiz)`` opens another quiz (the "New questions" one); default: its #/quizzes page. */
export function QuizRunner({ quizId, onExit, exitLabel = t('courses.back'), onOpenQuiz }) {
    const [quiz, setQuiz] = useState(null);
    const [answers, setAnswers] = useState({});
    const [result, setResult] = useState(null);
    const [submitting, setSubmitting] = useState(false);
    const [startedAt, setStartedAt] = useState(null);
    const [error, setError] = useState('');
    const mountedRef = useRef(true);

    const load = useCallback(() => {
        setQuiz(null); setResult(null); setAnswers({}); setError('');
        API.get('/quizzes/' + quizId + '/')
            .then(d => { if (mountedRef.current) { setQuiz(d); setStartedAt(Date.now()); } })
            .catch(e => { if (mountedRef.current) setError(e.message || t('courses.couldNotLoadTheQuiz')); });
    }, [quizId]);
    useEffect(() => { mountedRef.current = true; load(); return () => { mountedRef.current = false; }; }, [load]);

    const questions = (quiz && quiz.questions) || [];
    const answered = questions.filter(q => isAnswered(q, answers[q.id])).length;
    const setAnswer = (id, value) => setAnswers(a => ({ ...a, [id]: value }));

    const submit = async () => {
        const missing = questions.length - answered;
        if (missing > 0) {
            const ok = await ui.confirm({ title: t('courses.submitWithCountUnansweredQuestions', { count: missing }), body: t('courses.unansweredQuestionsScoreZero'), confirmLabel: t('courses.submitAnyway') });
            if (!ok) return;
        }
        setSubmitting(true);
        try {
            const elapsed = startedAt ? Math.round((Date.now() - startedAt) / 1000) : 0;
            const res = await API.post('/quizzes/' + quizId + '/submit/', { answers, time_taken_seconds: elapsed });
            if (mountedRef.current && res) { setResult(res); window.scrollTo({ top: 0, behavior: reducedMotion() ? 'auto' : 'smooth' }); }
        } catch (e) { ui.toast(e.message, 'error'); }
        finally { if (mountedRef.current) setSubmitting(false); }
    };

    const back = <button onClick={onExit} className="text-sm text-ink-muted hover:text-ink transition inline-flex items-center gap-2"><i className="bi bi-arrow-left" />{exitLabel}</button>;

    if (error) return <div className="space-y-4">{back}<EmptyState icon="bi-exclamation-circle" title={t('courses.couldnTOpenThisQuiz')} desc={error} /></div>;
    if (!quiz) return <LoadingSkeleton />;

    if (result) {
        const a = result.attempt || result;
        const pct = Number(a.percentage != null ? a.percentage : 0);
        const tone = pct >= 80 ? 'emerald' : pct >= 50 ? 'accent' : 'rose';
        const verdict = pct >= 80 ? t('courses.excellentWork') : pct >= 50 ? t('courses.goodEffort') : t('courses.keepPractising');
        return (
            <div className="space-y-6">
                {back}
                <section className="glass rounded-3xl p-6 md:p-8 flex flex-col md:flex-row items-center gap-8" aria-labelledby="result-h">
                    <ProgressRing value={pct} size={148} stroke={12} tone={tone} label={t('courses.scorePctPercent', { pct: Math.round(pct) })}>
                        <span className="font-display text-4xl font-semibold"><CountUp value={pct} suffix="%" /></span>
                    </ProgressRing>
                    <div className="text-center md:text-left">
                        <p className="font-mono text-xs uppercase tracking-widest text-ink-muted mb-1">{quiz.title}</p>
                        <h2 id="result-h" className="font-display text-3xl font-semibold mb-2">{verdict}</h2>
                        <p className="text-ink-muted">{t('courses.correctCountOfQuestionCount', { correct_count: a.correct_count, question_count: a.question_count, score: a.score, total_points: a.total_points })}</p>
                        {(result.incorrect_topics || []).length > 0 && <p className="text-sm text-ink-muted mt-2"><i className="bi bi-bookmark text-accent mr-1" />{t('courses.revisitIncorrectTopics', { incorrect_topics: result.incorrect_topics.join(', ') })}</p>}
                        {result.grading && result.grading.note && <p className="text-xs text-ink-muted mt-2"><i className="bi bi-info-circle mr-1" />{result.grading.note}</p>}
                        <div className="flex flex-wrap gap-3 mt-5 justify-center md:justify-start">
                            <NewQuestionsButton quiz={quiz} onCreated={q => (onOpenQuiz ? onOpenQuiz(q) : (window.location.hash = '#/quizzes/' + q.id))} />
                            <button onClick={load} className={btn('ghost')}><i className="bi bi-arrow-repeat" />{t('courses.retake')}</button>
                            <button onClick={onExit} className={btn('ghost')}>{exitLabel}</button>
                        </div>
                        <p className="text-xs text-ink-muted mt-3">{t('freshQuiz.resultHint')}</p>
                    </div>
                </section>
                <QuizInsight result={result} courseId={quiz.course} />
                <h3 className="font-display text-xl font-semibold">{t('courses.reviewYourAnswers')}</h3>
                <ol className="space-y-4 stagger">
                    {(result.results || []).map((r, i) => { const tone = toneStyles(r); return (
                        <li key={r.question_id} style={{ '--i': i }} className={`glass rounded-3xl p-5 border ${tone.ring}`}>
                            <div className="flex items-start gap-3 mb-3">
                                <span className={`w-7 h-7 shrink-0 rounded-full flex items-center justify-center text-sm pop-in ${tone.chip}`}
                                      role="img" aria-label={tone.label}><i className={`bi ${tone.icon}`} /></span>
                                <div className="min-w-0">
                                    {r.question_type && r.question_type !== 'mcq' && <p className="text-[11px] uppercase tracking-widest text-ink-muted mb-0.5">{TYPE_LABEL[r.question_type]}</p>}
                                    <p className="font-medium">{r.question}</p>
                                </div>
                            </div>
                            {r.question_type === 'short_answer' ? <ShortAnswerResult r={r} /> : <div className="space-y-2 sm:ml-10">
                                {(r.options || []).map((opt, oi) => {
                                    const isCorrect = oi === r.correct_index;
                                    const isChosen = r.chosen_index != null && Number(r.chosen_index) === oi;
                                    const cls = isCorrect ? 'bg-emerald/10 border-emerald/30 text-ink' : isChosen ? 'bg-rose/10 border-rose/30 text-ink shake' : 'border-transparent text-ink-muted';
                                    return (
                                        <div key={oi} className={`flex items-center gap-3 px-3 py-2 rounded-xl border text-sm ${cls}`}>
                                            <i className={`bi ${isCorrect ? 'bi-check-circle-fill text-emerald' : isChosen ? 'bi-x-circle-fill text-rose' : 'bi-circle opacity-30'}`} />
                                            <span className="flex-1">{opt}</span>
                                            {isChosen && <span className="text-[11px] text-ink-muted">{t('common.yourAnswer')}</span>}
                                        </div>
                                    );
                                })}
                                {r.chosen_index == null && <p className="text-xs text-ink-muted">{t('common.notAnswered')}</p>}
                            </div>}
                            {r.explanation && <p className="sm:ml-10 mt-3 text-sm text-ink-muted"><i className="bi bi-lightbulb text-accent mr-1.5" />{r.explanation}</p>}
                            {r.source_citation && (r.source_document
                                ? <a href={`#/read/${r.source_document}?page=${r.source_page || 1}`} className="sm:ml-10 mt-1 inline-flex items-center text-xs text-ink-muted/80 hover:text-accent transition"><i className="bi bi-file-earmark-text mr-1" />{r.source_citation}</a>
                                : <p className="sm:ml-10 mt-1 text-xs text-ink-muted/80"><i className="bi bi-file-earmark-text mr-1" />{r.source_citation}</p>)}
                        </li>
                    ); })}
                </ol>
            </div>
        );
    }

    const progress = questions.length ? (answered / questions.length) * 100 : 0;
    return (
        <div className="space-y-6">
            {back}
            <header className="flex flex-col md:flex-row md:items-end justify-between gap-3">
                <div>
                    <p className={EYEBROW}>{[quiz.course_code, tEnum('difficulty', quiz.difficulty)].filter(Boolean).join(' · ')}</p>
                    <h1 className="font-display text-3xl md:text-4xl font-semibold tracking-tight">{quiz.title}</h1>
                </div>
                <p className="text-sm text-ink-muted" aria-live="polite">{t('courses.answeredOfCountQuestionsAnswered', { answered, count: questions.length })}</p>
            </header>
            <AnimatedBar value={progress} />
            <div className="space-y-4 stagger">
                {questions.map((q, qi) => (
                    <fieldset key={q.id} style={{ '--i': qi }} className="glass rounded-3xl p-5 md:p-6">
                        <legend className="sr-only">{t('courses.questionQi', { qi: qi + 1 })}</legend>
                        {q.question_type && q.question_type !== 'mcq' && <p className="text-[11px] uppercase tracking-widest text-ink-muted mb-1">{TYPE_LABEL[q.question_type]}</p>}
                        <p className="font-medium mb-4"><span className="text-accent font-mono text-sm mr-2">{String(qi + 1).padStart(2, '0')}</span>{q.text}</p>
                        {q.question_type === 'true_false' ? <TrueFalseChoice q={q} value={answers[q.id]} onChange={v => setAnswer(q.id, v)} />
                            : q.question_type === 'short_answer' ? <ShortAnswerField q={q} value={answers[q.id]} onChange={v => setAnswer(q.id, v)} />
                            : <div className="grid gap-2">
                            {(q.options || []).map((opt, oi) => {
                                const chosen = answers[q.id] === oi;
                                return (
                                    <label key={oi} className={`quiz-option flex items-center gap-3 p-3 rounded-xl cursor-pointer border transition ${chosen ? 'bg-accent/10 border-accent/40' : 'bg-white/5 border-transparent hover:bg-white/10'}`}>
                                        <input type="radio" name={'q-' + q.id} checked={chosen} onChange={() => setAnswer(q.id, oi)} className="sr-only" />
                                        <span className={`w-7 h-7 shrink-0 rounded-lg flex items-center justify-center text-xs font-semibold transition ${chosen ? 'bg-accent text-zinc-950 pop-in' : 'bg-white/10 text-ink-muted'}`}>{String.fromCharCode(65 + oi)}</span>
                                        <span className="text-sm">{opt}</span>
                                    </label>
                                );
                            })}
                        </div>}
                    </fieldset>
                ))}
            </div>
            <button onClick={submit} disabled={submitting} className={btn('primary', 'lg') + ' w-full'}>{submitting ? t('courses.scoring') : t('courses.submitAnswers')}</button>
        </div>
    );
}

export function CourseDetailPage({ courseId }) {
    const isWide = useMediaQuery('(min-width: 1024px)');
    const isSmUp = useMediaQuery('(min-width: 640px)');
    const [course, setCourse] = useState(null);
    const [docs, setDocs] = useState([]);
    const [quizzes, setQuizzes] = useState([]);
    const [loading, setLoading] = useState(true);
    const [tab, setTab] = useState('materials');
    const [activeQuizId, setActiveQuizId] = useState(null);
    const [quizReturns, setQuizReturns] = useState(0);
    const [generating, setGenerating] = useState(false);
    const [quizSize, setQuizSize] = useState(() => savedQuizSettings(courseId).count);
    const [modal, setModal] = useState(null);
    const [sharing, setSharing] = useState(null);
    const [classOpen, setClassOpen] = useState(false);
    const [editOpen, setEditOpen] = useState(false);
    const mountedRef = useRef(true);

    const loadQuizzes = useCallback(() => getAll('/quizzes/?course=' + courseId).then(q => { if (mountedRef.current) setQuizzes(q); }).catch(() => {}), [courseId]);

    useEffect(() => {
        mountedRef.current = true;
        setLoading(true);
        Promise.all([
            API.get('/courses/' + courseId + '/').catch(() => null),
            getAll('/documents/?course=' + courseId).catch(() => []),
            getAll('/quizzes/?course=' + courseId).catch(() => []),
        ]).then(([c, d, q]) => {
            if (!mountedRef.current) return;
            setCourse(c); setDocs(d); setQuizzes(q); setLoading(false);
        });
        return () => { mountedRef.current = false; };
    }, [courseId]);

    useDocPolling(docs, setDocs);
    useEffect(() => { if (isWide && tab === 'tutor') setTab('materials'); }, [isWide, tab]);

    const generateQuiz = async () => {
        if (!docs.some(d => d.status === 'ready')) { ui.toast(t('courses.addCourseMaterialFirstQuizzes'), 'info'); setTab('materials'); return; }
        setGenerating(true);
        try {
            // Fresh every time, with the size and difficulty last picked for this course.
            const quiz = await makeFreshQuiz(courseId, savedQuizSettings(courseId));
            if (!mountedRef.current || !quiz) return;
            setQuizzes(prev => [quiz, ...prev]);
            setTab('quizzes');
            ui.toast(t('courses.titleIsReady', { title: quiz.title || t('courses.newQuiz') }), 'success');
        } catch (e) { if (mountedRef.current) ui.toast(freshQuizError(e), e && e.code === 'no_new_questions' ? 'info' : 'error'); }
        finally { if (mountedRef.current) setGenerating(false); }
    };

    const removeDoc = async (d) => {
        const ok = await ui.confirm({ title: t('common.removeThisMaterial'), body: t('courses.titleWillBeDeletedAnd', { title: d.title }), confirmLabel: t('common.remove'), danger: true });
        if (!ok) return;
        try { await API.delete('/documents/' + d.id + '/remove/'); setDocs(prev => prev.filter(x => x.id !== d.id)); ui.toast(t('common.materialRemoved'), 'success'); }
        catch (e) { ui.toast(e.message, 'error'); }
    };

    const removeQuiz = async (q) => {
        const ok = await ui.confirm({ title: t('common.deleteThisQuiz'), body: t('common.itsAttemptsAndScoresAre'), confirmLabel: t('common.delete'), danger: true });
        if (!ok) return;
        try { await API.delete('/quizzes/' + q.id + '/'); setQuizzes(prev => prev.filter(x => x.id !== q.id)); ui.toast(t('common.quizDeleted'), 'success'); }
        catch (e) { ui.toast(e.message, 'error'); }
    };

    if (loading) return <LoadingSkeleton />;
    if (!course) return <EmptyState icon="bi-journal-bookmark" title={t('courses.courseNotFound')} desc={t('common.itMayHaveBeenDeleted')} action={<a href="#/courses" className={btn('primary')}>{t('common.allCourses')}</a>} />;
    const openNewQuiz = (q) => { setQuizzes(prev => [q, ...prev.filter(x => x.id !== q.id)]); setActiveQuizId(q.id); };
    if (activeQuizId) return <QuizRunner quizId={activeQuizId} exitLabel={t('courses.backToCode', { code: course.code })} onOpenQuiz={openNewQuiz} onExit={() => { setActiveQuizId(null); setTab('quizzes'); loadQuizzes(); setQuizReturns(n => n + 1); }} />;

    const meta = [course.description, course.semester, course.instructor].filter(Boolean).join(' · ');
    const isOwner = course.role !== 'member';
    const tabs = [
        { id: 'materials', label: t('courses.materials'), icon: 'bi-collection', count: docs.length },
        { id: 'quizzes', label: t('common.quizzes'), icon: 'bi-patch-question', count: quizzes.length },
    ].concat(isWide ? [] : [{ id: 'tutor', label: t('common.tutor'), icon: 'bi-stars' }]);
    const addItems = [
        { label: t('courses.uploadAFile'), hint: t('courses.pdfDocxPptxTxtOr'), icon: 'bi-cloud-arrow-up', onSelect: () => setModal('upload') },
        { label: t('common.clipAWebPage'), hint: t('courses.saveAnArticleAsCourse'), icon: 'bi-scissors', onSelect: () => setModal('clip') },
        { label: t('common.youtubeTranscript'), hint: t('courses.turnALectureVideoInto'), icon: 'bi-youtube', onSelect: () => setModal('youtube') },
    ];
    const handleAdded = (doc) => { if (doc) { setDocs(prev => [doc, ...prev]); setTab('materials'); ui.toast(t('courses.addedTitleProcessing', { title: doc.title }), 'success'); } };

    return (
        <div className="space-y-6">
            <div>
                <a href="#/courses" className="text-sm text-ink-muted hover:text-ink transition inline-flex items-center gap-2 mb-4"><i className="bi bi-arrow-left" />{t('common.courses')}</a>
                <div className="flex items-start justify-between gap-4">
                    <div className="min-w-0">
                        <p className={EYEBROW}>{course.code} <ClassBadge course={course} className="ml-2 align-middle normal-case tracking-normal font-sans" /></p>
                        <h1 className={H1}>{course.title}</h1>
                        {meta && <p className="text-ink-muted mt-2 max-w-3xl">{meta}</p>}
                    </div>
                    {isOwner && (
                        <div className="flex items-center gap-2 shrink-0 pt-1">
                            <MenuButton label={t('courses.addMaterial')} icon="bi-plus-lg" items={addItems} kind="primary" iconOnly={!isSmUp} />
                            <MenuButton label={t('courses.options')} icon="bi-three-dots" iconOnly testId="course-more" items={[
                                { label: t('courses.editCourse'), icon: 'bi-pencil', onSelect: () => setEditOpen(true), testId: 'course-edit' },
                                { label: course.join_code ? t('classes.manage') : t('classes.shareShort'), icon: 'bi-people', onSelect: () => setClassOpen(true), testId: 'course-class' },
                            ]} />
                        </div>
                    )}
                </div>
            </div>

            <CourseTools courseId={courseId} onQuiz={generateQuiz} generating={generating} quizCount={quizSize} />

            {!isOwner && <MemberBar course={course} onLeft={() => { window.location.hash = '#/courses'; }} />}
            <DiagnosticCard courseId={courseId} onOpen={setActiveQuizId} refreshKey={quizReturns} />

            <div className="grid grid-cols-1 lg:grid-cols-[minmax(0,1fr)_380px] xl:grid-cols-[minmax(0,1fr)_420px] gap-6 items-start">
                <div className="min-w-0">
                    <Tabs tabs={tabs} value={tab} onChange={setTab} label={t('courses.courseSections')} />
                    <div key={tab} className="mt-5 fade-in" role="tabpanel">
                        {tab === 'materials' && (docs.length === 0 ? (!isOwner ? (
                            <EmptyState icon="bi-collection" title={t('courses.noMaterialYet')} desc={t('classes.noMaterialMember', { owner: course.owner_name })} />
                        ) : (
                            <EmptyState icon="bi-collection" title={t('courses.noMaterialYet')} desc={t('courses.uploadLectureNotesOrSlides')}
                                        action={<><button onClick={() => setModal('upload')} className={btn('primary')}><i className="bi bi-cloud-arrow-up" />{t('courses.uploadAFile')}</button><button onClick={() => setModal('clip')} className={btn('ghost')}><i className="bi bi-scissors" />{t('common.clipAWebPage')}</button></>} />
                        )) : (
                            <div className="space-y-3 stagger">{docs.map((d, i) => <DocumentRow key={d.id} d={d} index={i} onRemove={removeDoc} />)}</div>
                        ))}
                        {tab === 'quizzes' && docs.some(d => d.status === 'ready') && (
                            <FreshQuizPanel courseId={courseId} onCreated={openNewQuiz} onSettings={s => setQuizSize(s.count)} />
                        )}
                        {tab === 'quizzes' && (quizzes.length === 0 ? (
                            <EmptyState icon="bi-patch-question" title={t('common.noQuizzesYet')} desc={t('courses.generateAQuizFromThis')}
                                        action={<button onClick={generateQuiz} disabled={generating} className={btn('ai')}><i className="bi bi-stars" />{t('courses.generateQuiz')}</button>} />
                        ) : (
                            <>
                                {quizzes.some(q => q.best_score != null) && (
                                    <div className="glass rounded-2xl p-4 mb-4 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                                        <p className="text-sm text-ink-muted"><span className="text-ink font-medium">{t('courses.missedAFew')}</span> {t('courses.retryTheQuestionsYouGot', { code: course.code })}</p>
                                        <PracticeMistakesButton courseId={courseId} size="sm" className="self-start sm:self-auto shrink-0"
                                                                onCreated={q => { setQuizzes(prev => [q, ...prev]); setActiveQuizId(q.id); }} />
                                    </div>
                                )}
                                <div className="grid grid-cols-1 md:grid-cols-2 gap-4 stagger">
                                    {quizzes.map((q, i) => <QuizCard key={q.id} q={q} index={i} onStart={x => setActiveQuizId(x.id)} onRemove={removeQuiz} onShare={setSharing} />)}
                                </div>
                            </>
                        ))}
                        {tab === 'tutor' && <CourseTutor courseId={courseId} courseCode={course.code} fillClassName="h-[70vh] min-h-[420px]" />}
                    </div>
                </div>
                {isWide && <CourseTutor courseId={courseId} courseCode={course.code} className="sticky top-24" fillClassName="h-[calc(100vh-8rem)] min-h-[480px]" />}
            </div>

            {modal === 'upload' && <DocumentUploadModal courses={[course]} onClose={() => setModal(null)} onUploaded={handleAdded} />}
            {modal === 'clip' && <ClipUrlModal courses={[course]} onClose={() => setModal(null)} onUploaded={handleAdded} />}
            {modal === 'youtube' && <YouTubeClipModal courses={[course]} onClose={() => setModal(null)} onUploaded={handleAdded} />}
            {sharing && <ShareModal kind="quiz" id={sharing.id} title={sharing.title} onClose={() => setSharing(null)} />}
            {editOpen && <CourseCreateModal course={course} onClose={() => setEditOpen(false)}
                                            onSaved={saved => setCourse(c => ({ ...c, ...saved }))}
                                            onDeleted={() => { window.location.hash = '#/courses'; }} />}
            {classOpen && <ClassShareModal course={course} onClose={() => setClassOpen(false)} onChange={patch => setCourse(c => ({ ...c, ...patch }))} />}
        </div>
    );
}

export function CoursesPage() {
    const [courses, setCourses] = useState([]);
    const [loading, setLoading] = useState(true);
    // #/courses?new=1 (the dashboard's "New course" / "Add a course") opens the new-course dialog.
    const [showCreate, setShowCreate] = useState(() => /[?&]new=1\b/.test(window.location.hash));
    const [showJoin, setShowJoin] = useState(false);

    useEffect(() => {
        if (/[?&]new=1\b/.test(window.location.hash)) window.history.replaceState(null, '', '#/courses');
    }, []);
    useEffect(() => {
        let alive = true;
        getAll('/courses/').then(d => { if (alive) { setCourses(d); setLoading(false); } }).catch(() => { if (alive) setLoading(false); });
        return () => { alive = false; };
    }, []);

    if (loading) return <LoadingSkeleton />;
    return (
        <div className="space-y-6">
            <header className="flex flex-col md:flex-row md:items-end justify-between gap-4">
                <div>
                    <p className={EYEBROW}>{t('common.courses')}</p>
                    <h1 className={H1}>{t('courses.yourCourses')}</h1>
                    <p className="text-ink-muted mt-2">{t('courses.countCourses', { count: courses.length })}</p>
                </div>
                <div className="flex flex-wrap gap-2">
                    <button onClick={() => setShowJoin(true)} className={btn('ghost')} data-testid="join-class"><i className="bi bi-people" aria-hidden="true" />{t('classes.joinButton')}</button>
                    <button onClick={() => setShowCreate(true)} className={btn('primary')}><i className="bi bi-plus-lg" />{t('common.newCourse')}</button>
                </div>
            </header>
            {courses.length === 0 ? (
                <EmptyState icon="bi-journal-bookmark" title={t('common.noCoursesYet')} desc={t('courses.createYourFirstCourseThen')}
                            action={<><button onClick={() => setShowCreate(true)} className={btn('primary')}><i className="bi bi-plus-lg" />{t('common.createACourse')}</button>
                                    <button onClick={() => setShowJoin(true)} className={btn('ghost')}><i className="bi bi-people" aria-hidden="true" />{t('classes.joinButton')}</button></>} />
            ) : (
                <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4 stagger">
                    {courses.map((c, i) => <CourseCard key={c.id} c={c} index={i} />)}
                </div>
            )}
            {showCreate && <CourseCreateModal onClose={() => setShowCreate(false)} onCreated={c => setCourses(prev => [c, ...prev])} />}
            {showJoin && <JoinClassModal onClose={() => setShowJoin(false)} onJoined={c => { setShowJoin(false); window.location.hash = `#/courses/${c.id}`; }} />}
        </div>
    );
}
