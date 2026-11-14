// #/teach/<concept>: teach-back mode. The student explains a concept from memory (typed or
// spoken, English or Bangla); StudyMate marks every sentence against their own material
// (correct / partly / wrong / not in the material, linked to the page), lists the key points
// they missed, scores the explanation and shows the concept's mastery change.
import React, { useEffect, useRef, useState } from 'react';
import { EYEBROW, EmptyState, FIELD, H1, LABEL, LoadingSkeleton, ProgressRing, btn, fmtDate, ui } from '../components/ui';
import { API } from '../lib/api';
import { fmtNum, t } from '../lib/i18n';
import { VoiceInput } from '../bilingual/VoiceInput';
import { evidenceHref } from '../tutor/evidence';
import { shortModel } from '../tutor/Verification';
import { BandBadge, bandOf, deltaText, pct, pctText } from '../learner/ConceptMap';
import { mapLink } from '../learner/insight';
import '../tutor/verify.css';
import './teachback.css';

// Mirrors the server's limits (TEACHBACK_MIN_WORDS / _MIN_SENTENCES / _MAX_CHARS).
const MIN_WORDS = 15;
const MIN_SENTENCES = 2;
const MAX_CHARS = 4000;

export const countWords = (text) => (String(text || '').trim() ? String(text).trim().split(/\s+/).length : 0);
export const countSentences = (text) => String(text || '').split(/[.!?।]+(?=\s|$)|\n+/)
    .filter(part => part.trim().split(/\s+/).filter(Boolean).length >= 3).length;

const VERDICT = {
    correct: { cls: 'sc-supported', icon: 'bi-check-circle-fill' },
    partial: { cls: 'sc-partial', icon: 'bi-circle-half' },
    wrong: { cls: 'sc-flagged', icon: 'bi-x-octagon-fill' },
    not_in_material: { cls: 'tb-absent', icon: 'bi-question-circle-fill' },
    unknown: { cls: 'tb-unknown', icon: 'bi-translate' },
    unchecked: { cls: 'tb-unknown', icon: 'bi-dash-circle' },
};
const REASONS = new Set(['covered', 'partly_covered', 'number_mismatch', 'negation_mismatch', 'opposite_term',
    'swapped_term', 'not_found', 'no_material', 'cross_language', 'not_checked']);

const kindOf = (row) => row.label || (row.reason_code === 'cross_language' ? 'unknown' : 'unchecked');
const verdictLabel = (kind) => t('teachback.verdict.' + kind);

function reasonText(row) {
    if (row.reason) return row.reason;
    const params = row.reason_params || {};
    if (row.reason_code === 'number_mismatch' && params.said) return t('teachback.reason.ordinal', params);
    return REASONS.has(row.reason_code) ? t('teachback.reason.' + row.reason_code, params) : '';
}

function scoreTone(score) {
    if (score == null) return 'violet';
    if (score >= 80) return 'emerald';
    if (score >= 50) return 'accent';
    return 'rose';
}

function SentenceRow({ row }) {
    if (!row.checkable) {
        return <li className="px-3 py-2 text-sm text-ink-muted break-words">{row.text}</li>;
    }
    const kind = kindOf(row);
    const verdict = VERDICT[kind];
    const evidence = row.evidence;
    const href = evidenceHref(evidence);
    const reason = reasonText(row);
    const source = evidence && evidence.document_id ? t('teachback.evidenceOn', { title: evidence.document_title, page: evidence.page_number }) : '';
    const body = (
        <>
            <span className={'sc-chip ' + verdict.cls}><i className={'bi ' + verdict.icon} aria-hidden="true" />{verdictLabel(kind)}</span>
            <span className="min-w-0 grow basis-[14rem]">
                <span className="block text-ink text-sm leading-snug break-words">{row.text}</span>
                {(reason || source) && (
                    <span className="block text-xs text-ink-muted mt-1 break-words">
                        {[reason, source].filter(Boolean).join(' · ')}
                        {href && <i className="bi bi-box-arrow-up-right ml-1.5" aria-hidden="true" />}
                    </span>
                )}
            </span>
        </>
    );
    const rowClass = `tb-row tb-row-${kind} flex flex-wrap items-start gap-x-3 gap-y-1 rounded-r-xl px-3 py-2`;
    return (
        <li data-verdict={kind}>
            {href ? (
                <a href={href} className={rowClass + ' hover:bg-white/5 focus-visible:bg-white/5 transition'}
                   title={t('teachback.openEvidence', { verdict: verdictLabel(kind), sentence: row.text, title: evidence.document_title, page: evidence.page_number })}>
                    {body}
                </a>
            ) : <div className={rowClass}>{body}</div>}
        </li>
    );
}

function PointRow({ point, missed }) {
    const href = evidenceHref(point.evidence);
    const evidence = point.evidence || {};
    return (
        <li className="flex items-start gap-3 py-2.5">
            <i className={`bi ${missed ? 'bi-exclamation-diamond text-accent' : point.covered ? 'bi-check2-circle text-emerald' : 'bi-dot text-ink-muted'} mt-0.5`} aria-hidden="true" />
            <div className="min-w-0">
                <p className="text-sm leading-relaxed break-words">{point.text}</p>
                {href && (
                    <a href={href} className="text-xs text-ink-muted hover:text-accent underline decoration-dotted underline-offset-2 inline-flex items-center gap-1 mt-0.5">
                        <i className="bi bi-file-earmark-text" aria-hidden="true" />{t('teachback.pointSource', { title: evidence.document_title, page: evidence.page_number })}
                    </a>
                )}
            </div>
        </li>
    );
}

function MasteryChange({ mastery, scored }) {
    const before = mastery && mastery.before;
    const after = mastery && mastery.after;
    if (before == null || after == null) return null;
    if (!scored) return <p className="text-sm text-ink-muted mt-2">{t('teachback.masteryUnchanged')}</p>;
    const delta = pct(after) - pct(before);
    return (
        <p className="text-sm mt-2 flex flex-wrap items-center gap-2" data-testid="teachback-mastery">
            <span className="sr-only">{t('teachback.masteryAria', { before: pctText(before), after: pctText(after) })}</span>
            <span className="text-ink-muted" aria-hidden="true">{t('teachback.mastery')}</span>
            <span className="font-mono" aria-hidden="true">{pctText(before)} → {pctText(after)}</span>
            <span aria-hidden="true" className={`font-mono text-xs ${delta > 0 ? 'text-emerald' : delta < 0 ? 'text-rose' : 'text-ink-muted'}`}>{deltaText(delta)}</span>
            <BandBadge band={bandOf(after)} />
        </p>
    );
}

function Result({ attempt, concept, onRetry, headingRef }) {
    const counts = { correct: 0, partial: 0, wrong: 0, not_in_material: 0 };
    attempt.verdicts.forEach(row => { if (row.label in counts) counts[row.label] += 1; });
    const points = attempt.key_points || [];
    const known = points.filter(p => p.covered != null);
    const covered = points.filter(p => p.covered === true);
    const missed = attempt.missed || [];
    const scored = attempt.score != null;
    return (
        <section className="space-y-4" aria-labelledby="tb-result-h" data-testid="teachback-result">
            <div className="glass rounded-3xl p-5 md:p-6 flex flex-wrap items-center gap-5 fade-in">
                <ProgressRing value={scored ? attempt.score : 0} size={96} stroke={8} tone={scoreTone(attempt.score)}
                              label={scored ? t('teachback.scoreAria', { score: attempt.score }) : t('teachback.noScoreAria')}>
                    <span className="font-display text-2xl font-semibold">{scored ? fmtNum(attempt.score) : '–'}</span>
                </ProgressRing>
                <div className="min-w-0 flex-1 basis-[16rem]">
                    <h2 id="tb-result-h" ref={headingRef} tabIndex={-1} className="tb-focus-target font-display text-2xl font-semibold">
                        {scored ? t('teachback.score') : t('teachback.noScore')}
                    </h2>
                    <p className="text-sm text-ink-muted mt-1" data-testid="teachback-breakdown">
                        {t('teachback.breakdown', { correct: counts.correct, partial: counts.partial, wrong: counts.wrong, absent: counts.not_in_material })}
                    </p>
                    <p className="text-sm text-ink-muted">
                        {known.length ? t('teachback.coverage', { covered: covered.length, total: known.length }) : t('teachback.coverageUnknown')}
                    </p>
                    <MasteryChange mastery={attempt.mastery} scored={scored} />
                </div>
            </div>

            {attempt.comment && (
                <div className="glass rounded-3xl p-5 border border-violet/25">
                    <h3 className="text-sm font-semibold text-violet flex items-center gap-2"><i className="bi bi-chat-quote" aria-hidden="true" />{t('teachback.tutorComment')}</h3>
                    <p className="mt-2 leading-relaxed" data-testid="teachback-comment">{attempt.comment}</p>
                    <p className="mt-2 text-xs text-ink-muted">
                        {attempt.judge === 'lexical' ? t('teachback.checkedOffline') : t('teachback.checkedBy', { model: shortModel(attempt.model) })}
                    </p>
                </div>
            )}

            <div className="glass rounded-3xl p-5">
                <h3 className="font-display text-lg font-semibold">{t('teachback.yourSentences')}</h3>
                <ol className="mt-3 space-y-1.5 -mx-1" aria-label={t('teachback.yourSentences')} data-testid="teachback-sentences">
                    {attempt.verdicts.map(row => <SentenceRow key={row.i} row={row} />)}
                </ol>
            </div>

            <div className="glass rounded-3xl p-5" data-testid="teachback-missed">
                {known.length ? (
                    <>
                        <h3 className="font-display text-lg font-semibold">{t('teachback.missedTitle')}</h3>
                        {missed.length
                            ? <ul className="mt-2 divide-y divide-white/5">{missed.map(p => <PointRow key={p.id} point={p} missed />)}</ul>
                            : <p className="mt-2 text-sm text-emerald"><i className="bi bi-check2-all mr-1.5" aria-hidden="true" />{t('teachback.missedNone')}</p>}
                        {covered.length > 0 && (
                            <details className="mt-3">
                                <summary className="text-sm text-ink-muted cursor-pointer hover:text-ink">{t('teachback.coveredTitle', { count: covered.length })}</summary>
                                <ul className="mt-1 divide-y divide-white/5">{covered.map(p => <PointRow key={p.id} point={p} />)}</ul>
                            </details>
                        )}
                    </>
                ) : (
                    <>
                        <h3 className="font-display text-lg font-semibold">{t('teachback.keyPointsTitle')}</h3>
                        <p className="text-xs text-ink-muted mt-1">{t('teachback.coverageUnknown')}</p>
                        <ul className="mt-2 divide-y divide-white/5">{points.map(p => <PointRow key={p.id} point={p} />)}</ul>
                    </>
                )}
            </div>

            <div className="glass rounded-3xl p-5">
                <h3 className="text-sm font-semibold flex items-center gap-2"><i className="bi bi-lightbulb text-accent" aria-hidden="true" />{t('teachback.definition')}</h3>
                <p className="mt-2 text-sm leading-relaxed">{concept.description || t('teachback.noDefinition')}</p>
            </div>

            <div className="flex flex-wrap gap-3">
                <button type="button" onClick={onRetry} className={btn('primary')}><i className="bi bi-arrow-repeat" aria-hidden="true" />{t('teachback.tryAgain')}</button>
                <a href={mapLink(concept.course.id, concept.id)} className={btn('ghost')}><i className="bi bi-diagram-3" aria-hidden="true" />{t('teachback.backToMap')}</a>
            </div>
        </section>
    );
}

function ScoreSpark({ attempts }) {
    const scores = attempts.filter(a => a.score != null).map(a => a.score).reverse();
    if (scores.length < 2) return null;
    const width = 240, height = 48;
    const step = width / (scores.length - 1);
    const xy = scores.map((s, i) => [i * step, height - 4 - (s / 100) * (height - 8)]);
    const line = xy.map(([x, y], i) => `${i ? 'L' : 'M'}${x.toFixed(1)},${y.toFixed(1)}`).join(' ');
    const last = xy[xy.length - 1];
    return (
        <svg viewBox={`0 0 ${width} ${height}`} className="w-full h-12 mt-3" role="img" data-testid="teachback-spark"
             aria-label={t('teachback.historyAria', { count: scores.length, from: scores[0], to: scores[scores.length - 1] })}>
            <path d={`${line} L${width},${height} L0,${height} z`} className="tb-spark-area" />
            <path d={line} className="tb-spark" />
            <circle cx={last[0]} cy={last[1]} r="3.5" className="tb-spark-dot" />
        </svg>
    );
}

function History({ attempts, activeId, onShow }) {
    return (
        <section className="glass rounded-3xl p-5 lg:sticky lg:top-24" aria-labelledby="tb-history-h" data-testid="teachback-history">
            <h2 id="tb-history-h" className="font-display text-lg font-semibold">{t('teachback.history')}</h2>
            {!attempts.length && <p className="text-sm text-ink-muted mt-2">{t('teachback.historyEmpty')}</p>}
            <ScoreSpark attempts={attempts} />
            {attempts.length > 0 && (
                <ol className="mt-3 divide-y divide-white/5">
                    {attempts.map(a => (
                        <li key={a.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 py-2 text-sm">
                            <span className="font-mono text-xs w-14 shrink-0">{a.score != null ? fmtNum(a.score) : '–'}</span>
                            <span className="text-ink-muted flex-1 min-w-0">
                                {fmtDate(a.created_at, { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' })}
                                {' · '}{a.input_mode === 'voice' ? t('teachback.spoken') : t('teachback.typed')}
                                {a.peeked && <>{' · '}{t('teachback.peekedBadge')}</>}
                            </span>
                            <button type="button" onClick={() => onShow(a)} aria-pressed={activeId === a.id}
                                    aria-label={t('teachback.viewAttemptAria', { date: fmtDate(a.created_at, { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' }) })}
                                    className={btn('subtle', 'sm')}>{t('teachback.viewAttempt')}</button>
                        </li>
                    ))}
                </ol>
            )}
        </section>
    );
}

export function TeachBackPage({ conceptId }) {
    const [concept, setConcept] = useState(null);
    const [error, setError] = useState('');
    const [attempts, setAttempts] = useState([]);
    const [text, setText] = useState('');
    const [mode, setMode] = useState('text');
    const [language, setLanguage] = useState('auto');
    const [peeked, setPeeked] = useState(false);
    const [showDefinition, setShowDefinition] = useState(false);
    const [busy, setBusy] = useState(false);
    const [tried, setTried] = useState(false);
    const [result, setResult] = useState(null);
    const resultHeading = useRef(null);
    const textArea = useRef(null);

    useEffect(() => {
        let alive = true;
        API.get(`/learner/concepts/${conceptId}/`)
            .then(d => { if (alive) setConcept(d); })
            .catch(e => { if (alive) setError(e.message || t('teachback.notFound')); });
        API.get(`/learner/teachback/?concept=${encodeURIComponent(conceptId)}`)
            .then(d => { if (alive) setAttempts((d && d.results) || []); })
            .catch(() => {});
        return () => { alive = false; };
    }, [conceptId]);

    useEffect(() => { if (result && resultHeading.current) resultHeading.current.focus(); }, [result]);

    const header = (title) => (
        <header>
            <p className={EYEBROW}><i className="bi bi-chat-square-quote mr-1.5" aria-hidden="true" />{t('teachback.eyebrow')}{concept ? <> · <span className="font-mono">{concept.course.code}</span></> : null}</p>
            <h1 className={H1}>{title}</h1>
            <p className="text-ink-muted mt-2">{t('teachback.subtitle')}</p>
        </header>
    );
    if (error) {
        return (
            <div className="space-y-6">
                {header(t('teachback.titleLoading'))}
                <EmptyState icon="bi-chat-square-quote" title={t('teachback.notFound')} desc={error}
                            action={<a href="#/knowledge-map" className={btn('primary')}>{t('teachback.backToMap')}</a>} />
            </div>
        );
    }
    if (!concept) return <div className="space-y-6">{header(t('teachback.titleLoading'))}<LoadingSkeleton /></div>;

    const words = countWords(text);
    const sentences = countSentences(text);
    const tooLong = text.length > MAX_CHARS;
    const valid = words >= MIN_WORDS && sentences >= MIN_SENTENCES && !tooLong;
    const hintId = 'tb-hint';

    const submit = async (event) => {
        event.preventDefault();
        setTried(true);
        if (!valid) { if (textArea.current) textArea.current.focus(); return; }
        setBusy(true);
        try {
            const attempt = await API.post('/learner/teachback/', { concept: Number(conceptId), text, language, input_mode: mode, peeked });
            if (!attempt) return;
            setResult(attempt);
            setAttempts(list => [attempt, ...list.filter(a => a.id !== attempt.id)]);
            if (attempt.mastery && attempt.mastery.after != null) setConcept(c => ({ ...c, mastery: attempt.mastery.after }));
        } catch (e) {
            ui.toast(e.message || t('teachback.couldNotCheck'), 'error');
        } finally {
            setBusy(false);
        }
    };
    const retry = () => {
        setResult(null);
        setTried(false);
        setShowDefinition(false);
        setTimeout(() => { if (textArea.current) textArea.current.focus(); }, 0);
    };
    const peek = () => {
        if (!showDefinition) setPeeked(true);
        setShowDefinition(v => !v);
    };

    return (
        <div className="space-y-6 page-enter">
            {header(t('teachback.title', { name: concept.name }))}
            <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_20rem] items-start">
                <div className="min-w-0">
                    {result ? (
                        <Result attempt={result} concept={concept} onRetry={retry} headingRef={resultHeading} />
                    ) : (
                        <form onSubmit={submit} className="glass rounded-3xl p-5 md:p-6 space-y-4" noValidate>
                            <div className="flex flex-wrap items-center justify-between gap-3">
                                <p className="text-sm text-ink-muted">{t('teachback.currentMastery', { value: pctText(concept.mastery) })}</p>
                                <button type="button" onClick={peek} aria-expanded={showDefinition} aria-controls="tb-definition"
                                        className={btn('ghost', 'sm')} data-testid="teachback-peek">
                                    <i className={'bi ' + (showDefinition ? 'bi-eye-slash' : 'bi-eye')} aria-hidden="true" />
                                    {showDefinition ? t('teachback.hideDefinition') : t('teachback.peek')}
                                </button>
                            </div>
                            <div id="tb-definition" hidden={!showDefinition} className="rounded-2xl bg-white/5 border border-white/10 p-4 text-sm leading-relaxed">
                                <p className="font-semibold text-xs text-ink-muted mb-1">{t('teachback.definition')}</p>
                                <p>{concept.description || t('teachback.noDefinition')}</p>
                                <p className="text-xs text-ink-muted mt-2"><i className="bi bi-info-circle mr-1" aria-hidden="true" />{t('teachback.peekNote')}</p>
                            </div>
                            <p className="text-sm text-ink-muted"><i className="bi bi-lightbulb text-accent mr-1.5" aria-hidden="true" />{t('teachback.tips')}</p>
                            <div>
                                <label htmlFor="tb-text" className={LABEL}>{t('teachback.yourExplanation')}</label>
                                <textarea id="tb-text" ref={textArea} value={text} rows={8} className={FIELD + ' resize-y min-h-[10rem]'}
                                          onChange={e => setText(e.target.value)} placeholder={t('teachback.placeholder', { name: concept.name })}
                                          aria-describedby={hintId} aria-invalid={tried && !valid ? 'true' : undefined} disabled={busy}
                                          data-testid="teachback-text" />
                                <div className="flex flex-wrap items-center gap-2 mt-2">
                                    <VoiceInput value={text} onChange={setText} language={language} variant="labelled" disabled={busy}
                                                onTranscript={() => { setMode('voice'); if (textArea.current) textArea.current.focus(); }} />
                                    <p id={hintId} className={`text-xs ${tried && !valid ? 'text-rose' : 'text-ink-muted'}`}>
                                        {tooLong ? t('teachback.tooLong', { count: MAX_CHARS })
                                            : `${t('teachback.words', { count: words })} · ${t('teachback.needMore', { words: MIN_WORDS, sentences: MIN_SENTENCES })}`}
                                    </p>
                                </div>
                            </div>
                            <div className="flex flex-wrap items-end gap-3">
                                <div className="min-w-[12rem]">
                                    <label htmlFor="tb-language" className={LABEL}>{t('teachback.language')}</label>
                                    <select id="tb-language" value={language} onChange={e => setLanguage(e.target.value)} className={FIELD} disabled={busy}>
                                        <option value="auto">{t('teachback.languageAuto')}</option>
                                        <option value="en">{t('teachback.languageEn')}</option>
                                        <option value="bn">{t('teachback.languageBn')}</option>
                                    </select>
                                </div>
                                <button type="submit" className={btn('ai', 'lg') + ' ml-auto'} disabled={busy} data-testid="teachback-submit">
                                    <i className="bi bi-patch-check" aria-hidden="true" />{t('teachback.check')}
                                </button>
                            </div>
                            {busy && (
                                <p className="text-sm text-violet flex items-center gap-2" role="status">
                                    <span className="w-4 h-4 rounded-full border-2 border-violet border-t-transparent animate-spin" aria-hidden="true" />{t('teachback.checking')}
                                </p>
                            )}
                        </form>
                    )}
                </div>
                <History attempts={attempts} activeId={result && result.id} onShow={(a) => { setResult(a); window.scrollTo({ top: 0, behavior: 'smooth' }); }} />
            </div>
        </div>
    );
}
