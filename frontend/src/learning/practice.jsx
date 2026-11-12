// "Practice my mistakes": a new quiz from the questions the student recently got wrong.
import React, { useState } from 'react';
import { btn, ui } from '../components/ui';
import { API } from '../lib/api';
import { t } from '../lib/i18n';

export function PracticeMistakesButton({ courseId, onCreated, size = 'md', kind = 'ghost', className = '' }) {
    const [busy, setBusy] = useState(false);
    const run = async () => {
        setBusy(true);
        try {
            const quiz = await API.post('/quizzes/practice-mistakes/', courseId ? { course: courseId } : {});
            if (!quiz) return;
            const n = (quiz.questions || []).length;
            ui.toast((quiz.course_code ? t('practice.readyIn', { count: n, course: quiz.course_code }) : t('practice.ready', { count: n })), 'success');
            onCreated(quiz);
        } catch (e) {
            // "Nothing to practise yet" is an expected answer, not a failure.
            ui.toast(e.message, /mistakes to practi/i.test(e.message) ? 'info' : 'error');
        } finally { setBusy(false); }
    };
    return (
        <button type="button" onClick={run} disabled={busy} className={`${btn(kind, size)} ${className}`}>
            {busy ? <span className="spinner" aria-hidden="true" /> : <i className="bi bi-bullseye" aria-hidden="true" />}{t('practice.practiceMyMistakes')}
        </button>
    );
}
