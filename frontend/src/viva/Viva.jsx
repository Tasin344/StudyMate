// #/viva: the viva (oral exam) simulator.
//   #/viva[?course=<id>&topic=<concept>]  set up a viva (course, topic or "examiner picks",
//                                         language, length) and see past vivas
//   #/viva/<session>                      the exam room; the scorecard once it is finished
// The examiner's questions are shown and, unless muted, spoken with speechSynthesis
// (apps/learner/viva.py does the planning, judging and the follow-up policy).
// "Voice conversation" (setup toggle, remembered; switchable in the room) makes it hands-free:
// the examiner speaks, the microphone opens, the answer is sent after a pause and the
// feedback + next question are spoken (VoiceConversation.jsx, state machine in voiceLoop.js).
import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { EYEBROW, EmptyState, FIELD, H1, LABEL, LoadingSkeleton, ProgressRing, btn, fmtDate, ui } from '../components/ui';
import { API, getAll } from '../lib/api';
import { fmtNum, getLanguage, t } from '../lib/i18n';
import { VoiceInput } from '../bilingual/VoiceInput';
import { evidenceHref } from '../tutor/evidence';
import { mapLink, repairLink } from '../learner/insight';
import { teachLink } from '../teachback/links';
import { vivaLink } from './links';
import { isMuted, setMuted, speak, speechSupported, stopSpeaking, voiceFor, voicesReady } from './speech';
import { Switch } from '../notifications/shared';
import { SpokenSummary, VoicePanel, useVoiceConversation } from './VoiceConversation';
import { conversationSupported, setVoicePreferred, voicePreferred } from './voiceEngine';
import { summaryLines } from './voiceLoop';
import '../tutor/verify.css';
import '../teachback/teachback.css';
import './viva.css';


const LENGTHS = [5, 6, 7, 8];
const MAX_CHARS = 3000;  // mirrors VIVA_MAX_ANSWER_CHARS
const RUBRIC = ['accuracy', 'completeness', 'terminology', 'clarity'];
const BAND = {
    strong: { cls: 'sc-supported', icon: 'bi-check-circle-fill' },
    partial: { cls: 'sc-partial', icon: 'bi-circle-half' },
    weak: { cls: 'sc-flagged', icon: 'bi-x-octagon-fill' },
    unjudged: { cls: 'viva-band-unjudged', icon: 'bi-translate' },
};
const VERDICT = {
    correct: { cls: 'sc-supported', icon: 'bi-check-circle-fill' },
    partial: { cls: 'sc-partial', icon: 'bi-circle-half' },
    wrong: { cls: 'sc-flagged', icon: 'bi-x-octagon-fill' },
    not_in_material: { cls: 'tb-absent', icon: 'bi-question-circle-fill' },
};

function hashParams() {
    return new URLSearchParams(window.location.hash.split('?')[1] || '');
}

const scoreTone = (score) => (score == null ? 'violet' : score >= 75 ? 'emerald' : score >= 45 ? 'accent' : 'rose');
const dimTone = (value) => (value >= 4 ? 'emerald' : value >= 3 ? 'accent' : 'rose');
const BAR_BG = { emerald: 'bg-emerald', accent: 'bg-accent', rose: 'bg-rose', violet: 'bg-violet' };

function clock(seconds) {
    const s = Math.max(0, Math.floor(seconds));
    const two = { minimumIntegerDigits: 2, useGrouping: false };
    return `${fmtNum(Math.floor(s / 60), two)}:${fmtNum(s % 60, two)}`;
}

function BandChip({ band, score }) {
    if (!band) return null;
    const meta = BAND[band] || BAND.unjudged;
    return (
        <span className={'sc-chip ' + meta.cls} data-band={band}>
            <i className={'bi ' + meta.icon} aria-hidden="true" />
            {t('viva.band.' + band)}{score != null ? ` · ${t('viva.room.score', { score, max: 100 })}` : ''}
        </span>
    );
}

function RubricBars({ rubric, compact }) {
    if (!rubric) return null;
    return (
        <ul className={compact ? 'grid grid-cols-2 gap-x-4 gap-y-2' : 'space-y-3'}>
            {RUBRIC.map(dim => {
                const value = rubric[dim];
                if (value == null) return null;
                const tone = dimTone(value);
                const shown = fmtNum(value, { maximumFractionDigits: 1 });
                return (
                    <li key={dim} data-rubric={dim}>
                        <div className="flex items-baseline justify-between gap-2 text-xs">
                            <span className="text-ink-muted">{t('viva.card.rubric.' + dim)}</span>
                            <span className="font-semibold tabular-nums">{t('viva.card.outOfFive', { value: shown, max: 5 })}</span>
                        </div>
                        <div className="h-2 rounded-full bg-white/5 overflow-hidden mt-1" aria-hidden="true">
                            <div className={`h-full rounded-full bar-fill ${BAR_BG[tone]}`} style={{ width: `${Math.max(0, Math.min(5, value)) * 20}%` }} />
                        </div>
                    </li>
                );
            })}
        </ul>
    );
}

function PageLink({ evidence }) {
    const href = evidenceHref(evidence);
    if (!href) return null;
    return (
        <a href={href} className="text-xs text-ink-muted hover:text-accent underline decoration-dotted underline-offset-2 inline-flex items-center gap-1 mt-0.5">
            <i className="bi bi-file-earmark-text" aria-hidden="true" />{t('viva.card.onPage', { title: evidence.document_title, page: evidence.page_number })}
        </a>
    );
}

// ---------------------------------------------------------------------------
// Transcript
// ---------------------------------------------------------------------------
function Judged({ turn }) {
    const rows = (turn.verdicts || []).filter(row => row.checkable && row.label);
    const missed = turn.missed || [];
    if (!rows.length && !missed.length && !turn.rubric) return null;
    return (
        <details className="mt-2 text-sm">
            <summary className="cursor-pointer text-ink-muted hover:text-ink">{t('viva.room.details')}</summary>
            <div className="mt-2 space-y-3">
                {turn.rubric && <RubricBars rubric={turn.rubric} compact />}
                {rows.length > 0 && (
                    <ul className="space-y-1.5">
                        {rows.map(row => {
                            const meta = VERDICT[row.label] || VERDICT.not_in_material;
                            return (
                                <li key={row.i} className="flex flex-wrap items-start gap-x-2 gap-y-1">
                                    <span className={'sc-chip ' + meta.cls}><i className={'bi ' + meta.icon} aria-hidden="true" />{t('teachback.verdict.' + row.label)}</span>
                                    <span className="min-w-0 grow basis-[12rem] break-words">{row.text}<br /><PageLink evidence={row.evidence} /></span>
                                </li>
                            );
                        })}
                    </ul>
                )}
                {missed.length > 0 && (
                    <div>
                        <p className="text-xs font-semibold text-ink-muted">{t('viva.room.missed')}</p>
                        <ul className="mt-1 space-y-1.5">
                            {missed.map((point, i) => (
                                <li key={i} className="flex items-start gap-2">
                                    <i className="bi bi-exclamation-diamond text-accent mt-0.5" aria-hidden="true" />
                                    <span className="min-w-0 break-words">{point.text}<br /><PageLink evidence={point.evidence} /></span>
                                </li>
                            ))}
                        </ul>
                    </div>
                )}
            </div>
        </details>
    );
}

function ExaminerSays({ children, kind = 'examiner', label }) {
    const cls = kind === 'hint' ? 'viva-bubble viva-bubble-hint' : 'viva-bubble';
    return (
        <div className={cls + ' rounded-r-2xl bg-white/5 px-4 py-3'}>
            <p className="text-xs font-semibold text-ink-muted flex items-center gap-1.5">
                <i className={'bi ' + (kind === 'hint' ? 'bi-lightbulb text-accent' : 'bi-person-video3 text-violet')} aria-hidden="true" />{label || t('viva.room.examiner')}
            </p>
            <div className="mt-1 leading-relaxed break-words">{children}</div>
        </div>
    );
}

function TurnView({ turn }) {
    const kindLabel = turn.kind === 'probe' ? t('viva.room.followUp') : turn.kind === 'retry' ? t('viva.room.retry') : t('viva.room.questionN', { n: turn.number });
    return (
        <li className="space-y-2" data-turn={turn.kind} data-testid="viva-turn">
            {turn.hint && <ExaminerSays kind="hint" label={t('viva.room.hint')}>{turn.hint}</ExaminerSays>}
            <ExaminerSays label={`${t('viva.room.examiner')} · ${kindLabel}`}><p className="font-medium">{turn.question}</p></ExaminerSays>
            {turn.answered_at && (
                <>
                    <div className="viva-bubble viva-bubble-student rounded-r-2xl bg-white/5 px-4 py-3 ml-4 sm:ml-10">
                        <p className="text-xs font-semibold text-ink-muted flex items-center gap-1.5">
                            <i className={'bi ' + (turn.input_mode === 'voice' ? 'bi-mic' : 'bi-keyboard')} aria-hidden="true" />
                            {t('viva.room.you')} · {turn.input_mode === 'voice' ? t('viva.room.spoken') : t('viva.room.typed')}
                        </p>
                        <p className="mt-1 leading-relaxed break-words whitespace-pre-line">{turn.answer}</p>
                    </div>
                    <ExaminerSays>
                        <div className="flex flex-wrap items-center gap-2 mb-1"><BandChip band={turn.band} score={turn.score} /></div>
                        <p>{turn.reaction}</p>
                        <Judged turn={turn} />
                    </ExaminerSays>
                </>
            )}
        </li>
    );
}

// ---------------------------------------------------------------------------
// Scorecard
// ---------------------------------------------------------------------------
function Scorecard({ session, onAgain, starting, spoken }) {
    const card = session.scorecard || {};
    const revise = card.revise || [];
    const courseId = session.course.id;
    const headingRef = useRef(null);
    useEffect(() => { if (headingRef.current) headingRef.current.focus(); }, []);
    return (
        <div className="space-y-6" data-testid="viva-scorecard">
            {spoken && <SpokenSummary segments={[{ lines: spoken, lang: session.language }, { lines: summaryLines(card, t), lang: getLanguage() }]} />}
            <section className="glass rounded-3xl p-5 flex flex-col sm:flex-row gap-5 sm:items-center" aria-labelledby="viva-card-h">
                <ProgressRing value={card.score || 0} size={112} stroke={9} tone={scoreTone(card.score)}
                              label={card.score == null ? t('viva.card.noScore') : t('viva.card.overall', { score: card.score, grade: card.grade, max: 100 })}>
                    <div className="text-center leading-tight">
                        <span className="block text-2xl font-display font-semibold">{card.grade || '–'}</span>
                        {card.score != null && <span className="block text-xs text-ink-muted tabular-nums">{fmtNum(card.score)}/{fmtNum(100)}</span>}
                    </div>
                </ProgressRing>
                <div className="min-w-0 grow">
                    <h2 id="viva-card-h" ref={headingRef} tabIndex={-1} className="viva-focus-target font-display text-2xl font-semibold">{t('viva.card.title')}</h2>
                    <p className="text-ink-muted mt-1">{t('viva.card.summary', { answered: card.answered || 0, skipped: card.skipped || 0, followUps: card.follow_ups || 0, hints: card.hints || 0 })}</p>
                    <div className="mt-4 max-w-md"><RubricBars rubric={card.rubric} /></div>
                </div>
            </section>

            <section className="glass rounded-3xl p-5" aria-labelledby="viva-revise-h">
                <h2 id="viva-revise-h" className="font-display text-xl font-semibold">{t('viva.card.revise')}</h2>
                {revise.length === 0 ? <p className="text-ink-muted mt-2">{t('viva.card.reviseNone')}</p> : (
                    <>
                        <ul className="mt-3 divide-y divide-white/10">
                            {revise.map(concept => (
                                <li key={concept.id} className="py-3 flex flex-wrap items-center gap-3 justify-between">
                                    <div className="min-w-0">
                                        <p className="font-medium break-words">{concept.name}</p>
                                        <p className="text-xs text-ink-muted">{t('viva.card.reviseScore', { score: concept.score || 0, max: 100 })}</p>
                                    </div>
                                    <div className="flex flex-wrap gap-2">
                                        <a href={teachLink(concept.id)} className={btn('ghost', 'sm')}><i className="bi bi-chat-square-quote" aria-hidden="true" />{t('teachback.explainItBack')}</a>
                                        <a href={mapLink(courseId, concept.id)} className={btn('ghost', 'sm')}><i className="bi bi-diagram-3" aria-hidden="true" />{t('viva.card.openMap')}</a>
                                    </div>
                                </li>
                            ))}
                        </ul>
                        <a href={repairLink(revise[0].id)} className={btn('primary') + ' mt-4'} data-testid="viva-practise"><i className="bi bi-bullseye" aria-hidden="true" />{t('viva.card.practise')}</a>
                    </>
                )}
            </section>

            <section aria-labelledby="viva-questions-h" className="space-y-3">
                <h2 id="viva-questions-h" className="font-display text-xl font-semibold">{t('viva.card.questions')}</h2>
                <ol className="space-y-3 stagger">
                    {(card.questions || []).map((q, i) => (
                        <li key={q.number} className="glass rounded-3xl p-5" style={{ '--i': i }} data-testid="viva-card-question" data-status={q.status}>
                            <div className="flex flex-wrap items-start justify-between gap-3">
                                <div className="min-w-0">
                                    <p className={EYEBROW}>{t('viva.room.questionN', { n: q.number })} · {q.concept && q.concept.name}</p>
                                    <p className="font-medium mt-1 break-words">{q.status === 'skipped' ? t('viva.card.notAsked') : q.question}</p>
                                </div>
                                {q.status === 'answered' && <span className="text-lg font-semibold tabular-nums">{t('viva.room.score', { score: q.score, max: 100 })}</span>}
                                {q.status !== 'answered' && <span className="sc-chip viva-band-unjudged">{t('viva.card.status.' + q.status)}</span>}
                            </div>
                            {q.status === 'answered' && (
                                <>
                                    <div className="mt-3"><RubricBars rubric={q.rubric} compact /></div>
                                    <p className="text-xs text-ink-muted mt-3">
                                        {t('viva.card.followUps', { count: q.follow_ups })}{q.hinted ? ` · ${t('viva.card.hinted')}` : ''}
                                    </p>
                                </>
                            )}
                            {q.mistakes && q.mistakes.length > 0 && (
                                <div className="mt-3">
                                    <p className="text-xs font-semibold text-ink-muted">{t('viva.card.mistakes')}</p>
                                    <ul className="mt-1 space-y-2">
                                        {q.mistakes.map((m, j) => (
                                            <li key={j} className="flex items-start gap-2 text-sm" data-mistake={m.type}>
                                                <i className={'bi mt-0.5 ' + (m.type === 'wrong' ? 'bi-x-octagon text-rose' : 'bi-exclamation-diamond text-accent')} aria-hidden="true" />
                                                <span className="min-w-0 break-words">
                                                    <span className="font-semibold">{m.type === 'wrong' ? t('viva.card.wrong') : t('viva.card.missedPoint')}: </span>{m.text}
                                                    {m.reason ? <span className="block text-xs text-ink-muted">{m.reason}</span> : null}
                                                    <PageLink evidence={m.evidence} />
                                                </span>
                                            </li>
                                        ))}
                                    </ul>
                                </div>
                            )}
                        </li>
                    ))}
                </ol>
            </section>

            <details className="glass rounded-3xl p-5">
                <summary className="cursor-pointer font-semibold">{t('viva.card.transcript')}</summary>
                <ol className="mt-4 space-y-4">{session.turns.map(turn => <TurnView key={turn.id} turn={turn} />)}</ol>
            </details>

            <div className="flex flex-wrap gap-2">
                <button type="button" className={btn('ai')} onClick={onAgain} disabled={starting}>
                    {starting ? <span className="spinner" aria-hidden="true" /> : <i className="bi bi-arrow-repeat" aria-hidden="true" />}{t('viva.card.again')}
                </button>
                <a href={vivaLink(courseId)} className={btn('ghost')}>{t('viva.room.backToSetup')}</a>
            </div>
        </div>
    );
}

// ---------------------------------------------------------------------------
// Exam room
// ---------------------------------------------------------------------------
function ProgressDots({ session }) {
    const { done, number, total } = session.progress;
    const finished = session.status === 'finished';
    return (
        <ol className="flex items-center gap-2" aria-label={t('viva.room.progress', { done, total })}>
            {Array.from({ length: total }, (_, i) => {
                const n = i + 1;
                const state = finished || n <= done ? 'done' : n === number ? 'current' : 'upcoming';
                return (
                    <li key={n} className={`viva-dot viva-dot-${state}`} data-state={state}>
                        <span className="sr-only">{t('viva.room.dot.' + state, { n })}</span>
                    </li>
                );
            })}
        </ol>
    );
}

function CalmTimer({ since }) {
    const start = useMemo(() => new Date(since).getTime(), [since]);
    const [now, setNow] = useState(Date.now());
    useEffect(() => { const id = setInterval(() => setNow(Date.now()), 1000); return () => clearInterval(id); }, []);
    const seconds = (now - start) / 1000;
    return (
        <span className="text-sm text-ink-muted tabular-nums inline-flex items-center gap-1.5" role="timer" aria-live="off"
              aria-label={t('viva.room.timer', { time: clock(seconds) })}>
            <i className="bi bi-hourglass-split" aria-hidden="true" />{clock(seconds)}
        </span>
    );
}

function ExamRoom({ session, setSession, onFinished }) {
    const [text, setText] = useState('');
    const [mode, setMode] = useState('text');
    const [busy, setBusy] = useState(false);
    const [muted, setMutedState] = useState(isMuted());
    const [noVoice, setNoVoice] = useState(false);
    const [announce, setAnnounce] = useState('');
    const spokenFor = useRef(null);
    const fieldRef = useRef(null);
    const current = session.current;
    const lang = session.language;
    const last = [...session.turns].reverse().find(turn => turn.answered_at);
    const voice = useVoiceConversation({
        sessionId: session.id, lang, current,
        onAnswered: (next) => { setText(''); setMode('text'); setSession(next); },
        onFinished: (lines, next) => (onFinished ? onFinished(lines, next) : setSession(next)),
        onToTyping: (value) => {
            if (value) { setText(value); setMode('voice'); }
            setTimeout(() => { if (fieldRef.current) fieldRef.current.focus(); }, 0);
        },
    });
    const voicePhase = voice.state.phase;
    const voiceOn = voicePhase !== 'off';
    const voiceSending = voicePhase === 'sending';

    const examinerLine = useCallback(() => {
        if (!current) return '';
        const reaction = last && last.position === current.position - 1 ? last.reaction : '';
        return [reaction, current.hint, current.question].filter(Boolean).join(' ');
    }, [current, last]);

    useEffect(() => {
        if (!current || spokenFor.current === current.id) return undefined;
        spokenFor.current = current.id;
        if (voiceOn) return undefined; // the voice conversation speaks for itself
        const line = examinerLine();
        setAnnounce(line);
        let cancelled = false;
        if (speechSupported()) {
            voicesReady().then(() => {
                if (cancelled) return;
                const result = speak(line, lang);
                setNoVoice(result === 'no-voice');
            });
        }
        return () => { cancelled = true; };
    }, [current, examinerLine, lang, voiceOn]);
    useEffect(() => () => stopSpeaking(), []);
    useEffect(() => {
        if (speechSupported() && lang === 'bn') voicesReady().then(() => setNoVoice(!voiceFor('bn')));
    }, [lang]);

    const toggleMute = () => {
        const next = !muted;
        setMuted(next);
        setMutedState(next);
        if (!next && current && !voiceOn) setNoVoice(speak(examinerLine(), lang) === 'no-voice');
    };
    const replay = () => { if (current) setNoVoice(speak(current.question, lang) === 'no-voice'); };

    const submit = async (event) => {
        if (event) event.preventDefault();
        const answer = text.trim();
        if (!answer || busy || voiceSending) return;
        if (voicePhase === 'editing') { voice.dispatch({ type: 'SUBMIT', text: answer }); return; }
        setBusy(true);
        stopSpeaking();
        try {
            const result = await API.post(`/learner/viva/${session.id}/answer/`, { text: answer, input_mode: mode });
            setText('');
            setMode('text');
            setSession(result.session);
            if (!result.next) setAnnounce(result.turn.reaction);
        } catch (e) {
            ui.toast(e.message, 'error');
        } finally {
            setBusy(false);
        }
    };
    const end = async () => {
        const wasVoice = voiceOn;
        if (voicePhase === 'speaking' || voicePhase === 'listening') voice.dispatch({ type: 'PAUSE' });
        const ok = await ui.confirm({ title: t('viva.room.endTitle'), body: t('viva.room.endBody'), confirmLabel: t('viva.room.end'), danger: true });
        if (!ok) return;
        stopSpeaking();
        try {
            const finished = await API.post(`/learner/viva/${session.id}/finish/`, {});
            voice.dispatch({ type: 'STOP' });
            if (wasVoice && onFinished) onFinished([], finished); else setSession(finished);
        } catch (e) { ui.toast(e.message, 'error'); }
    };
    const onKeyDown = (event) => {
        if (event.key === 'Enter' && (event.ctrlKey || event.metaKey)) submit(event);
    };

    return (
        <div className="space-y-5" data-testid="viva-room">
            <div className="glass rounded-3xl p-4 flex flex-wrap items-center justify-between gap-3">
                <div className="flex items-center gap-4 min-w-0">
                    <ProgressDots session={session} />
                    <span className="text-sm text-ink-muted">{t('viva.room.questionOf', { n: session.progress.number, total: session.progress.total })}</span>
                </div>
                <div className="flex flex-wrap items-center gap-2">
                    <CalmTimer since={session.created_at} />
                    {voice.supported && (
                        <button type="button" role="switch" aria-checked={voiceOn} onClick={() => voice.setEnabled(!voiceOn)} disabled={voiceSending}
                                className={btn(voiceOn ? 'ai' : 'subtle', 'sm')} aria-label={t('viva.voice.toggle')} title={t('viva.voice.toggle')}
                                data-testid="viva-voice-switch">
                            <i className="bi bi-soundwave" aria-hidden="true" /><span className="hidden sm:inline" aria-hidden="true">{t('viva.voice.toggle')}</span>
                        </button>
                    )}
                    {speechSupported() && (
                        <>
                            {!voiceOn && (
                                <button type="button" className={btn('subtle', 'sm')} onClick={replay} disabled={muted || !current}
                                        aria-label={t('viva.room.replay')} title={t('viva.room.replay')}>
                                    <i className="bi bi-arrow-counterclockwise" aria-hidden="true" />
                                </button>
                            )}
                            <button type="button" className={btn('subtle', 'sm')} onClick={toggleMute} aria-pressed={muted}
                                    aria-label={muted ? t('viva.room.unmute') : t('viva.room.mute')} title={muted ? t('viva.room.unmute') : t('viva.room.mute')}
                                    data-testid="viva-mute">
                                <i className={'bi ' + (muted ? 'bi-volume-mute' : 'bi-volume-up')} aria-hidden="true" />
                            </button>
                        </>
                    )}
                    <button type="button" className={btn('ghost', 'sm')} onClick={end}>{t('viva.room.end')}</button>
                </div>
            </div>
            {noVoice && !muted && !voiceOn && <p className="text-sm text-ink-muted"><i className="bi bi-info-circle mr-1.5" aria-hidden="true" />{t('viva.room.noVoice')}</p>}

            <ol className="space-y-4" aria-label={t('viva.room.transcript')}>
                {session.turns.map(turn => <TurnView key={turn.id} turn={turn} />)}
            </ol>
            <p className="sr-only" aria-live="polite" data-testid="viva-live">{announce}</p>

            {current && voiceOn && <VoicePanel voice={voice} lang={lang} text={text} />}
            {current && !voiceOn && voice.state.notice && (
                <p className="text-sm flex items-start gap-2 rounded-2xl border border-accent/30 bg-accent/10 px-4 py-3" role="status"
                   data-testid="viva-voice-fallback" data-notice={voice.state.notice}>
                    <i className="bi bi-keyboard text-accent mt-0.5" aria-hidden="true" />{t(`viva.voice.notice.${voice.state.notice}`)}
                </p>
            )}
            {current && (!voiceOn || voicePhase === 'editing') && (
                <form onSubmit={submit} className="glass rounded-3xl p-5 space-y-3">
                    <label htmlFor="viva-answer" className={LABEL}>{t('viva.room.answerLabel')}</label>
                    <textarea id="viva-answer" ref={fieldRef} className={FIELD + ' min-h-[7rem]'} value={text} maxLength={MAX_CHARS}
                              onChange={e => setText(e.target.value)} onKeyDown={onKeyDown} disabled={busy || voiceSending}
                              placeholder={t('viva.room.answerPlaceholder')} lang={lang} aria-describedby="viva-answer-help" />
                    <p id="viva-answer-help" className="text-xs text-ink-muted">{t('viva.room.shortcut')}</p>
                    <div className="flex flex-wrap items-center gap-2 justify-between">
                        <div className="flex items-center gap-2">
                            <VoiceInput value={text} variant="labelled" language={lang} disabled={busy}
                                        onChange={value => { setText(value); setMode('voice'); }}
                                        onStateChange={state => { if (state === 'recording' || state === 'listening') stopSpeaking(); }}
                                        onTranscript={() => fieldRef.current && fieldRef.current.focus()} />
                        </div>
                        <button type="submit" className={btn('primary')} disabled={busy || voiceSending || !text.trim()} data-testid="viva-submit">
                            {busy ? <><span className="spinner" aria-hidden="true" />{t('viva.room.submitting')}</> : <><i className="bi bi-send" aria-hidden="true" />{t('viva.room.submit')}</>}
                        </button>
                    </div>
                </form>
            )}
        </div>
    );
}

function VivaSessionPage({ sessionId }) {
    const [session, setSession] = useState(null);
    const [failed, setFailed] = useState('');
    const [starting, setStarting] = useState(false);
    const [spoken, setSpoken] = useState(null); // a voice viva ended: its last verdict, read with the result
    const finishedByVoice = useCallback((lines, next) => { setSpoken(lines || []); setSession(next); }, []);
    useEffect(() => {
        let alive = true;
        API.get(`/learner/viva/${sessionId}/`).then(data => { if (alive) setSession(data); })
            .catch(() => { if (alive) setFailed('loadFailed'); });
        return () => { alive = false; };
    }, [sessionId]);

    const again = async () => {
        setStarting(true);
        try {
            const next = await API.post('/learner/viva/', { course: session.course.id, topic: session.topic ? session.topic.id : null, language: session.language, length: session.length });
            window.location.hash = `#/viva/${next.id}`;
        } catch (e) { ui.toast(e.message, 'error'); setStarting(false); }
    };

    const header = (
        <header>
            {session && (
                <a href={`#/courses/${session.course.id}`} className="text-sm text-ink-muted hover:text-ink transition inline-flex items-center gap-2 mb-4">
                    <i className="bi bi-arrow-left" aria-hidden="true" />{session.course.code || session.course.title}
                </a>
            )}
            <p className={EYEBROW}>{t('viva.eyebrow')}{session && session.topic ? ` · ${session.topic.name}` : ''}</p>
            <h1 className={H1}>{session && session.status === 'finished' ? t('viva.card.pageTitle') : t('viva.room.title')}</h1>
            {session && session.status !== 'finished' && <p className="text-ink-muted mt-2">{t('viva.room.subtitle')}</p>}
        </header>
    );
    if (failed) {
        return <div className="space-y-6 page-enter">{header}<EmptyState icon="bi-mic-mute" title={t('viva.room.' + failed)} action={<a href="#/viva" className={btn('primary')}>{t('viva.room.backToSetup')}</a>} /></div>;
    }
    if (!session) return <div className="space-y-6 page-enter">{header}<LoadingSkeleton /></div>;
    return (
        <div className="space-y-6 page-enter">
            {header}
            {session.status === 'finished'
                ? <Scorecard session={session} onAgain={again} starting={starting} spoken={spoken} />
                : <ExamRoom session={session} setSession={setSession} onFinished={finishedByVoice} />}
        </div>
    );
}

// ---------------------------------------------------------------------------
// Setup
// ---------------------------------------------------------------------------
function History({ courseId }) {
    const [rows, setRows] = useState(null);
    useEffect(() => {
        if (!courseId) return undefined;
        let alive = true;
        API.get(`/learner/viva/?course=${encodeURIComponent(courseId)}`).then(d => { if (alive) setRows((d && d.results) || []); })
            .catch(() => { if (alive) setRows([]); });
        return () => { alive = false; };
    }, [courseId]);
    return (
        <section className="glass rounded-3xl p-5" aria-labelledby="viva-history-h" data-testid="viva-history">
            <h2 id="viva-history-h" className="font-display text-xl font-semibold">{t('viva.history.title')}</h2>
            {rows === null ? <div className="mt-3"><LoadingSkeleton /></div> : rows.length === 0 ? <p className="text-ink-muted mt-2">{t('viva.history.empty')}</p> : (
                <ul className="mt-3 divide-y divide-white/10">
                    {rows.map(row => (
                        <li key={row.id}>
                            <a href={`#/viva/${row.id}`} className="py-3 flex items-center justify-between gap-3 hover:text-accent transition">
                                <span className="min-w-0">
                                    <span className="block font-medium break-words">{row.topic ? row.topic.name : t('viva.history.examiner')}</span>
                                    <span className="block text-xs text-ink-muted">{fmtDate(row.created_at)} · {t('viva.history.questions', { count: row.length })}</span>
                                </span>
                                <span className="shrink-0 text-sm font-semibold tabular-nums">
                                    {row.status === 'finished' ? (row.grade ? `${row.grade} · ${fmtNum(row.score)}` : '–') : t('viva.history.inProgress')}
                                </span>
                            </a>
                        </li>
                    ))}
                </ul>
            )}
        </section>
    );
}

function VivaSetup() {
    const params = useMemo(() => hashParams(), []);
    const [courses, setCourses] = useState(null);
    const [courseId, setCourseId] = useState(params.get('course') || '');
    const [concepts, setConcepts] = useState(null);
    const [topic, setTopic] = useState(params.get('topic') || '');
    const [language, setLanguage] = useState(getLanguage() === 'bn' ? 'bn' : 'en');
    const [length, setLength] = useState(5);
    const [starting, setStarting] = useState(false);
    const [voiceMode, setVoiceMode] = useState(() => conversationSupported() && voicePreferred());

    useEffect(() => {
        let alive = true;
        getAll('/courses/').then(list => {
            if (!alive) return;
            setCourses(list);
            setCourseId(prev => (prev && list.some(c => String(c.id) === prev) ? prev : (list[0] ? String(list[0].id) : '')));
        }).catch(() => { if (alive) setCourses([]); });
        return () => { alive = false; };
    }, []);
    useEffect(() => {
        if (!courseId) return undefined;
        let alive = true;
        setConcepts(null);
        API.get(`/learner/map/?course=${encodeURIComponent(courseId)}`)
            .then(d => { if (alive) setConcepts(((d && d.nodes) || []).slice().sort((a, b) => a.name.localeCompare(b.name))); })
            .catch(() => { if (alive) setConcepts([]); });
        return () => { alive = false; };
    }, [courseId]);
    useEffect(() => {
        if (concepts && topic && !concepts.some(c => String(c.id) === String(topic))) setTopic('');
    }, [concepts, topic]);

    const start = async (event) => {
        event.preventDefault();
        if (!courseId || starting) return;
        setStarting(true);
        try {
            const session = await API.post('/learner/viva/', { course: courseId, topic: topic ? Number(topic) : null, language, length });
            window.location.hash = `#/viva/${session.id}`;
        } catch (e) {
            ui.toast(e.message, 'error');
            setStarting(false);
        }
    };

    const header = (
        <header>
            <p className={EYEBROW}>{t('viva.eyebrow')}</p>
            <h1 className={H1}>{t('viva.title')}</h1>
            <p className="text-ink-muted mt-2">{t('viva.subtitle')}</p>
        </header>
    );
    if (courses === null) return <div className="space-y-6 page-enter">{header}<LoadingSkeleton /></div>;
    if (!courses.length) {
        return <div className="space-y-6 page-enter">{header}<EmptyState icon="bi-journal-bookmark" title={t('viva.setup.noCourses')} desc={t('viva.setup.noCoursesDesc')} action={<a href="#/courses" className={btn('primary')}>{t('viva.setup.goToCourses')}</a>} /></div>;
    }
    return (
        <div className="space-y-6 page-enter">
            {header}
            <div className="grid grid-cols-1 lg:grid-cols-[minmax(0,1fr)_360px] gap-6 items-start">
                <form onSubmit={start} className="glass rounded-3xl p-5 space-y-5" data-testid="viva-setup">
                    <div>
                        <label htmlFor="viva-course" className={LABEL}>{t('viva.setup.course')}</label>
                        <select id="viva-course" className={FIELD} value={courseId} onChange={e => { setCourseId(e.target.value); setTopic(''); }}>
                            {courses.map(c => <option key={c.id} value={String(c.id)}>{c.code ? `${c.code} · ${c.title}` : c.title}</option>)}
                        </select>
                    </div>
                    <div>
                        <label htmlFor="viva-topic" className={LABEL}>{t('viva.setup.topic')}</label>
                        <select id="viva-topic" className={FIELD} value={topic} onChange={e => setTopic(e.target.value)} disabled={concepts === null}>
                            <option value="">{t('viva.setup.examinerPicks')}</option>
                            {(concepts || []).map(c => <option key={c.id} value={String(c.id)}>{c.name}</option>)}
                        </select>
                        <p className="text-xs text-ink-muted mt-1">{topic ? t('viva.setup.topicHelp') : t('viva.setup.examinerHelp')}</p>
                    </div>
                    <fieldset>
                        <legend className={LABEL}>{t('viva.setup.language')}</legend>
                        <div className="flex flex-wrap gap-2 mt-1">
                            {['en', 'bn'].map(code => (
                                <label key={code} className={'cursor-pointer rounded-xl border px-4 py-2 text-sm transition ' + (language === code ? 'border-accent bg-accent/10 text-ink' : 'border-white/10 text-ink-muted hover:text-ink')}>
                                    <input type="radio" name="viva-language" value={code} checked={language === code} onChange={() => setLanguage(code)} className="sr-only" />
                                    <span lang={code}>{t('viva.setup.lang.' + code)}</span>
                                </label>
                            ))}
                        </div>
                    </fieldset>
                    <fieldset>
                        <legend className={LABEL}>{t('viva.setup.length')}</legend>
                        <div className="flex flex-wrap gap-2 mt-1">
                            {LENGTHS.map(n => (
                                <label key={n} className={'cursor-pointer rounded-xl border px-4 py-2 text-sm tabular-nums transition ' + (length === n ? 'border-accent bg-accent/10 text-ink' : 'border-white/10 text-ink-muted hover:text-ink')}>
                                    <input type="radio" name="viva-length" value={n} checked={length === n} onChange={() => setLength(n)} className="sr-only" />
                                    {t('viva.setup.lengthOption', { count: n })}
                                </label>
                            ))}
                        </div>
                    </fieldset>
                    {conversationSupported() && (
                        <div className="rounded-2xl border border-white/10 px-4" data-testid="viva-voice-setting">
                            <Switch id="viva-voice-mode" checked={voiceMode} label={t('viva.setup.voice')} desc={t('viva.setup.voiceHelp')}
                                    onChange={(on) => { setVoiceMode(on); setVoicePreferred(on); }} />
                        </div>
                    )}
                    {concepts && concepts.length === 0 && <p className="text-sm text-ink-muted" role="status"><i className="bi bi-info-circle mr-1.5" aria-hidden="true" />{t('viva.setup.noMaterial')}</p>}
                    <button type="submit" className={btn('primary', 'lg')} disabled={starting || !courseId || (concepts !== null && concepts.length === 0)} data-testid="viva-start">
                        {starting ? <><span className="spinner" aria-hidden="true" />{t('viva.setup.starting')}</> : <><i className={'bi ' + (voiceMode ? 'bi-soundwave' : 'bi-mic')} aria-hidden="true" />{t('viva.setup.start')}</>}
                    </button>
                </form>
                <div className="space-y-6">
                    <section className="glass rounded-3xl p-5" aria-labelledby="viva-how-h">
                        <h2 id="viva-how-h" className="font-display text-xl font-semibold">{t('viva.setup.howTitle')}</h2>
                        <ol className="mt-3 space-y-2 text-sm text-ink-muted list-decimal pl-5">
                            <li>{t('viva.setup.how1')}</li>
                            <li>{t('viva.setup.how2')}</li>
                            <li>{t('viva.setup.how3')}</li>
                        </ol>
                    </section>
                    <History courseId={courseId} />
                </div>
            </div>
        </div>
    );
}

export function VivaPage({ sessionId }) {
    return sessionId ? <VivaSessionPage key={sessionId} sessionId={sessionId} /> : <VivaSetup />;
}

export default VivaPage;
