// Learner-model pieces shown outside the map page: the root-cause card, the
// quiz results' live mini map and the dashboard's "Focus next" card.
import React, { useEffect, useMemo, useRef, useState } from 'react';
import { EYEBROW, ProgressRing, btn, reducedMotion } from '../components/ui';
import { API } from '../lib/api';
import { t } from '../lib/i18n';
import { BandBadge, ConceptGraph, bandOf, deltaText, pct, pctText } from './ConceptMap';
import { teachLink } from '../teachback/links';
import { PlainReviewCard, weakestFocus, weakestOf } from '../research/ArmSwitch';
import { useStudyArm } from '../research/arm';

export const mapLink = (courseId, conceptId) => `#/knowledge-map?course=${encodeURIComponent(courseId)}${conceptId ? `&concept=${conceptId}` : ''}`;
export const repairLink = (conceptId) => `#/repair/${conceptId}`;

export function RootCauseCard({ cause, courseId, headingId = 'root-cause-h', className = '' }) {
    // Classmate study: the control arm sees a plain weakest-topic suggestion instead.
    const arm = useStudyArm();
    if (!cause || arm === undefined) return null;
    if (arm === 'control') return <PlainReviewCard concept={weakestOf(cause)} courseId={courseId} headingId={headingId} className={className} />;
    const main = (cause.dependents || [])[0];
    const strong = (text) => <strong className="text-ink">{text}</strong>;
    const prerequisite = cause.kind === 'prerequisite' && main;
    const others = prerequisite ? cause.dependents.slice(1) : [];
    return (
        <section className={`glass rounded-3xl p-5 md:p-6 border border-violet/25 fade-in ${className}`} aria-labelledby={headingId}>
            <p className={EYEBROW}><i className="bi bi-diagram-3 mr-1.5" aria-hidden="true" />{t('learner.rootCause.eyebrow')}</p>
            <h2 id={headingId} className="font-display text-xl md:text-2xl font-semibold mt-1">
                {prerequisite ? t('learner.rootCause.fixFirst', { name: cause.name }) : t('learner.rootCause.practise', { name: cause.name })}
            </h2>
            <p className="text-ink-muted mt-2 leading-relaxed">
                {prerequisite
                    ? t('learner.rootCause.prerequisiteText', { count: main.missed || 1, concept: strong(main.name), prerequisite: strong(cause.name), mastery: pct(cause.mastery) })
                    : t('learner.rootCause.selfText', { count: cause.missed || 1, concept: strong(cause.name), mastery: pct(cause.mastery) })}
            </p>
            {others.length > 0 && (
                <p className="text-sm text-ink-muted mt-2">{t('learner.rootCause.alsoNeededBy', { names: others.map(d => d.name).join(', ') })}</p>
            )}
            {!cause.evidence && <p className="text-xs text-ink-muted mt-2"><i className="bi bi-info-circle mr-1" aria-hidden="true" />{t('learner.rootCause.inferredNote')}</p>}
            <div className="flex flex-wrap gap-3 mt-4">
                <a href={repairLink(cause.id)} className={btn('primary')}><i className="bi bi-tools" aria-hidden="true" />{t('learner.rootCause.startRepair')}</a>
                <a href={teachLink(cause.id)} className={btn('ghost')} title={t('teachback.explainItBackHint')}><i className="bi bi-chat-square-quote" aria-hidden="true" />{t('teachback.explainItBack')}</a>
                {courseId && <a href={mapLink(courseId, cause.id)} className={btn('ghost')}><i className="bi bi-diagram-3" aria-hidden="true" />{t('learner.rootCause.seeOnMap')}</a>}
            </div>
        </section>
    );
}

/** After a quiz: a mini map animating every concept from its old to its new mastery, then the root cause. */
export function QuizInsight({ result, courseId }) {
    const updates = useMemo(() => (result && result.mastery_updates) || [], [result]);
    const cause = result && result.root_cause;
    const [graph, setGraph] = useState(null);
    const [values, setValues] = useState(() => Object.fromEntries(updates.map(u => [u.concept, u.before])));
    const [pulse, setPulse] = useState({});
    const [done, setDone] = useState(false);
    const timers = useRef([]);

    useEffect(() => {
        if (!courseId || !updates.length) return undefined;
        let alive = true;
        API.get(`/learner/map/?course=${encodeURIComponent(courseId)}`).then(d => { if (alive) setGraph(d); }).catch(() => {});
        return () => { alive = false; };
    }, [courseId, updates]);

    useEffect(() => {
        if (!updates.length) return undefined;
        const finish = () => { setValues(Object.fromEntries(updates.map(u => [u.concept, u.after]))); setDone(true); };
        if (reducedMotion()) { finish(); return undefined; }
        updates.forEach((u, i) => {
            timers.current.push(setTimeout(() => {
                setValues(v => ({ ...v, [u.concept]: u.after }));
                setPulse(p => ({ ...p, [u.concept]: (p[u.concept] || 0) + 1 }));
                if (i === updates.length - 1) setDone(true);
            }, 600 + i * 450));
        });
        const ids = timers.current;
        return () => { ids.forEach(clearTimeout); timers.current = []; };
    }, [updates]);

    if (!updates.length && !cause) return null;

    let nodes = [], edges = [];
    if (graph) {
        const wanted = new Set(updates.map(u => u.concept));
        if (cause) { wanted.add(cause.id); (cause.dependents || []).forEach(d => wanted.add(d.id)); }
        nodes = graph.nodes.filter(n => wanted.has(n.id));
        edges = graph.edges.filter(e => wanted.has(e.source) && wanted.has(e.target));
    }
    const changed = updates.filter(u => Math.abs(u.after - u.before) >= 0.005);
    return (
        <div className="space-y-4">
            {updates.length > 0 && (
                <section className="glass rounded-3xl p-5 md:p-6" aria-labelledby="mastery-h">
                    <div className="flex flex-wrap items-baseline justify-between gap-2">
                        <h3 id="mastery-h" className="font-display text-xl font-semibold">{t('learner.quiz.title')}</h3>
                        {courseId && <a href={mapLink(courseId)} className="text-sm text-ink-muted hover:text-accent">{t('learner.quiz.openMap')} <i className="bi bi-arrow-right" aria-hidden="true" /></a>}
                    </div>
                    <p className="text-sm text-ink-muted mt-1">{t('learner.quiz.subtitle')}</p>
                    {nodes.length > 0 && (
                        <ConceptGraph nodes={nodes} edges={edges} values={values} pulse={pulse} compact
                                      label={t('learner.quiz.mapLabel')} className="h-56 md:h-64 mt-3" />
                    )}
                    <ul className="mt-3 divide-y divide-white/5">
                        {updates.filter(u => !u.inferred || pct(u.after) !== pct(u.before)).map(u => {
                            const shown = values[u.concept] != null ? values[u.concept] : u.before;
                            const delta = pct(u.after) - pct(u.before);
                            // A first answer: "before" is only the model's prior, never a score to compare with.
                            const fresh = !!u.untested_before;
                            return (
                                <li key={u.concept} className="flex items-center gap-3 py-2 text-sm">
                                    <span className="flex-1 min-w-0 truncate">{u.name}{u.inferred && <span className="text-xs text-ink-muted ml-2">{t('learner.quiz.inferred')}</span>}</span>
                                    <BandBadge band={bandOf(shown)} />
                                    <span className="font-mono text-xs w-28 text-right">{fresh ? t('learner.quiz.untested') : pctText(u.before)} → {pctText(shown)}</span>
                                    {fresh ? (
                                        <span className="font-mono text-xs w-12 text-right text-violet">{t('learner.quiz.newTag')}</span>
                                    ) : (
                                        <span className={`font-mono text-xs w-12 text-right ${delta > 0 ? 'text-emerald' : delta < 0 ? 'text-rose' : 'text-ink-muted'}`}>
                                            {deltaText(delta)}
                                        </span>
                                    )}
                                </li>
                            );
                        })}
                    </ul>
                    <p className="sr-only" aria-live="polite">{done ? t('learner.quiz.announce', { count: changed.length }) : ''}</p>
                </section>
            )}
            {cause && <RootCauseCard cause={cause} courseId={courseId} headingId="quiz-root-cause-h" />}
        </div>
    );
}

const REASON_KEY = {
    root_cause: 'learner.focus.reasonRootCause',
    unlocks: 'learner.focus.reasonUnlocks',
    practice: 'learner.focus.reasonPractice',
    due_cards: 'learner.focus.reasonDueCards',
    start: 'learner.focus.reasonStart',
};

/** Dashboard: the concept to study next (across courses). Renders nothing until there is a concept map. */
export function FocusCard() {
    const [items, setItems] = useState(null);
    const arm = useStudyArm();
    useEffect(() => {
        let alive = true;
        API.get('/learner/focus/').then(d => { if (alive) setItems((d && d.results) || []); }).catch(() => { if (alive) setItems([]); });
        return () => { alive = false; };
    }, []);
    if (!items || !items.length || arm === undefined) return null;
    const top = items[0];
    if (arm === 'control') return <PlainReviewCard concept={weakestFocus(top)} courseId={top.course.id} courseCode={top.course.code} headingId="focus-h" />;
    const step = top.next_step;
    const cause = top.root_cause;
    const dependent = cause && cause.dependents && cause.dependents[0];
    const reason = t(REASON_KEY[step.reason] || REASON_KEY.practice, {
        concept: dependent ? dependent.name : '', count: step.reason === 'due_cards' ? step.due_cards : step.dependents, mastery: pct(step.mastery),
    });
    // No answers about it yet: a neutral "?" ring, never the prior's percentage.
    const untested = step.band === 'unknown';
    return (
        <section className="glass rounded-3xl p-5 md:p-6 border border-violet/20 fade-in" aria-labelledby="focus-h">
            <div className="flex items-start gap-5">
                <ProgressRing value={untested ? 0 : pct(step.mastery)} size={72} stroke={7} tone={untested ? 'transparent' : step.mastery >= 0.7 ? 'emerald' : step.mastery >= 0.4 ? 'accent' : 'rose'}
                              label={untested ? t('learner.focus.ringUntested', { name: step.name }) : t('learner.focus.ringLabel', { name: step.name, mastery: pct(step.mastery) })}>
                    {untested
                        ? <span className="font-display text-xl font-semibold text-ink-muted" aria-hidden="true">?</span>
                        : <span className="font-display text-lg font-semibold">{pctText(step.mastery)}</span>}
                </ProgressRing>
                <div className="min-w-0 flex-1">
                    <p className={EYEBROW}>{t('learner.focus.eyebrow')} · <span className="font-mono">{top.course.code}</span></p>
                    <h2 id="focus-h" className="font-display text-xl md:text-2xl font-semibold mt-0.5">{step.name}</h2>
                    <p className="text-sm text-ink-muted mt-1">{reason}</p>
                    <div className="flex flex-wrap gap-2 mt-4">
                        <a href={repairLink(step.id)} className={btn('primary', 'sm')}><i className="bi bi-tools" aria-hidden="true" />{t('learner.rootCause.startRepair')}</a>
                        <a href={teachLink(step.id)} className={btn('ghost', 'sm')} title={t('teachback.explainItBackHint')}><i className="bi bi-chat-square-quote" aria-hidden="true" />{t('teachback.explainItBack')}</a>
                        <a href={mapLink(top.course.id, step.id)} className={btn('ghost', 'sm')}><i className="bi bi-diagram-3" aria-hidden="true" />{t('learner.focus.openMap')}</a>
                    </div>
                </div>
            </div>
        </section>
    );
}
