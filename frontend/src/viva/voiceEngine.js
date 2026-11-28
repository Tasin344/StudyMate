// Browser side of the hands-free viva (the state machine is voiceLoop.js):
//   speakLines(lines, lang, { onDone })     the examiner's voice, sentence by sentence
//   createListener({ engine, lang, ... })   the student's microphone, reported as loop events
//   pickEngine()                            'speech' | 'recorder' | null
// Every callback is asynchronous and fires at most once per run, and nothing reports
// after it was stopped (except Web Speech's late final result, which the loop wants).
import { blobToWav, canRecord, levelOf, pickRecorderType, recordingName } from '../lib/audio';
import { loadCaps, markOffline, postAudio } from '../bilingual/VoiceInput';
import { splitSentences, vadStep } from './voiceLoop';
import { isMuted, speechSupported, voiceFor, voicesReady } from './speech';

const PREF_KEY = 'sm_viva_voice';
const MIC = { audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true } };
const RECOGNITION_ERRORS = {
    'not-allowed': 'denied', 'service-not-allowed': 'denied', 'audio-capture': 'noMic',
    network: 'unavailable', 'language-not-supported': 'unavailable',
};

const Recognition = () => (typeof window !== 'undefined' && (window.SpeechRecognition || window.webkitSpeechRecognition)) || null;
const later = (fn) => setTimeout(fn, 0);

/** Web Speech recognition where it exists (live transcript), else record + transcribe on the server. */
export function pickEngine() {
    if (Recognition()) return 'speech';
    if (canRecord()) return 'recorder';
    return null;
}
export const conversationSupported = () => pickEngine() !== null;

export function voicePreferred() {
    try { return window.localStorage.getItem(PREF_KEY) === '1'; } catch { return false; }
}
export function setVoicePreferred(on) {
    try { window.localStorage.setItem(PREF_KEY, on ? '1' : '0'); } catch { /* private mode: not remembered */ }
}

/** True once the page has had a user gesture (speech and audio may start without another tap). */
export function hadUserGesture() {
    const activation = typeof navigator !== 'undefined' && navigator.userActivation;
    return Boolean(activation && activation.hasBeenActive);
}

/**
 * Speak `lines` in `lang` one short sentence at a time (Chrome cuts long utterances off after
 * ~15 s and sometimes never fires onend, so each sentence also has a watchdog).
 * onDone(result): 'spoken' | 'muted' | 'no-voice' | 'unsupported' | 'blocked' (no user gesture yet).
 * Returns cancel(); a cancelled run never calls onDone.
 */
export function speakLines(lines, lang, { onDone } = {}) {
    let over = false;
    let watchdog = null;
    const engine = speechSupported() ? window.speechSynthesis : null;
    const finish = (result) => { if (over) return; over = true; clearTimeout(watchdog); if (onDone) onDone(result); };
    const cancel = () => {
        if (over) return;
        over = true;
        clearTimeout(watchdog);
        try { if (engine) engine.cancel(); } catch { /* nothing to cancel */ }
    };
    const sentences = (lines || []).flatMap(line => splitSentences(line));
    if (!engine) { later(() => finish('unsupported')); return cancel; }
    if (isMuted()) { later(() => finish('muted')); return cancel; }
    if (!sentences.length) { later(() => finish('spoken')); return cancel; }
    voicesReady().then(() => {
        if (over) return;
        const voice = voiceFor(lang);
        if (!voice && lang === 'bn') { finish('no-voice'); return; } // an English voice cannot read Bangla
        let index = 0;
        const next = () => {
            if (over) return;
            if (index >= sentences.length) { finish('spoken'); return; }
            const text = sentences[index];
            index += 1;
            let settled = false;
            const advance = () => { if (settled || over) return; settled = true; clearTimeout(watchdog); next(); };
            const utterance = new window.SpeechSynthesisUtterance(text);
            utterance.lang = voice ? voice.lang : (lang === 'bn' ? 'bn-BD' : 'en-GB');
            if (voice) utterance.voice = voice;
            utterance.rate = 0.95;
            utterance.onend = advance;
            utterance.onerror = (event) => {
                if (settled || over) return;
                if (event && event.error === 'not-allowed') { settled = true; finish('blocked'); return; }
                advance();
            };
            watchdog = setTimeout(() => {
                if (settled || over) return;
                settled = true;
                try { engine.cancel(); } catch { /* already quiet */ }
                next();
            }, 3000 + text.length * 120);
            try { engine.speak(utterance); } catch { advance(); }
        };
        // Chrome drops a speak() that follows cancel() too closely.
        if (engine.speaking || engine.pending) {
            try { engine.cancel(); } catch { /* fine */ }
            setTimeout(next, 80);
        } else {
            next();
        }
    });
    return cancel;
}

function micReason(error) {
    const name = error && error.name;
    if (name === 'NotAllowedError' || name === 'SecurityError' || name === 'PermissionDeniedError') return 'denied';
    if (name === 'NotFoundError' || name === 'OverconstrainedError' || name === 'DevicesNotFoundError') return 'noMic';
    return 'failed';
}

/** Feed analyser levels (0..1, every 100 ms) to onFrame; returns a stop function or null. */
function startMeter(stream, ctx, onFrame) {
    if (!ctx || !stream) return null;
    try {
        if (ctx.state === 'suspended') ctx.resume().catch(() => {});
        const analyser = ctx.createAnalyser();
        analyser.fftSize = 512;
        const source = ctx.createMediaStreamSource(stream);
        source.connect(analyser);
        const samples = new Uint8Array(analyser.fftSize);
        const id = setInterval(() => { analyser.getByteTimeDomainData(samples); onFrame(levelOf(samples), performance.now()); }, 100);
        return () => { clearInterval(id); try { source.disconnect(); } catch { /* gone */ } };
    } catch {
        return null; // the level is decoration
    }
}
const stopTracks = (stream) => { if (stream) stream.getTracks().forEach(track => track.stop()); };

// Web Speech: live interim results; the loop times the silence from them.
function speechListener({ lang, getContext, onEvent, onLevel }) {
    let rec = null;
    let stopped = true;
    let meter = null;
    let meterStream = null;
    const closeMeter = () => {
        if (meter) meter();
        meter = null;
        stopTracks(meterStream);
        meterStream = null;
        onLevel(0);
    };
    const openMeter = () => {
        // A second capture beside recognition is fine on desktop; Android's recogniser wants the mic alone.
        if (meterStream || !navigator.mediaDevices || !navigator.mediaDevices.getUserMedia || /Android/i.test(navigator.userAgent || '')) return;
        navigator.mediaDevices.getUserMedia(MIC).then((stream) => {
            if (stopped || meterStream) { stopTracks(stream); return; }
            meterStream = stream;
            meter = startMeter(stream, getContext(), level => onLevel(level));
        }).catch(() => { /* recognition reports a blocked microphone itself */ });
    };
    return {
        start() {
            const Rec = Recognition();
            let mine;
            try { mine = new Rec(); } catch { later(() => onEvent({ type: 'FAIL', reason: 'failed' })); return; }
            if (rec) { try { rec.abort(); } catch { /* ended */ } }
            rec = mine;
            stopped = false;
            mine.lang = lang === 'bn' ? 'bn-BD' : 'en-US';
            mine.continuous = true;
            mine.interimResults = true;
            mine.maxAlternatives = 1;
            let opened = false;
            const open = () => { if (rec === mine && !stopped && !opened) { opened = true; onEvent({ type: 'LISTEN_OPEN' }); } };
            mine.onstart = open;
            mine.onaudiostart = open;
            mine.onresult = (event) => {
                if (rec !== mine) return; // a replaced session
                let text = '';
                for (let i = 0; i < event.results.length; i += 1) text += ` ${event.results[i][0].transcript}`;
                onEvent({ type: 'TRANSCRIPT', text });
            };
            mine.onerror = (event) => {
                if (rec !== mine || stopped) return;
                const reason = RECOGNITION_ERRORS[event && event.error];
                if (reason) onEvent({ type: 'FAIL', reason });
                // 'no-speech' / 'aborted': the session ends and onend asks the loop to restart it.
            };
            mine.onend = () => { if (rec === mine && !stopped) onEvent({ type: 'ENGINE_END' }); };
            try { mine.start(); } catch { later(() => onEvent({ type: 'FAIL', reason: 'failed' })); return; }
            openMeter();
        },
        stop() {
            // stop(), not abort(): the final result of what was said still arrives.
            stopped = true;
            closeMeter();
            if (rec) { try { rec.stop(); } catch { /* ended */ } }
        },
        destroy() {
            stopped = true;
            closeMeter();
            const old = rec;
            rec = null;
            if (old) { try { old.abort(); } catch { /* ended */ } }
        },
    };
}

// No Web Speech (Firefox): record, watch the level for speech/silence, then /api/ai/transcribe/.
function recorderListener({ lang, getContext, onEvent, onLevel }) {
    let live = null;      // the recording session
    let uploading = null; // a stopped session being transcribed
    const drop = (session) => {
        if (!session) return;
        session.cancelled = true;
        if (session.meter) session.meter();
        try { if (session.recorder && session.recorder.state !== 'inactive') session.recorder.stop(); } catch { /* stopped */ }
        stopTracks(session.stream);
        if (session.controller) session.controller.abort();
    };
    const upload = async (session) => {
        stopTracks(session.stream);
        if (session.cancelled) return;
        const recording = new Blob(session.chunks, { type: session.mimeType || (session.chunks[0] && session.chunks[0].type) || 'audio/webm' });
        let body = recording;
        let name = recordingName(recording.type);
        const ctx = getContext();
        if (ctx) {
            try { body = (await blobToWav(recording, ctx, { maxSeconds: session.maxSeconds })).blob; name = 'speech.wav'; } catch { /* the server takes the original */ }
        }
        if (session.cancelled) return;
        session.controller = new AbortController();
        let res;
        try { res = await postAudio(body, name, lang, session.controller.signal); } catch { res = { ok: false, status: 0, body: {} }; }
        if (session.cancelled) return;
        uploading = null;
        if (res.ok) { onEvent({ type: 'TRANSCRIBED', text: String(res.body.text || '').trim() }); return; }
        const error = res.body.error || {};
        if (res.status === 0 || res.status >= 500) {
            if (error.reason === 'offline') markOffline();
            onEvent({ type: 'FAIL', reason: 'unavailable' });
        } else if (res.status === 429) {
            onEvent({ type: 'FAIL', reason: 'limited' });
        } else if (error.code === 'audio_too_short') {
            onEvent({ type: 'TRANSCRIBED', text: '' });
        } else {
            onEvent({ type: 'FAIL', reason: 'failed' });
        }
    };
    return {
        start() {
            drop(live);
            const session = { cancelled: false, chunks: [], maxSeconds: 120 };
            live = session;
            (async () => {
                const caps = await loadCaps();
                if (session.cancelled) return;
                if (caps.available === false) { onEvent({ type: 'FAIL', reason: 'unavailable' }); return; }
                session.maxSeconds = Number(caps.max_seconds) || 120;
                let stream;
                try { stream = await navigator.mediaDevices.getUserMedia(MIC); } catch (e) {
                    if (!session.cancelled) onEvent({ type: 'FAIL', reason: micReason(e) });
                    return;
                }
                if (session.cancelled) { stopTracks(stream); return; }
                session.stream = stream;
                const mimeType = pickRecorderType();
                try { session.recorder = new window.MediaRecorder(stream, mimeType ? { mimeType } : undefined); } catch {
                    drop(session);
                    onEvent({ type: 'FAIL', reason: 'failed' });
                    return;
                }
                session.mimeType = session.recorder.mimeType || mimeType;
                session.recorder.ondataavailable = (event) => { if (event.data && event.data.size) session.chunks.push(event.data); };
                session.recorder.onstop = () => { if (session.onStopped) session.onStopped(); };
                let vad = null;
                session.meter = startMeter(stream, getContext(), (level, now) => {
                    if (session.cancelled || live !== session) return;
                    onLevel(level);
                    const r = vadStep(vad, level, now);
                    vad = r.vad;
                    if (r.emit) onEvent({ type: 'VOICE' });
                });
                session.recorder.start(1000);
                onEvent({ type: 'LISTEN_OPEN' });
            })();
        },
        stop({ transcribe = false } = {}) {
            const session = live;
            live = null;
            onLevel(0);
            if (!transcribe || !session || !session.recorder) {
                drop(session);
                drop(uploading); // e.g. Switch to typing while the answer was being written down
                uploading = null;
                return;
            }
            if (session.meter) session.meter();
            uploading = session;
            session.onStopped = () => { upload(session); };
            try { session.recorder.stop(); } catch { upload(session); }
        },
        destroy() {
            drop(live);
            drop(uploading);
            live = null;
            uploading = null;
        },
    };
}

/** onEvent receives voiceLoop events; onLevel(0..1) the microphone level for the orb. */
export function createListener({ engine, lang, getContext = () => null, onEvent, onLevel = () => {} }) {
    const make = engine === 'recorder' ? recorderListener : speechListener;
    return make({ lang, getContext, onEvent, onLevel });
}
