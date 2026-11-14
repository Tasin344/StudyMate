// The control arm's version of the root-cause and "Focus next" cards: a plain
// "review your weakest topic" suggestion - no root-cause explanation and no
// repair session (docs/research/protocol.md, "Arms").
import React from 'react';
import { EYEBROW, ProgressRing, btn } from '../components/ui';
import { t } from '../lib/i18n';
import { teachLink } from '../teachback/links';

const pct = (p) => Math.round((p || 0) * 100);
const mapLink = (courseId, conceptId) => `#/knowledge-map?course=${encodeURIComponent(courseId)}${conceptId ? `&concept=${conceptId}` : ''}`;

/** The concept the student actually got wrong (not the prerequisite the root-cause analysis inferred). */
export function weakestOf(cause) {
    if (!cause) return null;
    const missed = cause.kind === 'prerequisite' && cause.dependents && cause.dependents[0];
    return missed || cause;
}

/** The weakest topic of a "Focus next" item (GET /api/learner/focus/). */
export function weakestFocus(item) {
    return item.root_cause ? weakestOf(item.root_cause) : item.next_step;
}

export function PlainReviewCard({ concept, courseId, courseCode = '', headingId = 'plain-review-h', className = '' }) {
    if (!concept) return null;
    const mastery = pct(concept.mastery);
    return (
        <section className={`glass rounded-3xl p-5 md:p-6 border border-white/10 fade-in ${className}`} aria-labelledby={headingId}>
            <div className="flex items-start gap-5">
                <ProgressRing value={mastery} size={64} stroke={6} tone={mastery >= 70 ? 'emerald' : mastery >= 40 ? 'accent' : 'rose'}
                              label={t('research.plain.ringLabel', { name: concept.name, mastery })}>
                    <span className="font-display text-base font-semibold">{t('research.plain.percent', { value: mastery })}</span>
                </ProgressRing>
                <div className="min-w-0 flex-1">
                    <p className={EYEBROW}>{t('research.plain.eyebrow')}{courseCode ? <> · <span className="font-mono">{courseCode}</span></> : null}</p>
                    <h2 id={headingId} className="font-display text-xl md:text-2xl font-semibold mt-0.5">{t('research.plain.title', { name: concept.name })}</h2>
                    <p className="text-sm text-ink-muted mt-1">{t('research.plain.text')}</p>
                    <div className="flex flex-wrap gap-2 mt-4">
                        <a href="#/review" className={btn('primary', 'sm')}><i className="bi bi-layers" aria-hidden="true" />{t('research.plain.review')}</a>
                        <a href="#/quizzes" className={btn('ghost', 'sm')}><i className="bi bi-patch-question" aria-hidden="true" />{t('research.plain.quiz')}</a>
                        <a href={teachLink(concept.id)} className={btn('ghost', 'sm')} title={t('teachback.explainItBackHint')}><i className="bi bi-chat-square-quote" aria-hidden="true" />{t('teachback.explainItBack')}</a>
                        {courseId && <a href={mapLink(courseId, concept.id)} className={btn('ghost', 'sm')}><i className="bi bi-diagram-3" aria-hidden="true" />{t('learner.focus.openMap')}</a>}
                    </div>
                </div>
            </div>
        </section>
    );
}
