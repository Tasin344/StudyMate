// Hands-free viva ("voice conversation"): the pure state machine behind the voice orb.
//
//   transition(state, event) -> { state, effects }
//
// No timers, DOM, audio or network in here: VoiceConversation.jsx runs the effects
// (speak, listen, submit, timers) and feeds what happened back in as events, so every
// path - including errors and timeouts - is checked by scripts/check-voiceloop.mjs.
//
// The loop: idle --START--> speaking --SPEECH_END--> listening --(2.5 s of silence after
// speech | DONE | 2 min)--> [transcribing (recorder path)] --> grace ("sending in 2 s, tap to
// edit") --> sending --SUBMIT_OK--> speaking (verdict + hint/follow-up + next question) ...
// until SUBMIT_OK says the viva is finished. Every waiting phase arms a timer, so the
// loop can always move on (or fall back to typing) and never hangs.
//
// Phases: off (typing) | idle (needs a tap to start) | speaking | listening | transcribing |
//         grace | sending | editing (Edit was tapped: the text is in the answer box) |
//         paused | finished
// Engines: 'speech' (Web Speech recognition: live transcript, silence from result timing) |
//          'recorder' (MediaRecorder + AnalyserNode voice-activity check + /api/ai/transcribe/)

export const TIMING = Object.freeze({
    silenceMs: 2500,       // the answer ends after this much silence once speech has started
    graceMs: 2000,         // "Sending in 2 s - tap to edit"
    maxListenMs: 120000,   // longest answer
    noSpeechMs: 15000,     // nothing heard at all -> pause and say so
    micStartMs: 10000,     // the microphone must open within this
    transcribeMs: 45000,   // recorder path: waiting for /api/ai/transcribe/
    sendMs: 90000,         // waiting for the examiner's judgement
    maxRestarts: 6,        // Web Speech sessions that end by themselves before we give up
});

export const PHASES = Object.freeze(['off', 'idle', 'speaking', 'listening', 'transcribing', 'grace',
    'sending', 'editing', 'paused', 'finished']);

/** Notices the UI shows (viva.voice.notice.<name>). Failures that end in typing mode. */
export const FAIL_REASONS = Object.freeze(['denied', 'noMic', 'unavailable', 'limited', 'failed']);

export function joinText(a, b) {
    const head = String(a || '').replace(/\s+/g, ' ').trim();
    const tail = String(b || '').replace(/\s+/g, ' ').trim();
    return head && tail ? `${head} ${tail}` : head || tail;
}

/** The answer heard so far: committed segments + the live one. */
export const answerText = (state) => joinText(state.base, state.interim);

export function initialState({ enabled = false, engine = 'speech' } = {}) {
    return {
        phase: enabled ? 'idle' : 'off',
        engine,               // 'speech' | 'recorder'
        base: '',             // committed text (earlier segments, transcriptions, edited text)
        interim: '',          // the running Web Speech segment
        heard: false,         // speech has started in this listening phase
        open: false,          // the microphone is open
        armed: false,         // noSpeech/max timers are running for this listening phase
        restarts: 0,          // Web Speech sessions restarted in this listening phase
        lines: [],            // what is (or was last) being spoken
        resume: null,         // paused: 'speak' | 'listen'
        notice: null,         // a viva.voice.notice.* key to show
        noVoice: false,       // no voice for the session language (said once, then text only)
    };
}

/** The orb's look for a phase. */
export function orbState(phase) {
    if (phase === 'speaking') return 'speaking';
    if (phase === 'listening' || phase === 'grace') return 'listening';
    if (phase === 'transcribing' || phase === 'sending') return 'thinking';
    return 'paused';
}

/** A generous overall guard for speaking `lines` (each sentence also has its own watchdog). */
export function speechBudget(lines) {
    const chars = (lines || []).reduce((n, line) => n + String(line || '').length, 0);
    return Math.min(180000, 6000 + chars * 110);
}

/**
 * Split text into short sentences for speechSynthesis (Chrome stops long utterances after
 * ~15 s). Ends on . ! ? and the Bangla danda; pieces over `maxChars` are cut at a comma,
 * semicolon or colon, else at a space.
 */
export function splitSentences(text, maxChars = 160) {
    const clean = String(text || '').replace(/\s+/g, ' ').trim();
    if (!clean) return [];
    const out = [];
    for (const raw of clean.replace(/([.!?\u0964]+["')\]]*)\s+/g, '$1\u0000').split('\u0000')) {
        let piece = raw.trim();
        while (piece.length > maxChars) {
            const head = piece.slice(0, maxChars);
            let cut = Math.max(head.lastIndexOf(', '), head.lastIndexOf('; '), head.lastIndexOf(': '));
            cut = cut > maxChars / 3 ? cut + 1 : head.lastIndexOf(' ');
            if (cut <= 0) cut = maxChars;
            out.push(piece.slice(0, cut).trim());
            piece = piece.slice(cut).trim();
        }
        if (piece) out.push(piece);
    }
    return out;
}

/** The first sentence of the examiner's reaction (two when the first is very short). */
export function shortVerdict(reaction, maxChars = 220) {
    const sentences = splitSentences(reaction, 1000);
    if (!sentences.length) return '';
    let out = sentences[0];
    if (out.length < 30 && sentences[1] && out.length + 1 + sentences[1].length <= maxChars) out += ` ${sentences[1]}`;
    return out.length > maxChars ? `${out.slice(0, maxChars).replace(/\s+\S*$/, '')}…` : out;
}

/**
 * What the examiner says to ask `turn` (hint first, then the question). `tr` is i18n's t, or
 * null when the interface speaks another language than the viva (then only the server's texts,
 * which are in the viva's language, are spoken).
 */
export function questionLines(turn, tr) {
    if (!turn) return [];
    const intro = !tr ? '' : turn.kind === 'probe' ? tr('viva.voice.followUp')
        : turn.kind === 'retry' ? '' : tr('viva.voice.questionN', { n: turn.number });
    return [turn.hint, intro, turn.question].map(s => String(s || '').trim()).filter(Boolean);
}

/** After an answer: a short verdict + the hint or follow-up + the next question. */
export function feedbackLines({ turn, next } = {}, tr) {
    const verdict = shortVerdict(turn && turn.reaction) || (tr && turn && turn.band ? tr(`viva.voice.verdict.${turn.band}`) : '');
    return [verdict, ...questionLines(next, tr)].filter(Boolean);
}

/** The finished viva, read aloud: the overall result + the top thing to revise. */
export function summaryLines(scorecard, tr) {
    if (!scorecard) return [];
    const top = (scorecard.revise || [])[0];
    return [
        scorecard.score == null ? tr('viva.voice.summaryNoScore') : tr('viva.voice.summary', { score: scorecard.score, grade: scorecard.grade || '' }),
        top ? tr('viva.voice.reviseTop', { name: top.name }) : tr('viva.voice.reviseNone'),
    ];
}

// ---------------------------------------------------------------------------
// Voice-activity check for the recorder path (levels from lib/audio levelOf, 0..1).
// ---------------------------------------------------------------------------
export const VAD = Object.freeze({ minLevel: 0.06, ratio: 2.5, floorStart: 0.02, floorMax: 0.3, rise: 0.05, emitMs: 250 });

/**
 * One analyser frame. The noise floor drops at once to quieter frames and rises slowly on
 * non-speech frames; a frame is speech when it is well above the floor. Returns the new
 * detector state and whether to emit a VOICE event (at most every `emitMs`).
 */
export function vadStep(vad, level, now, opts = VAD) {
    const v = vad || { floor: opts.floorStart, voiced: false, lastVoiceAt: null, lastEmitAt: null };
    const value = Math.max(0, Number(level) || 0);
    const threshold = Math.max(opts.minLevel, v.floor * opts.ratio);
    const voiced = value >= threshold;
    let floor = v.floor;
    if (value < floor) floor = value;
    else if (!voiced) floor = Math.min(opts.floorMax, floor + (value - floor) * opts.rise);
    const emit = voiced && (v.lastEmitAt == null || now - v.lastEmitAt >= opts.emitMs);
    return {
        vad: { floor, voiced, lastVoiceAt: voiced ? now : v.lastVoiceAt, lastEmitAt: emit ? now : v.lastEmitAt },
        emit,
    };
}

// ---------------------------------------------------------------------------
// Transitions
// ---------------------------------------------------------------------------
const timer = (name, ms) => ({ type: 'timer', name, ms });
const clearTimer = (name) => ({ type: 'clearTimer', name });
const STOP_SPEECH = { type: 'stopSpeech' };
const STOP_LISTEN = { type: 'stopListen' };
const done = (state, effects = []) => ({ state, effects });

function speaking(s, lines) {
    const spoken = (lines || []).filter(Boolean);
    return done({ ...s, phase: 'speaking', lines: spoken, open: false, heard: false, interim: '', resume: null },
        [STOP_LISTEN, { type: 'speak', lines: spoken }, timer('speech', speechBudget(spoken))]);
}

function listening(s, T, extra = {}) {
    return done({ ...s, phase: 'listening', interim: '', heard: false, open: false, armed: false, restarts: 0, resume: null, ...extra },
        [{ type: 'listen' }, timer('micStart', T.micStartMs)]);
}

function paused(s, resume, notice = null, effects = [STOP_SPEECH, STOP_LISTEN]) {
    return done({ ...s, phase: 'paused', resume, notice, base: answerText(s), interim: '', open: false }, effects);
}

function toTyping(s, notice = null) {
    const text = answerText(s);
    return done({ ...s, phase: 'off', base: '', interim: '', heard: false, open: false, armed: false, restarts: 0, resume: null, notice },
        [STOP_SPEECH, STOP_LISTEN, { type: 'toTyping', text }]);
}

function grace(s, T, effects = []) {
    return done({ ...s, phase: 'grace', open: false, notice: null }, [...effects, timer('grace', T.graceMs)]);
}

function sending(s, text, T) {
    return done({ ...s, phase: 'sending', base: text, interim: '', notice: null },
        [STOP_LISTEN, { type: 'submit', text }, timer('send', T.sendMs)]);
}

function editing(s, notice = null, effects = []) {
    const text = answerText(s);
    return done({ ...s, phase: 'editing', base: text, interim: '', open: false, notice }, [...effects, { type: 'toTyping', text }]);
}

/** The student has finished an answer (silence, Done, or the time limit). */
function endAnswer(s, T) {
    if (s.engine === 'recorder') {
        if (!s.open) return paused(s, 'listen', 'noSpeech');
        return done({ ...s, phase: 'transcribing', open: false }, [{ type: 'stopListen', transcribe: true }, timer('transcribe', T.transcribeMs)]);
    }
    if (!answerText(s)) return paused(s, 'listen', 'noSpeech');
    return grace(s, T, [STOP_LISTEN]);
}

function step(s, e, T) {
    // Anywhere: End viva / leaving the page.
    if (e.type === 'STOP') {
        if (s.phase === 'finished') return null;
        return done({ ...s, phase: 'finished' }, [STOP_SPEECH, STOP_LISTEN, { type: 'abortSubmit' }]);
    }
    if (e.type === 'TO_TYPING') {
        if (s.phase === 'off' || s.phase === 'finished' || s.phase === 'sending') return null;
        return toTyping(s);
    }
    if (e.type === 'FAIL') {
        if (!['listening', 'transcribing', 'grace'].includes(s.phase)) return null;
        return toTyping(s, FAIL_REASONS.includes(e.reason) ? e.reason : 'failed');
    }

    switch (s.phase) {
    case 'off':
    case 'idle':
        if (e.type === 'START') return speaking({ ...s, notice: null, base: '', interim: '' }, e.lines);
        return null;

    case 'speaking':
        if (e.type === 'SPEECH_END') {
            if (e.blocked) return done({ ...s, phase: 'idle', notice: 'blocked' }, [STOP_SPEECH]);
            const first = e.noVoice && !s.noVoice;
            const next = listening({ ...s, noVoice: s.noVoice || Boolean(e.noVoice) }, T);
            if (first) next.effects.push({ type: 'announce', notice: 'noVoice' });
            return next;
        }
        if ((e.type === 'TIMEOUT' && e.name === 'speech') || e.type === 'DONE') {
            // The speech engine never said it finished (or the student skipped): listen anyway.
            const next = listening(s, T);
            next.effects.unshift(STOP_SPEECH);
            return next;
        }
        if (e.type === 'PAUSE') return paused(s, 'speak', null, [STOP_SPEECH]);
        if (e.type === 'REPEAT') { const next = speaking(s, e.lines); next.effects.unshift(STOP_SPEECH); return next; }
        return null;

    case 'listening':
        if (e.type === 'LISTEN_OPEN') {
            if (s.armed) return done({ ...s, open: true }, [clearTimer('micStart')]);
            return done({ ...s, open: true, armed: true }, [clearTimer('micStart'), timer('noSpeech', T.noSpeechMs), timer('max', T.maxListenMs)]);
        }
        if (e.type === 'TRANSCRIPT') {
            const text = String(e.text || '').replace(/\s+/g, ' ').trim();
            if (!text) return done({ ...s, interim: '' });
            return done({ ...s, interim: text, heard: true }, [clearTimer('noSpeech'), timer('silence', T.silenceMs)]);
        }
        if (e.type === 'VOICE') return done({ ...s, heard: true }, [clearTimer('noSpeech'), timer('silence', T.silenceMs)]);
        if (e.type === 'DONE') return endAnswer(s, T);
        if (e.type === 'TIMEOUT') {
            if (e.name === 'silence') return s.heard ? endAnswer(s, T) : null;
            if (e.name === 'max') return endAnswer(s, T);
            if (e.name === 'noSpeech') return s.heard ? null : paused(s, 'listen', 'noSpeech');
            if (e.name === 'micStart') return s.open ? null : toTyping(s, 'failed');
            return null;
        }
        if (e.type === 'ENGINE_END') {
            // Web Speech stopped by itself (its own silence limit, a network blip): keep what it heard.
            const committed = { ...s, base: answerText(s), interim: '' };
            if (s.heard && committed.base) return grace(committed, T);
            if (s.restarts >= T.maxRestarts) return paused(committed, 'listen', 'noSpeech');
            return done({ ...committed, open: false, restarts: s.restarts + 1 }, [{ type: 'listen' }, timer('micStart', T.micStartMs)]);
        }
        if (e.type === 'PAUSE') return paused(s, 'listen');
        if (e.type === 'REPEAT') return speaking({ ...s, base: answerText(s), interim: '' }, e.lines);
        return null;

    case 'transcribing':
        if (e.type === 'TRANSCRIBED') {
            const base = joinText(s.base, e.text);
            if (!String(e.text || '').trim()) return paused({ ...s, base }, 'listen', 'noSpeech', [STOP_LISTEN]);
            return grace({ ...s, base, interim: '' }, T);
        }
        if (e.type === 'TIMEOUT' && e.name === 'transcribe') return toTyping(s, 'failed');
        return null;

    case 'grace':
        if (e.type === 'TRANSCRIPT') {
            // A late final result of the segment that just ended (Web Speech delivers it after stop()).
            const text = String(e.text || '').replace(/\s+/g, ' ').trim();
            return text && s.engine === 'speech' ? done({ ...s, interim: text }) : null;
        }
        if ((e.type === 'TIMEOUT' && e.name === 'grace') || e.type === 'SEND_NOW' || e.type === 'DONE') {
            const text = answerText(s);
            return text ? sending(s, text, T) : paused(s, 'listen', 'noSpeech');
        }
        if (e.type === 'CANCEL' || e.type === 'PAUSE') return editing(s, null, [STOP_LISTEN]);
        return null;

    case 'sending':
        if (e.type === 'SUBMIT_OK') {
            const fresh = { ...s, base: '', interim: '', heard: false, notice: null };
            if (e.finished) return done({ ...fresh, phase: 'finished', lines: e.lines || [] }, [{ type: 'finish', lines: e.lines || [] }]);
            return speaking(fresh, e.lines);
        }
        if (e.type === 'SUBMIT_FAIL') return editing(s, 'sendFailed');
        if (e.type === 'TIMEOUT' && e.name === 'send') return editing(s, 'sendFailed', [{ type: 'abortSubmit' }]);
        return null;

    case 'editing':
        if (e.type === 'SUBMIT') {
            const text = String(e.text || '').trim();
            return text ? sending({ ...s, interim: '' }, text, T) : null;
        }
        if (e.type === 'RESUME') return listening({ ...s, base: e.text != null ? String(e.text).trim() : s.base, notice: null }, T);
        if (e.type === 'REPEAT') return speaking({ ...s, base: e.text != null ? String(e.text).trim() : s.base, notice: null }, e.lines);
        return null;

    case 'paused':
        if (e.type === 'RESUME') {
            const fresh = { ...s, notice: null };
            return s.resume === 'speak' ? speaking(fresh, s.lines) : listening(fresh, T);
        }
        if (e.type === 'REPEAT') return speaking({ ...s, notice: null }, e.lines);
        return null;

    default:
        return null;
    }
}

/**
 * Apply `event` to `state`. Unknown or stale events (a timer of a phase already left, a
 * transcript after Pause) leave the state as it is with no effects. A phase change always
 * starts with a clearTimers effect, so no timer outlives its phase.
 */
export function transition(state, event, timing = TIMING) {
    const result = step(state, event || {}, timing);
    if (!result) return { state, effects: [] };
    const effects = result.state.phase !== state.phase ? [{ type: 'clearTimers' }, ...result.effects] : result.effects;
    return { state: result.state, effects };
}
