// The viva's hands-free voice conversation: the hook that runs voiceLoop.js's effects
// (speech, microphone, timers, the answer POST) and the voice orb panel of the exam room.
//   useVoiceConversation(...)  -> { state, supported, start, setEnabled, dispatch, repeat, resume, subscribeLevel }
//   <VoicePanel voice={...} />   the orb, live transcript, "Sending in 2 s" grace and the controls
//   <SpokenSummary lines lang /> reads the finished viva's result aloud on the scorecard
//   <VoiceOrb state subscribe /> violet = examiner speaking, orange = listening (follows the mic level),
//                                spinner = thinking, dim = paused
import React, { useCallback, useEffect, useRef, useState } from 'react';
import { PANEL, PanelHeader, btn } from '../components/ui';
import { API } from '../lib/api';
import { getLanguage, t } from '../lib/i18n';
import { createListener, hadUserGesture, pickEngine, setVoicePreferred, speakLines, voicePreferred } from './voiceEngine';
import { TIMING, answerText, feedbackLines, initialState, orbState, questionLines, transition } from './voiceLoop';
import { stopSpeaking } from './speech';

const GRACE_SECONDS = Math.round(TIMING.graceMs / 1000);
/** Our own phrases ("Question 2.") only when the interface speaks the viva's language. */
const spokenT = (lang) => (getLanguage() === lang ? t : null);

export function useVoiceConversation({ sessionId, lang, current, onAnswered, onFinished, onToTyping }) {
    const [engine] = useState(() => pickEngine());
    const [state, setState] = useState(() => initialState({ enabled: Boolean(engine) && voicePreferred(), engine: engine || 'speech' }));
    const stateRef = useRef(state);
    const props = useRef({});
    props.current = { sessionId, lang, current, onAnswered, onFinished, onToTyping };
    const timers = useRef(new Map());
    const cancelSpeech = useRef(null);
    const listener = useRef(null);
    const ctxRef = useRef(null);
    const submitRun = useRef(0);
    const levelSubs = useRef(new Set());
    const alive = useRef(true);
    const dispatchRef = useRef(() => {});

    const clearTimers = useCallback(() => { timers.current.forEach(id => clearTimeout(id)); timers.current.clear(); }, []);

    const submit = useCallback(async (text) => {
        submitRun.current += 1;
        const run = submitRun.current;
        try {
            const result = await API.post(`/learner/viva/${props.current.sessionId}/answer/`, { text, input_mode: 'voice' });
            if (!alive.current || run !== submitRun.current) return;
            const finished = Boolean(result.session && result.session.status === 'finished');
            const lines = feedbackLines({ turn: result.turn, next: result.next }, spokenT(props.current.lang));
            dispatchRef.current({ type: 'SUBMIT_OK', lines, finished });
            if (finished) props.current.onFinished(lines, result.session);
            else props.current.onAnswered(result.session);
        } catch (e) {
            if (!alive.current || run !== submitRun.current) return;
            dispatchRef.current({ type: 'SUBMIT_FAIL', message: e && e.message });
        }
    }, []);

    const runEffect = useCallback((effect) => {
        switch (effect.type) {
        case 'clearTimers': clearTimers(); break;
        case 'timer':
            clearTimeout(timers.current.get(effect.name));
            timers.current.set(effect.name, setTimeout(() => {
                timers.current.delete(effect.name);
                dispatchRef.current({ type: 'TIMEOUT', name: effect.name });
            }, effect.ms));
            break;
        case 'clearTimer': clearTimeout(timers.current.get(effect.name)); timers.current.delete(effect.name); break;
        case 'speak':
            if (cancelSpeech.current) cancelSpeech.current();
            cancelSpeech.current = speakLines(effect.lines, props.current.lang, {
                onDone: (result) => {
                    cancelSpeech.current = null;
                    dispatchRef.current({ type: 'SPEECH_END', noVoice: result === 'no-voice', blocked: result === 'blocked' });
                },
            });
            break;
        case 'stopSpeech':
            if (cancelSpeech.current) cancelSpeech.current();
            cancelSpeech.current = null;
            stopSpeaking();
            break;
        case 'listen': if (listener.current) listener.current.start(); break;
        case 'stopListen': if (listener.current) listener.current.stop({ transcribe: Boolean(effect.transcribe) }); break;
        case 'submit': submit(effect.text); break;
        case 'abortSubmit': submitRun.current += 1; break;
        case 'toTyping': props.current.onToTyping(effect.text || ''); break;
        default: break; // 'finish' / 'announce': the UI reads them from the state
        }
    }, [clearTimers, submit]);

    const dispatch = useCallback((event) => {
        if (!alive.current) return;
        const { state: next, effects } = transition(stateRef.current, event);
        if (next === stateRef.current && !effects.length) return;
        stateRef.current = next;
        setState(next);
        effects.forEach(runEffect);
    }, [runEffect]);
    dispatchRef.current = dispatch;

    // The audio context (level meter, WAV conversion) is made inside a user gesture.
    const ensureContext = useCallback(() => {
        const Context = window.AudioContext || window.webkitAudioContext;
        if (!Context) return;
        const ctx = ctxRef.current;
        if (!ctx || ctx.state === 'closed') {
            try { ctxRef.current = new Context(); } catch { ctxRef.current = null; }
        } else if (ctx.state === 'suspended') {
            ctx.resume().catch(() => {});
        }
    }, []);

    const start = useCallback(() => {
        ensureContext();
        dispatch({ type: 'START', lines: questionLines(props.current.current, spokenT(props.current.lang)) });
    }, [dispatch, ensureContext]);
    const setEnabled = useCallback((on) => {
        setVoicePreferred(on);
        if (on) start(); else dispatch({ type: 'TO_TYPING' });
    }, [dispatch, start]);
    const repeat = useCallback((text) => { ensureContext(); dispatch({ type: 'REPEAT', lines: questionLines(props.current.current, spokenT(props.current.lang)), text }); }, [dispatch, ensureContext]);
    const resume = useCallback((text) => { ensureContext(); dispatch({ type: 'RESUME', text }); }, [dispatch, ensureContext]);
    const subscribeLevel = useCallback((fn) => { levelSubs.current.add(fn); return () => levelSubs.current.delete(fn); }, []);

    useEffect(() => {
        alive.current = true;
        if (engine) {
            listener.current = createListener({
                engine, lang,
                getContext: () => ctxRef.current,
                onEvent: (event) => dispatchRef.current(event),
                onLevel: (level) => levelSubs.current.forEach(fn => fn(level)),
            });
        }
        // Coming from the setup's Start button (a gesture on this page): start talking at once.
        if (stateRef.current.phase === 'idle' && props.current.current && hadUserGesture()) start();
        return () => {
            alive.current = false;
            clearTimers();
            submitRun.current += 1;
            if (cancelSpeech.current) cancelSpeech.current();
            stopSpeaking();
            if (listener.current) listener.current.destroy();
            listener.current = null;
            const ctx = ctxRef.current;
            ctxRef.current = null;
            if (ctx && ctx.state !== 'closed') ctx.close().catch(() => {});
        };
    }, []); // eslint-disable-line react-hooks/exhaustive-deps -- one conversation per exam room

    // Space = done talking (or skip / send now), Escape = pause (or edit during the grace).
    useEffect(() => {
        const onKey = (event) => {
            if (event.defaultPrevented || event.altKey || event.ctrlKey || event.metaKey || event.repeat) return;
            const target = event.target;
            if (target && target.closest && target.closest('input, textarea, select, button, a, summary, [contenteditable="true"], [role="dialog"], [role="alertdialog"]')) return;
            const { phase } = stateRef.current;
            if (event.key === ' ' && ['speaking', 'listening', 'grace'].includes(phase)) {
                event.preventDefault();
                dispatch({ type: 'DONE' });
            } else if (event.key === 'Escape' && ['speaking', 'listening', 'grace'].includes(phase)) {
                event.preventDefault();
                dispatch({ type: phase === 'grace' ? 'CANCEL' : 'PAUSE' });
            }
        };
        document.addEventListener('keydown', onKey);
        return () => document.removeEventListener('keydown', onKey);
    }, [dispatch]);

    return { state, supported: Boolean(engine), start, setEnabled, dispatch, repeat, resume, subscribeLevel };
}

export function VoiceOrb({ state, subscribe, size = 'lg', label }) {
    const ref = useRef(null);
    useEffect(() => {
        if (!subscribe) return undefined;
        return subscribe((level) => { if (ref.current) ref.current.style.setProperty('--lvl', String(Math.round(level * 100) / 100)); });
    }, [subscribe]);
    return (
        <div ref={ref} className={`vorb vorb-${size}`} data-state={state} role="img" aria-label={label || t(`viva.voice.orb.${state}`)}
             data-testid="viva-voice-orb">
            <span className="vorb-halo" aria-hidden="true" />
            <span className="vorb-ring" aria-hidden="true" />
            <span className="vorb-core" aria-hidden="true" />
        </div>
    );
}

function statusKey(s) {
    if (s.phase === 'listening') return !s.open ? 'opening' : s.heard ? 'hearing' : 'listening';
    return s.phase;
}
const HELP = { speaking: 'speaking', listening: 'listening', hearing: 'listening', grace: 'grace', paused: 'paused', editing: 'editing' };
const PRIMARY = {
    idle: { label: 'viva.voice.start', icon: 'bi-play-fill', event: 'START' },
    speaking: { label: 'viva.voice.skip', icon: 'bi-skip-forward-fill', event: 'DONE' },
    listening: { label: 'viva.voice.done', icon: 'bi-check2-circle', event: 'DONE' },
    grace: { label: 'viva.voice.sendNow', icon: 'bi-send', event: 'SEND_NOW' },
    transcribing: { label: 'viva.voice.status.transcribing', busy: true },
    sending: { label: 'viva.voice.status.sending', busy: true },
    paused: { label: 'viva.voice.resume', icon: 'bi-play-fill', event: 'RESUME' },
};

/** The exam room's voice panel. `text` is the answer box's text (used while editing). */
export function VoicePanel({ voice, lang, text = '' }) {
    const s = voice.state;
    const key = statusKey(s);
    const heard = answerText(s);
    const primary = PRIMARY[s.phase];
    const editing = s.phase === 'editing';
    const showTranscript = ['listening', 'transcribing', 'grace', 'sending', 'paused'].includes(s.phase) && (s.phase !== 'paused' || heard);
    const status = t(`viva.voice.status.${key}`, { seconds: GRACE_SECONDS });
    const help = HELP[key] ? t(`viva.voice.help.${HELP[key]}`) : '';
    const announce = [t(`viva.voice.status.${s.phase === 'listening' ? (s.open ? 'listening' : 'opening') : s.phase}`, { seconds: GRACE_SECONDS }),
        s.notice ? t(`viva.voice.notice.${s.notice}`) : ''].filter(Boolean).join(' ');

    const onPrimary = () => {
        if (!primary || primary.busy) return;
        if (primary.event === 'START') voice.start();
        else if (primary.event === 'RESUME') voice.resume();
        else voice.dispatch({ type: primary.event });
    };

    return (
        <section className={`${PANEL} viva-voice`} aria-labelledby="viva-voice-h" data-testid="viva-voice" data-phase={s.phase}>
            <PanelHeader id="viva-voice-h" icon="bi-soundwave" tone="text-violet" title={t('viva.voice.title')} className={editing ? 'mb-3' : 'mb-2'} />
            {s.noVoice && (
                <p className="text-sm text-ink-muted mb-3 flex items-start gap-2" role="status" data-testid="viva-voice-novoice">
                    <i className="bi bi-info-circle mt-0.5" aria-hidden="true" />{t('viva.voice.notice.noVoice')}
                </p>
            )}
            {editing ? (
                <div className="flex flex-wrap items-center gap-3 justify-between">
                    <div className="flex items-center gap-3 min-w-0">
                        <VoiceOrb state="paused" size="sm" />
                        <div className="min-w-0">
                            <p className="font-medium">{status}</p>
                            <p className="text-xs text-ink-muted">{s.notice ? t(`viva.voice.notice.${s.notice}`) : help}</p>
                        </div>
                    </div>
                    <div className="flex flex-wrap gap-2">
                        <button type="button" className={btn('ghost', 'sm')} onClick={() => voice.resume(text)} data-testid="viva-voice-speak-again">
                            <i className="bi bi-mic" aria-hidden="true" />{t('viva.voice.speakAgain')}
                        </button>
                        <button type="button" className={btn('subtle', 'sm')} onClick={() => voice.repeat(text)}>
                            <i className="bi bi-arrow-counterclockwise" aria-hidden="true" />{t('viva.voice.repeat')}
                        </button>
                    </div>
                </div>
            ) : (
                <div className="flex flex-col items-center text-center gap-3">
                    <VoiceOrb state={orbState(s.phase)} subscribe={voice.subscribeLevel} />
                    <div className="min-h-[3.25rem]">
                        <p className="font-display text-xl font-semibold" data-testid="viva-voice-status">{status}</p>
                        {help && !s.notice && <p className="text-sm text-ink-muted mt-0.5">{help}</p>}
                    </div>
                    {showTranscript && (
                        <div className="w-full text-left">
                            <p className="text-xs font-semibold text-ink-muted flex items-center gap-1.5"><i className="bi bi-mic text-accent" aria-hidden="true" />{t('viva.voice.transcriptLabel')}</p>
                            <p className={'mt-1 rounded-2xl bg-white/5 border border-white/10 px-4 py-3 min-h-[3.25rem] leading-relaxed break-words ' + (heard ? '' : 'text-ink-muted')}
                               lang={lang} data-testid="viva-voice-transcript">{heard || t('viva.voice.transcriptEmpty')}</p>
                        </div>
                    )}
                    {s.phase === 'grace' && (
                        <div className="w-full" data-testid="viva-voice-grace">
                            <div className="h-1 rounded-full bg-white/10 overflow-hidden" aria-hidden="true"><div className="vgrace-bar h-full bg-accent" /></div>
                        </div>
                    )}
                    {s.notice && (
                        <p className="text-sm flex items-start gap-2 text-left" role="status" data-testid="viva-voice-notice" data-notice={s.notice}>
                            <i className="bi bi-info-circle text-accent mt-0.5" aria-hidden="true" />{t(`viva.voice.notice.${s.notice}`)}
                        </p>
                    )}
                    {primary && (
                        <button type="button" className={btn('primary', 'lg') + ' w-full sm:w-auto justify-center'} onClick={onPrimary}
                                aria-disabled={primary.busy || undefined} data-testid="viva-voice-primary" data-action={primary.event || 'busy'}>
                            {primary.busy ? <span className="spinner" aria-hidden="true" /> : <i className={`bi ${primary.icon}`} aria-hidden="true" />}
                            {t(primary.label, { seconds: GRACE_SECONDS })}
                        </button>
                    )}
                    <div className="flex flex-wrap justify-center gap-2">
                        {(s.phase === 'speaking' || s.phase === 'listening') && (
                            <button type="button" className={btn('ghost', 'sm')} onClick={() => voice.dispatch({ type: 'PAUSE' })} data-testid="viva-voice-pause">
                                <i className="bi bi-pause-fill" aria-hidden="true" />{t('viva.voice.pause')}
                            </button>
                        )}
                        {s.phase === 'grace' && (
                            <button type="button" className={btn('ghost', 'sm')} onClick={() => voice.dispatch({ type: 'CANCEL' })} data-testid="viva-voice-edit">
                                <i className="bi bi-pencil" aria-hidden="true" />{t('viva.voice.edit')}
                            </button>
                        )}
                        {['speaking', 'listening', 'paused'].includes(s.phase) && (
                            <button type="button" className={btn('subtle', 'sm')} onClick={() => voice.repeat()} data-testid="viva-voice-repeat">
                                <i className="bi bi-arrow-counterclockwise" aria-hidden="true" />{t('viva.voice.repeat')}
                            </button>
                        )}
                        {s.phase !== 'sending' && (
                            <button type="button" className={btn('subtle', 'sm')} onClick={() => voice.setEnabled(false)} data-testid="viva-voice-typing">
                                <i className="bi bi-keyboard" aria-hidden="true" />{t('viva.voice.toTyping')}
                            </button>
                        )}
                    </div>
                    {['speaking', 'listening', 'grace'].includes(s.phase) && <p className="text-xs text-ink-muted">{t('viva.voice.shortcuts')}</p>}
                </div>
            )}
            <p className="sr-only" aria-live="polite" data-testid="viva-voice-live">{announce}</p>
        </section>
    );
}

/**
 * The finished viva's result, read aloud once (with Stop / Read again). `segments` are
 * [{ lines, lang }] spoken in order: the last verdict in the viva's language, the summary in
 * the interface's.
 */
export function SpokenSummary({ segments }) {
    const [parts] = useState(() => (segments || []).map(part => ({ lang: part.lang, lines: (part.lines || []).filter(Boolean) })).filter(part => part.lines.length));
    const [speaking, setSpeaking] = useState(false);
    const cancel = useRef(null);
    const play = useCallback(() => {
        if (cancel.current) cancel.current();
        setSpeaking(true);
        const say = (index) => {
            if (index >= parts.length) { cancel.current = null; setSpeaking(false); return; }
            cancel.current = speakLines(parts[index].lines, parts[index].lang, { onDone: () => say(index + 1) });
        };
        say(0);
    }, [parts]);
    const stop = () => {
        if (cancel.current) cancel.current();
        cancel.current = null;
        setSpeaking(false);
    };
    useEffect(() => {
        play();
        return () => { if (cancel.current) cancel.current(); cancel.current = null; };
    }, [play]);
    if (!parts.length) return null;
    return (
        <section className={`${PANEL} flex flex-col sm:flex-row sm:items-center gap-4`} aria-labelledby="viva-voice-summary-h" data-testid="viva-voice-summary">
            <VoiceOrb state={speaking ? 'speaking' : 'paused'} size="sm" />
            <div className="min-w-0 grow">
                <h2 id="viva-voice-summary-h" className="font-display text-lg font-semibold">{t('viva.voice.summaryTitle')}</h2>
                <p className="text-sm text-ink-muted mt-1 break-words">
                    {parts.map((part, i) => <span key={i} lang={part.lang}>{i ? ' ' : ''}{part.lines.join(' ')}</span>)}
                </p>
            </div>
            {speaking ? (
                <button type="button" className={btn('ghost', 'sm')} onClick={stop} data-testid="viva-voice-summary-stop">
                    <i className="bi bi-stop-fill" aria-hidden="true" />{t('viva.voice.stopReading')}
                </button>
            ) : (
                <button type="button" className={btn('ai', 'sm')} onClick={play}>
                    <i className="bi bi-volume-up" aria-hidden="true" />{t('viva.voice.readAgain')}
                </button>
            )}
        </section>
    );
}
