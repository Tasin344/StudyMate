// Fresh quizzes: new questions every time with one tap, and the size/difficulty picker.
// The server writes them from the parts of the material the student was quizzed on least and
// never repeats an earlier question (apps/ai_engine/quiz_freshness.py).
import React, { useEffect, useRef, useState } from 'react';
import { LABEL, PANEL, PanelHeader, btn, ui } from '../components/ui';
import { API } from '../lib/api';
import { fmtNum, t, tEnum } from '../lib/i18n';

export const QUIZ_COUNTS = [5, 10, 15, 20];
export const QUIZ_DIFFICULTIES = ['easy', 'medium', 'hard'];
const KEY = 'sm_quiz_settings';
const DEFAULTS = { count: 5, difficulty: 'medium' };

const clampCount = (n) => Math.max(1, Math.min(30, Number(n) || DEFAULTS.count));

/** The size and difficulty this student last picked for a course (kept on this device). */
export function savedQuizSettings(courseId) {
    try {
        const all = JSON.parse(localStorage.getItem(KEY) || '{}');
        const saved = (all && all[courseId]) || {};
        return {
            count: QUIZ_COUNTS.includes(saved.count) ? saved.count : DEFAULTS.count,
            difficulty: QUIZ_DIFFICULTIES.includes(saved.difficulty) ? saved.difficulty : DEFAULTS.difficulty,
        };
    } catch { return { ...DEFAULTS }; }
}

export function saveQuizSettings(courseId, settings) {
    try {
        const all = JSON.parse(localStorage.getItem(KEY) || '{}') || {};
        all[courseId] = { count: settings.count, difficulty: settings.difficulty };
        localStorage.setItem(KEY, JSON.stringify(all));
    } catch { /* private mode: the picker still works for this visit */ }
}

/** How ``quiz`` was made (older quizzes: its size and difficulty), to make another one like it. */
export function settingsOf(quiz) {
    const s = (quiz && quiz.generation_settings) || {};
    const size = quiz ? (quiz.question_count || (quiz.questions || []).length) : 0;
    return {
        kind: s.kind === 'weak_topics' ? 'weak_topics' : 'generated',
        count: clampCount(s.count || size || DEFAULTS.count),
        difficulty: QUIZ_DIFFICULTIES.includes(s.difficulty || (quiz && quiz.difficulty)) ? (s.difficulty || quiz.difficulty) : DEFAULTS.difficulty,
        document_ids: Array.isArray(s.document_ids) ? s.document_ids : [],
        topic_hint: s.topic_hint || '',
    };
}

/** Ask the server for a fresh quiz with these settings; says so when fewer new questions were left. */
export async function makeFreshQuiz(courseId, settings) {
    const s = { ...DEFAULTS, kind: 'generated', ...settings };
    const quiz = s.kind === 'weak_topics'
        ? await API.post('/quizzes/practice-weak-topics/', { course: courseId, count: Math.min(20, clampCount(s.count)) })
        : await API.post('/generate/quiz/', {
            course: courseId, count: clampCount(s.count), difficulty: s.difficulty,
            ...(s.document_ids && s.document_ids.length ? { document_ids: s.document_ids } : {}),
            ...(s.topic_hint ? { topic_hint: s.topic_hint } : {}),
        });
    if (!quiz) return null;
    const f = quiz.freshness;
    if (f && f.created < f.requested) ui.toast(t('freshQuiz.fewerLeft', { count: f.created, requested: f.requested }), 'info');
    return quiz;
}

/** The message for a failed request (the "nothing new left" answer in the student's language). */
export function freshQuizError(e) {
    if (e && e.code === 'no_new_questions') return t('freshQuiz.noNewQuestions');
    return (e && e.message) || t('freshQuiz.failed');
}

/**
 * "New questions": another quiz like ``quiz`` (or with ``settings``) in its course.
 * ``onCreated(quiz)`` opens it; ``onBusyChange`` lets a parent show the writing state.
 */
export function NewQuestionsButton({ quiz, courseId, settings, onCreated, onBusyChange, size = 'md', kind = 'ai',
                                     className = '', label, ariaLabel, testId = 'new-questions' }) {
    const [busy, setBusy] = useState(false);
    const mounted = useRef(true);
    useEffect(() => { mounted.current = true; return () => { mounted.current = false; }; }, []);
    const run = async () => {
        if (busy) return;
        setBusy(true); if (onBusyChange) onBusyChange(true);
        try {
            const made = await makeFreshQuiz(courseId || (quiz && quiz.course), settings || settingsOf(quiz));
            if (!made) return;
            if (mounted.current) onCreated(made);
            else ui.toast(t('courses.titleIsReady', { title: made.title || t('courses.newQuiz') }), 'success');
        } catch (e) {
            ui.toast(freshQuizError(e), e && e.code === 'no_new_questions' ? 'info' : 'error');
        } finally {
            if (mounted.current) { setBusy(false); if (onBusyChange) onBusyChange(false); }
        }
    };
    return (
        <button type="button" onClick={run} disabled={busy} aria-busy={busy || undefined}
                aria-label={busy ? undefined : ariaLabel} className={`${btn(kind, size)} ${className}`} data-testid={testId}>
            {busy ? <span className="spinner" aria-hidden="true" /> : <i className="bi bi-stars" aria-hidden="true" />}
            {busy ? t('freshQuiz.writing') : (label || t('freshQuiz.newQuestions'))}
        </button>
    );
}

function Choices({ label, options, value, onChange, disabled }) {
    return (
        <div role="group" aria-label={label} className="flex flex-wrap gap-1.5">
            {options.map(o => (
                <button key={o.id} type="button" onClick={() => onChange(o.id)} aria-pressed={value === o.id} disabled={disabled}
                        aria-label={o.aria} data-testid={o.testId}
                        className={`min-w-[2.75rem] px-3 py-1.5 rounded-full text-sm font-medium border transition disabled:opacity-50 ${value === o.id ? 'bg-violet/15 border-violet/40 text-violet' : 'bg-white/5 border-white/10 text-ink-muted hover:text-ink'}`}>
                    {o.label}
                </button>
            ))}
        </div>
    );
}

/** The course's quiz bar: how many questions, how hard, and one button for a fresh quiz. */
export function FreshQuizPanel({ courseId, onCreated, onSettings }) {
    const [s, setS] = useState(() => savedQuizSettings(courseId));
    const [busy, setBusy] = useState(false);
    useEffect(() => { setS(savedQuizSettings(courseId)); }, [courseId]);
    const set = (patch) => {
        const next = { ...s, ...patch };
        setS(next);
        saveQuizSettings(courseId, next);
        if (onSettings) onSettings(next);
    };
    return (
        <section className={PANEL + ' mb-4'} aria-labelledby="fresh-quiz-h" data-testid="fresh-quiz">
            <PanelHeader id="fresh-quiz-h" icon="bi-stars" tone="text-violet" title={t('freshQuiz.title')} className="mb-1" />
            <p className="text-sm text-ink-muted mb-4">{t('freshQuiz.hint')}</p>
            <div className="flex flex-col md:flex-row md:items-end gap-4">
                <div className="min-w-0">
                    <p className={LABEL} aria-hidden="true">{t('freshQuiz.questions')}</p>
                    <Choices label={t('freshQuiz.questions')} value={s.count} onChange={count => set({ count })} disabled={busy}
                             options={QUIZ_COUNTS.map(n => ({ id: n, label: fmtNum(n), aria: t('freshQuiz.countOption', { count: n }), testId: `quiz-count-${n}` }))} />
                </div>
                <div className="min-w-0">
                    <p className={LABEL} aria-hidden="true">{t('freshQuiz.difficulty')}</p>
                    <Choices label={t('freshQuiz.difficulty')} value={s.difficulty} onChange={difficulty => set({ difficulty })} disabled={busy}
                             options={QUIZ_DIFFICULTIES.map(d => ({ id: d, label: tEnum('difficulty', d) }))} />
                </div>
                <NewQuestionsButton courseId={courseId} settings={{ ...s, kind: 'generated' }} onCreated={onCreated} onBusyChange={setBusy}
                                    label={t('freshQuiz.generate')} className="md:ml-auto w-full md:w-auto" testId="fresh-quiz-generate" />
            </div>
            <p className="text-xs text-ink-muted mt-3 min-h-[1rem]" aria-live="polite" data-testid="fresh-quiz-status">
                {busy ? t('freshQuiz.writingStatus', { count: s.count }) : ''}
            </p>
        </section>
    );
}
