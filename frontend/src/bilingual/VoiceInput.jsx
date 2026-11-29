/**
 * VoiceInput - speak instead of typing (tutor, teach-back, viva).
 *
 * Press the button to record, press it again to stop (recording also stops
 * by itself at the length limit; a timer, the time left and an input-level
 * meter show while recording). The browser records with getUserMedia +
 * MediaRecorder (Chrome, Chromium, Edge, Firefox, Safari), lib/audio.js
 * turns the recording into 16 kHz mono WAV, and POST /api/ai/transcribe/
 * writes it down with the AI model (Bangla in Bengali script, English terms
 * in Latin script). The transcript is APPENDED to `value` through `onChange`
 * - it is never sent anywhere by this component.
 *
 * When the server has no speech model (offline mode) or transcription
 * fails, the browser's own speech recognition (Web Speech API, where it
 * exists) is tried once instead; otherwise a message asks the student to
 * type. Everything runs on the main thread (strict CSP: no blob: workers).
 *
 * Props:
 *   value          string    current text of the field the transcript is appended to
 *   onChange       (text) => void   receives `value + ' ' + transcript`
 *   disabled       bool      disables starting (a running recording can still be stopped)
 *   language       'auto' | 'en' | 'bn'   spoken-language hint (default 'auto'); the Web
 *                            Speech fallback uses it, or the interface language for 'auto'
 *   maxSeconds     number    recording limit; capped by the server's VOICE_MAX_SECONDS
 *   onTranscript   (text, { source: 'server' | 'browser', duration }) => void
 *                            after a transcript was appended (e.g. focus the field)
 *   onStateChange  (state) => void   'idle' | 'starting' | 'recording' | 'transcribing' |
 *                            'listening' | 'error' (e.g. pause text-to-speech while recording)
 *   variant        'icon' (default: a square button beside an input) |
 *                  'labelled' (the button also shows "Speak", e.g. under a textarea)
 *
 * Renders (as siblings, for a flex row): the timer while recording, the
 * button (data-testid="voice-input", data-state=<state>, aria-pressed while
 * recording/listening) and a polite live region with the status.
 *
 * Exports: VoiceInput (default), VoiceInputButton (the same component, the
 * original name used by Tutor.jsx), voiceInputSupported(), and the helpers the viva's
 * hands-free mode (viva/voiceEngine.js) shares: loadCaps, markOffline, postAudio.
 */
import React, { useEffect, useRef, useState } from 'react';
import { ui } from '../components/ui';
import { API } from '../lib/api';
import { blobToWav, canRecord, levelOf, pickRecorderType, recordingName } from '../lib/audio';
import { fmtNum, getLanguage, t } from '../lib/i18n';

const Recognition = typeof window !== 'undefined' ? (window.SpeechRecognition || window.webkitSpeechRecognition) : null;

const DEFAULT_MAX_SECONDS = 120;
/** Shorter recordings are a slip of the finger, not speech. */
const MIN_SECONDS = 0.6;
/** Give up waiting for a transcript after this long (the server's own deadline is shorter). */
const UPLOAD_TIMEOUT_MS = 100_000;
/** How long the button shows the error state. */
const ERROR_MS = 4000;

const BASE = 'shrink-0 inline-flex items-center justify-center gap-2 rounded-xl border transition disabled:opacity-40';
const IDLE = BASE + ' border-white/10 bg-white/5 text-ink-muted hover:text-ink';
const ACTIVE = BASE + ' border-rose/40 bg-rose/10 text-rose';
const ERROR = BASE + ' border-rose/40 bg-white/5 text-rose';

/** True where voice input can work: recording (all modern browsers) or at least Web Speech. */
export const voiceInputSupported = () => canRecord() || !!Recognition;

// What the server can do (GET /api/ai/transcribe/), fetched once per page load.
let capsPromise = null;
export function loadCaps() {
    if (!capsPromise) {
        capsPromise = API.get('/ai/transcribe/')
            .then(caps => caps || { available: true })
            .catch(() => ({ available: true })); // unknown: try, and fall back if the upload fails
    }
    return capsPromise;
}
export function markOffline() {
    capsPromise = loadCaps().then(caps => ({ ...caps, available: false, reason: 'offline' }));
}

const clock = (seconds) => {
    const s = Math.max(0, Math.floor(seconds));
    return fmtNum(Math.floor(s / 60)) + ':' + fmtNum(s % 60, { minimumIntegerDigits: 2 });
};

const join = (base, addition) => {
    const head = String(base || '').replace(/\s+$/, '');
    return head ? head + ' ' + addition : addition;
};

function micError(error) {
    const name = error && error.name;
    if (name === 'NotAllowedError' || name === 'SecurityError' || name === 'PermissionDeniedError') return t('voice.errors.denied');
    if (name === 'NotFoundError' || name === 'OverconstrainedError' || name === 'DevicesNotFoundError') return t('voice.errors.noMic');
    if (name === 'NotReadableError' || name === 'TrackStartError' || name === 'AbortError') return t('voice.errors.busy');
    return t('voice.errors.failed');
}

export async function postAudio(blob, filename, language, signal) {
    const form = new FormData();
    form.append('audio', blob, filename);
    form.append('language', language);
    const headers = { Accept: 'application/json' };
    if (API.token) headers.Authorization = 'Token ' + API.token;
    const csrf = API.getCsrf();
    if (csrf) headers['X-CSRFToken'] = csrf;
    const res = await fetch(API.base + '/ai/transcribe/', { method: 'POST', headers, credentials: 'include', body: form, signal });
    if (res.status === 401) { API.clearToken(); window.location.hash = '#/login'; }
    const body = await res.json().catch(() => ({}));
    return { ok: res.ok, status: res.status, body: body || {} };
}

function LevelMeter({ level }) {
    return (
        <span className="flex items-end gap-0.5 h-4" aria-hidden="true">
            {[1.8, 1.4, 1.1, 0.8].map((gain, i) => (
                <span key={i} className="w-1 rounded-full bg-rose transition-[height] duration-100"
                      style={{ height: `${4 + Math.round(12 * Math.min(1, level * gain))}px` }} />
            ))}
        </span>
    );
}

export function VoiceInput({
    value, onChange, disabled = false, language = 'auto', maxSeconds, onTranscript, onStateChange,
    variant = 'icon', className = '',
}) {
    const [state, setStateValue] = useState('idle');
    const [elapsed, setElapsed] = useState(0);
    const [level, setLevel] = useState(0);
    const [limit, setLimit] = useState(maxSeconds || DEFAULT_MAX_SECONDS);
    const [status, setStatus] = useState('');
    const [errorText, setErrorText] = useState('');

    // Latest props for callbacks that outlive a render (recorder events, uploads).
    const props = useRef({});
    props.current = { value, onChange, onTranscript, onStateChange, language };
    const limitRef = useRef(limit);
    limitRef.current = limit;
    const session = useRef(null);
    const mounted = useRef(true);
    const errorTimer = useRef(null);

    const setState = (next) => {
        setStateValue(next);
        if (props.current.onStateChange) props.current.onStateChange(next);
    };

    // Errors are announced by the toast (a live region); the button keeps them as its tooltip.
    const fail = (message) => {
        setStatus('');
        setErrorText(message);
        ui.toast(message, 'error');
        setState('error');
        clearTimeout(errorTimer.current);
        errorTimer.current = setTimeout(() => { if (mounted.current) setState('idle'); }, ERROR_MS);
    };

    useEffect(() => {
        let live = true;
        loadCaps().then(caps => {
            if (!live) return;
            const server = Number(caps.max_seconds) || DEFAULT_MAX_SECONDS;
            setLimit(Math.min(maxSeconds || server, server));
        });
        return () => { live = false; };
    }, [maxSeconds]);

    useEffect(() => {
        mounted.current = true;
        return () => {
            mounted.current = false;
            clearTimeout(errorTimer.current);
            const s = session.current;
            session.current = null;
            if (!s) return;
            s.cancelled = true;
            clearInterval(s.timer);
            try { if (s.recorder && s.recorder.state !== 'inactive') s.recorder.stop(); } catch (e) { /* already stopped */ }
            if (s.stream) s.stream.getTracks().forEach(track => track.stop());
            if (s.ctx && s.ctx.state !== 'closed') s.ctx.close().catch(() => {});
            if (s.controller) s.controller.abort();
            if (s.recognition) s.recognition.abort();
        };
    }, []);

    if (!voiceInputSupported()) return null;

    const appended = (text, source, duration) => {
        props.current.onChange(join(props.current.value, text));
        setState('idle');
        setStatus(t('voice.added'));
        if (props.current.onTranscript) props.current.onTranscript(text, { source, duration });
    };

    // Web Speech: the browser's own recognition (offline mode, or after a server failure).
    const listen = () => {
        let rec;
        try { rec = new Recognition(); } catch (e) { fail(t('voice.errors.failed')); return; }
        const { language: lang } = props.current;
        rec.lang = lang === 'bn' || (lang !== 'en' && getLanguage() === 'bn') ? 'bn-BD' : 'en-US';
        rec.interimResults = true;
        rec.continuous = false;
        rec.maxAlternatives = 1;
        const base = props.current.value;
        let spoken = '';
        let failed = false;
        rec.onresult = (event) => {
            spoken = '';
            for (let i = 0; i < event.results.length; i += 1) spoken += event.results[i][0].transcript;
            spoken = spoken.trim();
            props.current.onChange(spoken ? join(base, spoken) : String(base || ''));
        };
        rec.onerror = (event) => {
            if (event.error === 'aborted') return;
            failed = true;
            if (event.error === 'not-allowed' || event.error === 'service-not-allowed') fail(t('voice.errors.denied'));
            else if (event.error === 'no-speech') fail(t('voice.errors.noSpeech'));
            else if (event.error === 'audio-capture') fail(t('voice.errors.noMic'));
            else fail(t('voice.errors.browserFailed'));
        };
        rec.onend = () => {
            session.current = null;
            if (!mounted.current || failed) return;
            setState('idle');
            if (spoken) {
                setStatus(t('voice.added'));
                if (props.current.onTranscript) props.current.onTranscript(spoken, { source: 'browser' });
            } else {
                setStatus('');
            }
        };
        session.current = { recognition: rec };
        try {
            rec.start();
            setState('listening');
            setStatus(t('voice.listening'));
        } catch (e) {
            session.current = null;
            fail(t('voice.errors.failed'));
        }
    };

    const handleResult = (res) => {
        if (res.ok) {
            const text = String(res.body.text || '').trim();
            if (!text) { fail(t('voice.errors.noSpeech')); return; }
            appended(text, 'server', res.body.duration);
            return;
        }
        const error = res.body.error || {};
        if (res.status === 0 || res.status >= 500) {
            if (error.reason === 'offline') markOffline();
            if (Recognition) {
                setState('idle');
                ui.toast(t('voice.fallback'), 'info');
                listen();
                return;
            }
            fail(t(error.reason === 'offline' ? 'voice.errors.offline' : 'voice.errors.unavailable'));
            return;
        }
        if (res.status === 429) fail(t('voice.errors.limited'));
        else if (error.code === 'audio_too_long' || res.status === 413) fail(t('voice.errors.tooLong', { max: clock(limitRef.current) }));
        else if (error.code === 'audio_too_short') fail(t('voice.errors.tooShort'));
        else fail(t('voice.errors.failed'));
    };

    const finish = async (s) => {
        clearInterval(s.timer);
        s.stream.getTracks().forEach(track => track.stop());
        const closeContext = () => { if (s.ctx && s.ctx.state !== 'closed') s.ctx.close().catch(() => {}); };
        if (s.cancelled || !mounted.current) { closeContext(); return; }
        if (!s.seconds) s.seconds = (performance.now() - s.startedAt) / 1000; // stopped by the browser
        setLevel(0);
        if (s.seconds < MIN_SECONDS) { closeContext(); session.current = null; fail(t('voice.errors.tooShort')); return; }
        setState('transcribing');
        setStatus(t('voice.transcribing'));
        const recording = new Blob(s.chunks, { type: s.mimeType || (s.chunks[0] && s.chunks[0].type) || 'audio/webm' });
        let upload = recording;
        let filename = recordingName(recording.type);
        if (s.ctx) {
            try {
                const { blob } = await blobToWav(recording, s.ctx, { maxSeconds: limitRef.current });
                upload = blob;
                filename = 'speech.wav';
            } catch (e) {
                // Could not decode here: the server accepts the recording as it is.
            }
        }
        closeContext();
        if (s.cancelled || !mounted.current) return;
        s.controller = new AbortController();
        const timeout = setTimeout(() => s.controller.abort(), UPLOAD_TIMEOUT_MS);
        let res;
        try {
            res = await postAudio(upload, filename, props.current.language, s.controller.signal);
        } catch (e) {
            res = { ok: false, status: 0, body: {} };
        } finally {
            clearTimeout(timeout);
        }
        if (s.cancelled || !mounted.current) return;
        session.current = null;
        handleResult(res);
    };

    const stop = () => {
        const s = session.current;
        if (!s || !s.recorder || s.recorder.state === 'inactive') return;
        clearInterval(s.timer);
        s.seconds = (performance.now() - s.startedAt) / 1000;
        try { s.recorder.stop(); } catch (e) { finish(s); }
    };

    const record = async () => {
        // The audio context is made inside the click, where browsers allow it to start.
        const Context = window.AudioContext || window.webkitAudioContext;
        let ctx = null;
        try { ctx = Context ? new Context() : null; } catch (e) { ctx = null; }
        const dropContext = () => { if (ctx) ctx.close().catch(() => {}); };
        clearTimeout(errorTimer.current);
        setStatus('');
        setState('starting');
        const caps = await loadCaps();
        if (!mounted.current) { dropContext(); return; }
        if (!canRecord() || caps.available === false) {
            dropContext();
            if (Recognition) { listen(); return; }
            fail(t('voice.errors.offline'));
            return;
        }
        let stream;
        try {
            stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true } });
        } catch (e) {
            dropContext();
            if (mounted.current) fail(micError(e));
            return;
        }
        if (!mounted.current) { stream.getTracks().forEach(track => track.stop()); dropContext(); return; }
        const mimeType = pickRecorderType();
        let recorder;
        try {
            recorder = new window.MediaRecorder(stream, mimeType ? { mimeType } : undefined);
        } catch (e) {
            stream.getTracks().forEach(track => track.stop());
            dropContext();
            fail(t('voice.errors.failed'));
            return;
        }
        let analyser = null;
        let samples = null;
        if (ctx) {
            try {
                if (ctx.state === 'suspended') ctx.resume().catch(() => {});
                analyser = ctx.createAnalyser();
                analyser.fftSize = 512;
                ctx.createMediaStreamSource(stream).connect(analyser);
                samples = new Uint8Array(analyser.fftSize);
            } catch (e) {
                analyser = null; // the level meter is optional
            }
        }
        const s = { stream, recorder, ctx, chunks: [], startedAt: performance.now(), seconds: 0, cancelled: false, mimeType: recorder.mimeType || mimeType };
        session.current = s;
        recorder.ondataavailable = (event) => { if (event.data && event.data.size) s.chunks.push(event.data); };
        recorder.onstop = () => finish(s);
        recorder.onerror = () => {
            s.cancelled = true;
            finish(s);
            session.current = null;
            if (mounted.current) fail(t('voice.errors.failed'));
        };
        s.timer = setInterval(() => {
            const seconds = (performance.now() - s.startedAt) / 1000;
            setElapsed(seconds);
            if (analyser) { analyser.getByteTimeDomainData(samples); setLevel(levelOf(samples)); }
            if (seconds >= limitRef.current) stop();
        }, 100);
        setElapsed(0);
        setLevel(0);
        recorder.start(1000);
        setState('recording');
        setStatus(t('voice.recording', { max: clock(limitRef.current) }));
    };

    const onClick = () => {
        if (state === 'recording') stop();
        else if (state === 'listening') { if (session.current && session.current.recognition) session.current.recognition.stop(); }
        else if (state === 'idle' || state === 'error') record();
    };

    const recording = state === 'recording';
    const active = recording || state === 'listening';
    const busy = state === 'starting' || state === 'transcribing';
    const remaining = Math.max(0, limit - elapsed);
    const title = recording ? t('voice.stopHint')
        : state === 'listening' ? t('voice.listening')
        : state === 'transcribing' ? t('voice.transcribing')
        : state === 'error' ? errorText
        : t('voice.hint');
    const icon = recording ? 'bi bi-stop-fill' : state === 'listening' ? 'bi bi-mic-fill' : state === 'error' ? 'bi bi-mic-mute' : 'bi bi-mic';
    const labelled = variant === 'labelled';

    return (
        <>
            {recording && (
                <span role="timer" aria-label={t('voice.timer', { elapsed: clock(elapsed), max: clock(limit) })}
                      className={'shrink-0 relative inline-flex items-center gap-2 px-2.5 rounded-xl border border-rose/40 bg-rose/10 text-rose text-sm tabular-nums overflow-hidden' + (className ? ' self-stretch' : '')}
                      data-testid="voice-timer">
                    <span aria-hidden="true">{remaining <= 10 ? t('voice.left', { time: clock(remaining) }) : clock(elapsed)}</span>
                    <LevelMeter level={level} />
                    <span className="absolute left-0 bottom-0 h-0.5 bg-rose" aria-hidden="true"
                          style={{ width: `${Math.min(100, (elapsed / limit) * 100)}%` }} />
                </span>
            )}
            <button type="button" onClick={onClick} disabled={busy || (disabled && !active)} aria-pressed={active}
                    aria-label={labelled ? undefined : t('voice.button')} aria-busy={busy || undefined} title={title}
                    className={(active ? ACTIVE : state === 'error' ? ERROR : IDLE) + (labelled ? ' px-3.5 py-2 text-sm' : className ? '' : ' w-12') + (className ? ' ' + className : '')}
                    data-testid="voice-input" data-state={state}>
                {busy ? <span className="spinner" aria-hidden="true" /> : <i className={icon} aria-hidden="true" />}
                {labelled && <span>{t('voice.label')}</span>}
            </button>
            <span className="sr-only" role="status" aria-live="polite">{status}</span>
        </>
    );
}

export const VoiceInputButton = VoiceInput;
export default VoiceInput;
