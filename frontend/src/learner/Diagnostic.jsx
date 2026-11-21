// The starting check of a new course (apps/learner/diagnostic.py): on the first
// day a course has topics but no answers, so the concept map, the forecast's
// marks at risk and the watch plan start empty. One question per main topic
// gives them a starting point. Shown on the course page until it is taken.
import React, { useCallback, useEffect, useState } from 'react';
import { btn, ui } from '../components/ui';
import { API } from '../lib/api';
import { fmtNum, t } from '../lib/i18n';

const hidden = (courseId) => { try { return localStorage.getItem(`sm_check_hidden_${courseId}`) === '1'; } catch { return false; } };
const hide = (courseId) => { try { localStorage.setItem(`sm_check_hidden_${courseId}`, '1'); } catch { /* private mode */ } };

/**
 * ``onOpen(quizId)`` opens the quiz on the page; ``refreshKey`` changes when the
 * student comes back from a quiz, so the card can show the result.
 */
export function DiagnosticCard({ courseId, onOpen, refreshKey }) {
    const [state, setState] = useState(null);
    const [busy, setBusy] = useState(false);
    const [dismissed, setDismissed] = useState(() => hidden(courseId));

    const load = useCallback(() => {
        API.get(`/learner/diagnostic/?course=${encodeURIComponent(courseId)}`).then(setState).catch(() => setState(null));
    }, [courseId]);
    useEffect(() => { load(); }, [load, refreshKey]);

    if (!state || dismissed || !['ready', 'started', 'done'].includes(state.state)) return null;

    const start = async () => {
        setBusy(true);
        try {
            const res = await API.post('/learner/diagnostic/', { course: courseId });
            onOpen(res.quiz.id);
        } catch (e) { ui.toast(e.message || t('diagnostic.failed'), 'error'); }
        finally { setBusy(false); }
    };
    const close = () => { hide(courseId); setDismissed(true); };

    if (state.state === 'done') {
        return (
            <section className="glass rounded-3xl p-5 flex flex-col sm:flex-row sm:items-center gap-4 fade-in" aria-labelledby="check-h" data-testid="diagnostic-card">
                <span className="w-11 h-11 shrink-0 rounded-2xl bg-emerald/15 text-emerald flex items-center justify-center" aria-hidden="true"><i className="bi bi-check2-circle text-xl" /></span>
                <div className="flex-1 min-w-0">
                    <h2 id="check-h" className="font-display text-lg font-semibold">{t('diagnostic.doneTitle')}</h2>
                    <p className="text-sm text-ink-muted mt-0.5">{t('diagnostic.doneText')}</p>
                </div>
                <div className="flex flex-wrap gap-2 shrink-0">
                    <a href={`#/knowledge-map?course=${courseId}`} className={btn('primary', 'sm')}><i className="bi bi-diagram-3" aria-hidden="true" />{t('diagnostic.openMap')}</a>
                    <a href={`#/watch/${courseId}`} className={btn('ghost', 'sm')}><i className="bi bi-play-btn" aria-hidden="true" />{t('watch.open')}</a>
                    <button type="button" onClick={close} className={btn('subtle', 'sm')}>{t('diagnostic.hide')}</button>
                </div>
            </section>
        );
    }
    const started = state.state === 'started';
    return (
        <section className="glass rounded-3xl p-5 md:p-6 relative overflow-hidden fade-in" aria-labelledby="check-h" data-testid="diagnostic-card">
            <div className="absolute -top-20 -right-16 w-56 h-56 rounded-full bg-violet/15 blur-3xl pointer-events-none" aria-hidden="true" />
            <div className="relative flex flex-col md:flex-row md:items-center gap-4">
                <span className="w-12 h-12 shrink-0 rounded-2xl bg-violet/15 text-violet flex items-center justify-center" aria-hidden="true"><i className="bi bi-speedometer2 text-xl" /></span>
                <div className="flex-1 min-w-0">
                    <p className="text-xs font-mono uppercase tracking-widest text-violet mb-1">{t('diagnostic.eyebrow')}</p>
                    <h2 id="check-h" className="font-display text-xl font-semibold">{started ? t('diagnostic.continueTitle') : t('diagnostic.title', { minutes: fmtNum(state.minutes) })}</h2>
                    <p className="text-sm text-ink-muted mt-1 max-w-2xl">{t('diagnostic.text', { count: state.questions })}</p>
                </div>
                <div className="flex flex-wrap gap-2 shrink-0">
                    <button type="button" onClick={started ? () => onOpen(state.quiz) : start} disabled={busy} className={btn('ai')} data-testid="diagnostic-start">
                        {busy ? <><span className="spinner" aria-hidden="true" />{t('diagnostic.preparing')}</> : <><i className="bi bi-play-fill" aria-hidden="true" />{started ? t('diagnostic.continue') : t('diagnostic.start')}</>}
                    </button>
                    {!started && <button type="button" onClick={close} className={btn('subtle')}>{t('diagnostic.notNow')}</button>}
                </div>
            </div>
        </section>
    );
}
