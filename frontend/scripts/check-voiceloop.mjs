// Checks the hands-free viva state machine (src/viva/voiceLoop.js): every phase, every
// event it reacts to, the effects it asks for, and that stale/unknown events change nothing.
// Run by `npm run check`.
import {
    FAIL_REASONS, PHASES, TIMING, VAD, answerText, feedbackLines, initialState, joinText, orbState, questionLines,
    shortVerdict, speechBudget, splitSentences, summaryLines, transition, vadStep,
} from '../src/viva/voiceLoop.js';

const failures = [];
let checks = 0;
const ok = (cond, label) => { checks += 1; if (!cond) failures.push(label); };
const eq = (got, want, label) => ok(JSON.stringify(got) === JSON.stringify(want), `${label}: got ${JSON.stringify(got)}, want ${JSON.stringify(want)}`);
const tr = (key, vars) => (vars ? `${key}${JSON.stringify(vars)}` : key);

/** Apply events in order; returns the final state and the effects of the LAST event. */
function run(state, ...events) {
    let s = state;
    let effects = [];
    for (const e of events) ({ state: s, effects } = transition(s, e));
    return { s, effects, types: effects.map(x => x.type), has: (type, extra = {}) => effects.some(x => x.type === type && Object.entries(extra).every(([k, v]) => x[k] === v)) };
}
const timerNames = (effects) => effects.filter(x => x.type === 'timer').map(x => x.name);

const Q1 = ['Question 1.', 'What are the light-dependent reactions?'];
const speech = () => initialState({ enabled: true, engine: 'speech' });
const recorder = () => initialState({ enabled: true, engine: 'recorder' });
const atSpeaking = (s = speech()) => run(s, { type: 'START', lines: Q1 }).s;
const atListening = (s = speech()) => run(atSpeaking(s), { type: 'SPEECH_END' }).s;
const atOpen = (s = speech()) => run(atListening(s), { type: 'LISTEN_OPEN' }).s;
const atHeard = (text = 'They split water') => run(atOpen(), { type: 'TRANSCRIPT', text }).s;
const atGrace = () => run(atHeard(), { type: 'TIMEOUT', name: 'silence' }).s;
const atSending = () => run(atGrace(), { type: 'TIMEOUT', name: 'grace' }).s;
const atEditing = () => run(atGrace(), { type: 'CANCEL' }).s;
const atTranscribing = () => run(atOpen(recorder()), { type: 'VOICE' }, { type: 'TIMEOUT', name: 'silence' }).s;

// --- initial state -----------------------------------------------------------------
eq(initialState().phase, 'off', 'disabled starts in typing mode');
eq(speech().phase, 'idle', 'enabled starts idle (needs a tap)');
ok(PHASES.includes('grace') && PHASES.length === 10, 'phase list');

// --- off / idle ------------------------------------------------------------------------
{
    const r = run(speech(), { type: 'START', lines: Q1 });
    eq(r.s.phase, 'speaking', 'idle START -> speaking');
    ok(r.has('speak') && r.effects.find(x => x.type === 'speak').lines.join('|') === Q1.join('|'), 'START speaks the question');
    ok(timerNames(r.effects).includes('speech'), 'speaking arms the speech watchdog');
    eq(r.types[0], 'clearTimers', 'a phase change clears timers first');
    eq(run(initialState(), { type: 'START', lines: Q1 }).s.phase, 'speaking', 'off START (room toggle) -> speaking');
    const idleNoise = run(speech(), { type: 'TRANSCRIPT', text: 'x' }, { type: 'DONE' }, { type: 'TIMEOUT', name: 'silence' });
    eq(idleNoise.s.phase, 'idle', 'idle ignores stray events');
    eq(idleNoise.effects, [], 'ignored events give no effects');
    eq(run(speech(), { type: 'TO_TYPING' }).s.phase, 'off', 'idle TO_TYPING -> off');
    eq(run(initialState(), { type: 'TO_TYPING' }).effects, [], 'off TO_TYPING is a no-op');
    const startClears = run({ ...initialState(), notice: 'denied' }, { type: 'START', lines: Q1 }).s;
    eq(startClears.notice, null, 'START clears an old notice');
}

// --- speaking --------------------------------------------------------------------------
{
    let r = run(atSpeaking(), { type: 'SPEECH_END' });
    eq(r.s.phase, 'listening', 'SPEECH_END -> listening (mic opens by itself)');
    ok(r.has('listen') && timerNames(r.effects).includes('micStart'), 'listening starts the mic with a micStart timeout');
    eq(r.s.open, false, 'not open until LISTEN_OPEN');

    r = run(atSpeaking(), { type: 'SPEECH_END', noVoice: true });
    ok(r.s.noVoice && r.has('announce', { notice: 'noVoice' }), 'no Bangla voice: said once');
    eq(r.s.phase, 'listening', 'no voice still listens');
    r = run(r.s, { type: 'LISTEN_OPEN' }, { type: 'TRANSCRIPT', text: 'a' }, { type: 'TIMEOUT', name: 'silence' }, { type: 'TIMEOUT', name: 'grace' },
        { type: 'SUBMIT_OK', lines: ['Good.'] }, { type: 'SPEECH_END', noVoice: true });
    ok(!r.has('announce'), 'no Bangla voice is not announced twice');

    r = run(atSpeaking(), { type: 'SPEECH_END', blocked: true });
    eq([r.s.phase, r.s.notice], ['idle', 'blocked'], 'speech blocked (no user gesture) -> idle with a Start button');

    r = run(atSpeaking(), { type: 'TIMEOUT', name: 'speech' });
    ok(r.s.phase === 'listening' && r.has('stopSpeech') && r.has('listen'), 'speech watchdog -> stop speech and listen');
    r = run(atSpeaking(), { type: 'DONE' });
    ok(r.s.phase === 'listening' && r.has('stopSpeech'), 'Space while speaking skips to listening');
    r = run(atSpeaking(), { type: 'PAUSE' });
    ok(r.s.phase === 'paused' && r.s.resume === 'speak' && r.has('stopSpeech'), 'PAUSE while speaking');
    r = run(r.s, { type: 'RESUME' });
    ok(r.s.phase === 'speaking' && r.effects.find(x => x.type === 'speak').lines.join('|') === Q1.join('|'), 'RESUME re-speaks what was cut off');
    r = run(atSpeaking(), { type: 'REPEAT', lines: ['Again?'] });
    ok(r.s.phase === 'speaking' && r.has('stopSpeech') && r.effects.find(x => x.type === 'speak').lines[0] === 'Again?', 'REPEAT while speaking restarts');
    ok(!r.types.includes('clearTimers') && timerNames(r.effects).includes('speech'), 'REPEAT in the same phase re-arms the watchdog');
    eq(run(atSpeaking(), { type: 'TIMEOUT', name: 'silence' }).effects, [], 'speaking ignores listening timers');
    eq(run(atSpeaking(), { type: 'TRANSCRIPT', text: 'echo' }).s.interim, '', 'speaking ignores transcripts (no echo)');
    r = run(atSpeaking(), { type: 'TO_TYPING' });
    ok(r.s.phase === 'off' && r.has('stopSpeech') && r.has('toTyping'), 'TO_TYPING while speaking');
    eq(run(atSpeaking(), { type: 'FAIL', reason: 'denied' }).s.phase, 'speaking', 'FAIL outside listening is ignored');
}

// --- listening (Web Speech) ------------------------------------------------------------
{
    let r = run(atListening(), { type: 'LISTEN_OPEN' });
    ok(r.s.open && r.has('clearTimer', { name: 'micStart' }), 'LISTEN_OPEN clears the mic timeout');
    eq(timerNames(r.effects).sort(), ['max', 'noSpeech'], 'LISTEN_OPEN arms noSpeech + max');
    r = run(r.s, { type: 'LISTEN_OPEN' });
    eq(timerNames(r.effects), [], 'a second LISTEN_OPEN (engine restart) does not re-arm max');

    r = run(atOpen(), { type: 'TRANSCRIPT', text: '  They   split ' });
    ok(r.s.heard && r.s.interim === 'They split', 'TRANSCRIPT shows the live text (normalised)');
    ok(r.has('clearTimer', { name: 'noSpeech' }) && timerNames(r.effects).includes('silence'), 'speech starts the 2.5 s silence timer');
    ok(r.effects.find(x => x.name === 'silence').ms === TIMING.silenceMs, 'silence timer is 2.5 s');
    r = run(r.s, { type: 'TRANSCRIPT', text: 'They split water' });
    ok(timerNames(r.effects).includes('silence'), 'more speech restarts the silence timer');
    eq(run(atOpen(), { type: 'TRANSCRIPT', text: '   ' }).s.heard, false, 'an empty transcript is not speech');
    eq(run(atOpen(), { type: 'TIMEOUT', name: 'silence' }).effects, [], 'silence before any speech is ignored');

    r = run(atHeard(), { type: 'TIMEOUT', name: 'silence' });
    ok(r.s.phase === 'grace' && r.has('stopListen'), 'silence after speech -> grace, mic stops');
    ok(r.effects.find(x => x.name === 'grace').ms === TIMING.graceMs, 'grace is 2 s');
    eq(answerText(r.s), 'They split water', 'grace keeps the answer');
    eq(run(atHeard(), { type: 'DONE' }).s.phase, 'grace', 'DONE (tap / Space) -> grace');
    eq(run(atHeard(), { type: 'TIMEOUT', name: 'max' }).s.phase, 'grace', 'max duration -> grace');
    r = run(atOpen(), { type: 'DONE' });
    ok(r.s.phase === 'paused' && r.s.notice === 'noSpeech' && r.s.resume === 'listen', 'DONE with nothing heard -> paused, says so');
    r = run(atOpen(), { type: 'TIMEOUT', name: 'noSpeech' });
    ok(r.s.phase === 'paused' && r.s.notice === 'noSpeech' && r.has('stopListen'), 'no speech for 15 s -> paused');
    eq(run(atHeard(), { type: 'TIMEOUT', name: 'noSpeech' }).effects, [], 'noSpeech after speech is stale');
    r = run(atListening(), { type: 'TIMEOUT', name: 'micStart' });
    ok(r.s.phase === 'off' && r.s.notice === 'failed' && r.has('toTyping'), 'mic never opened -> typing with a message');
    eq(run(atOpen(), { type: 'TIMEOUT', name: 'micStart' }).effects, [], 'micStart after open is stale');

    // Web Speech ends by itself.
    r = run(atOpen(), { type: 'ENGINE_END' });
    ok(r.s.phase === 'listening' && r.has('listen') && r.s.restarts === 1, 'engine ended before speech -> restart');
    let s = atOpen();
    for (let i = 0; i < TIMING.maxRestarts; i += 1) s = run(s, { type: 'ENGINE_END' }, { type: 'LISTEN_OPEN' }).s;
    r = run(s, { type: 'ENGINE_END' });
    ok(r.s.phase === 'paused' && r.s.notice === 'noSpeech', 'too many restarts -> paused (never loops forever)');
    r = run(atHeard('First part'), { type: 'ENGINE_END' });
    ok(r.s.phase === 'grace' && r.s.base === 'First part' && r.s.interim === '', 'engine ended after speech -> grace with the text');

    // Pause / repeat keep what was said.
    r = run(atHeard('Half an answer'), { type: 'PAUSE' });
    ok(r.s.phase === 'paused' && r.s.base === 'Half an answer' && r.has('stopListen'), 'PAUSE while listening keeps the words');
    r = run(r.s, { type: 'RESUME' });
    ok(r.s.phase === 'listening' && r.s.base === 'Half an answer' && r.has('listen'), 'RESUME listens again, words kept');
    r = run(r.s, { type: 'LISTEN_OPEN' }, { type: 'TRANSCRIPT', text: 'and more' });
    eq(answerText(r.s), 'Half an answer and more', 'a new segment is appended');
    r = run(atHeard('Partial'), { type: 'REPEAT', lines: Q1 });
    ok(r.s.phase === 'speaking' && r.s.base === 'Partial' && r.has('stopListen'), 'REPEAT while listening');

    // Failures fall back to typing with the text kept.
    for (const reason of FAIL_REASONS) {
        r = run(atHeard('Kept text'), { type: 'FAIL', reason });
        ok(r.s.phase === 'off' && r.s.notice === reason && r.effects.find(x => x.type === 'toTyping').text === 'Kept text', `FAIL ${reason} -> typing, text kept`);
    }
    eq(run(atOpen(), { type: 'FAIL', reason: 'weird' }).s.notice, 'failed', 'unknown FAIL reason -> failed');
    r = run(atHeard('Typed later'), { type: 'TO_TYPING' });
    ok(r.s.phase === 'off' && r.has('stopListen') && r.effects.find(x => x.type === 'toTyping').text === 'Typed later', 'Switch to typing keeps the transcript');
    eq(run(atOpen(), { type: 'VOICE' }).s.heard, true, 'VOICE counts as speech too');
}

// --- recorder path (no Web Speech: Firefox) --------------------------------------------
{
    let r = run(atOpen(recorder()), { type: 'VOICE' });
    ok(r.s.heard && timerNames(r.effects).includes('silence'), 'VAD voice starts the silence timer');
    r = run(r.s, { type: 'TIMEOUT', name: 'silence' });
    ok(r.s.phase === 'transcribing' && r.has('stopListen', { transcribe: true }) && timerNames(r.effects).includes('transcribe'), 'silence -> transcribing with a timeout');
    r = run(atOpen(recorder()), { type: 'DONE' });
    eq(r.s.phase, 'transcribing', 'recorder DONE transcribes even if the VAD heard nothing');
    r = run(atListening(recorder()), { type: 'DONE' });
    ok(r.s.phase === 'paused' && r.s.notice === 'noSpeech', 'recorder DONE before the mic opened -> paused');
    r = run(atTranscribing(), { type: 'TRANSCRIBED', text: 'Chlorophyll absorbs light' });
    ok(r.s.phase === 'grace' && answerText(r.s) === 'Chlorophyll absorbs light', 'TRANSCRIBED -> grace');
    r = run(atTranscribing(), { type: 'TRANSCRIBED', text: '' });
    ok(r.s.phase === 'paused' && r.s.notice === 'noSpeech', 'empty transcription -> paused, says so');
    r = run(atTranscribing(), { type: 'TIMEOUT', name: 'transcribe' });
    ok(r.s.phase === 'off' && r.s.notice === 'failed' && r.has('stopListen'), 'transcription timeout -> typing');
    r = run(atTranscribing(), { type: 'FAIL', reason: 'unavailable' });
    ok(r.s.phase === 'off' && r.s.notice === 'unavailable', 'transcribe 503 -> "voice not available, type"');
    eq(run(atTranscribing(), { type: 'PAUSE' }).s.phase, 'transcribing', 'PAUSE is ignored while transcribing');
    eq(run(atTranscribing(), { type: 'TO_TYPING' }).s.phase, 'off', 'TO_TYPING while transcribing');
    eq(run(atGrace(), { type: 'TRANSCRIPT', text: 'late' }).s.interim, 'late', 'speech engine: a late final result updates grace');
    const recGrace = run(atTranscribing(), { type: 'TRANSCRIBED', text: 'x' }).s;
    eq(run(recGrace, { type: 'TRANSCRIPT', text: 'y' }).effects, [], 'recorder grace ignores transcripts');
}

// --- grace -----------------------------------------------------------------------------
{
    let r = run(atGrace(), { type: 'TIMEOUT', name: 'grace' });
    ok(r.s.phase === 'sending' && r.effects.find(x => x.type === 'submit').text === 'They split water', 'grace elapsed -> submit the answer');
    ok(timerNames(r.effects).includes('send'), 'sending arms a timeout');
    eq(run(atGrace(), { type: 'SEND_NOW' }).s.phase, 'sending', 'Send now');
    eq(run(atGrace(), { type: 'DONE' }).s.phase, 'sending', 'Space in grace sends now');
    r = run(atGrace(), { type: 'CANCEL' });
    ok(r.s.phase === 'editing' && r.effects.find(x => x.type === 'toTyping').text === 'They split water', 'Edit puts the text in the answer box');
    eq(run(atGrace(), { type: 'PAUSE' }).s.phase, 'editing', 'PAUSE in grace = edit');
    eq(run(atGrace(), { type: 'TO_TYPING' }).s.phase, 'off', 'TO_TYPING in grace');
    eq(run(atGrace(), { type: 'TIMEOUT', name: 'silence' }).effects, [], 'grace ignores a stale silence timer');
    const empty = { ...atGrace(), base: '', interim: '' };
    eq(run(empty, { type: 'TIMEOUT', name: 'grace' }).s.phase, 'paused', 'grace with no text never submits');
}

// --- sending ---------------------------------------------------------------------------
{
    let r = run(atSending(), { type: 'SUBMIT_OK', lines: ['Good.', 'Question 2.', 'Next?'] });
    ok(r.s.phase === 'speaking' && r.effects.find(x => x.type === 'speak').lines.length === 3, 'SUBMIT_OK -> examiner speaks verdict + next question');
    ok(r.s.base === '' && r.s.interim === '', 'the next answer starts empty');
    r = run(r.s, { type: 'SPEECH_END' });
    eq(r.s.phase, 'listening', '...and listens again (the loop repeats)');
    r = run(atSending(), { type: 'SUBMIT_OK', lines: ['Good.'], finished: true });
    ok(r.s.phase === 'finished' && r.has('finish'), 'last answer -> finished (the scorecard speaks the summary)');
    r = run(atSending(), { type: 'SUBMIT_FAIL' });
    ok(r.s.phase === 'editing' && r.s.notice === 'sendFailed' && r.effects.find(x => x.type === 'toTyping').text === 'They split water', 'send error -> editing, answer kept');
    r = run(atSending(), { type: 'TIMEOUT', name: 'send' });
    ok(r.s.phase === 'editing' && r.has('abortSubmit'), 'send timeout -> editing, request dropped');
    eq(run(atSending(), { type: 'TO_TYPING' }).s.phase, 'sending', 'cannot leave while the answer is being judged');
    eq(run(atSending(), { type: 'PAUSE' }).s.phase, 'sending', 'PAUSE ignored while judging');
}

// --- editing ---------------------------------------------------------------------------
{
    let r = run(atEditing(), { type: 'SUBMIT', text: ' Edited answer ' });
    ok(r.s.phase === 'sending' && r.effects.find(x => x.type === 'submit').text === 'Edited answer', 'editing SUBMIT sends the edited text');
    eq(run(atEditing(), { type: 'SUBMIT', text: '  ' }).effects, [], 'an empty edited answer is not sent');
    r = run(atEditing(), { type: 'RESUME', text: 'Edited' });
    ok(r.s.phase === 'listening' && r.s.base === 'Edited' && r.has('listen'), 'Speak again continues from the edited text');
    r = run(atEditing(), { type: 'REPEAT', lines: Q1, text: 'Edited' });
    ok(r.s.phase === 'speaking' && r.s.base === 'Edited', 'REPEAT from editing');
    eq(run(atEditing(), { type: 'TO_TYPING' }).s.phase, 'off', 'TO_TYPING from editing');
    eq(run(atEditing(), { type: 'TIMEOUT', name: 'grace' }).effects, [], 'editing ignores a stale grace timer');
}

// --- paused / finished / STOP ----------------------------------------------------------
{
    const p = run(atOpen(), { type: 'PAUSE' }).s;
    eq(run(p, { type: 'DONE' }).effects, [], 'paused ignores DONE');
    eq(run(p, { type: 'TIMEOUT', name: 'noSpeech' }).effects, [], 'paused ignores timers');
    let r = run(p, { type: 'REPEAT', lines: Q1 });
    eq(r.s.phase, 'speaking', 'REPEAT from paused');
    r = run(p, { type: 'TO_TYPING' });
    eq(r.s.phase, 'off', 'TO_TYPING from paused');
    for (const s of [atSpeaking(), atOpen(), atGrace(), atSending(), atEditing(), p, atTranscribing()]) {
        r = run(s, { type: 'STOP' });
        ok(r.s.phase === 'finished' && r.has('stopSpeech') && r.has('stopListen') && r.has('abortSubmit'), `STOP from ${s.phase}`);
    }
    const fin = run(atOpen(), { type: 'STOP' }).s;
    for (const e of [{ type: 'START', lines: Q1 }, { type: 'RESUME' }, { type: 'STOP' }, { type: 'TO_TYPING' }, { type: 'FAIL', reason: 'denied' }]) {
        eq(run(fin, e).effects, [], `finished ignores ${e.type}`);
    }
    eq(transition(atOpen(), undefined).effects, [], 'an undefined event is ignored');
    eq(transition(atOpen(), { type: 'NOPE' }).effects, [], 'an unknown event is ignored');
}

// --- every phase change clears timers --------------------------------------------------
{
    const states = [speech(), atSpeaking(), atListening(), atOpen(), atHeard(), atGrace(), atSending(), atEditing(), atTranscribing()];
    const events = ['START', 'SPEECH_END', 'LISTEN_OPEN', 'DONE', 'PAUSE', 'RESUME', 'CANCEL', 'SEND_NOW', 'TO_TYPING', 'STOP', 'ENGINE_END', 'SUBMIT_FAIL']
        .map(type => ({ type, lines: Q1, text: 'x' }))
        .concat(['speech', 'micStart', 'noSpeech', 'silence', 'max', 'grace', 'send', 'transcribe'].map(name => ({ type: 'TIMEOUT', name })));
    let bad = 0;
    for (const s of states) {
        for (const e of events) {
            const r = transition(s, e);
            if (r.state.phase !== s.phase && r.effects[0]?.type !== 'clearTimers') bad += 1;
            if (!PHASES.includes(r.state.phase)) bad += 1;
        }
    }
    eq(bad, 0, 'every phase change starts with clearTimers and lands in a known phase');
}

// --- helpers ---------------------------------------------------------------------------
eq(joinText(' a ', ' b  c '), 'a b c', 'joinText');
eq(joinText('', 'b'), 'b', 'joinText empty head');
eq(splitSentences('One. Two!  Three?'), ['One.', 'Two!', 'Three?'], 'split on . ! ?');
eq(splitSentences('প্রথম বাক্য। দ্বিতীয় বাক্য।'), ['প্রথম বাক্য।', 'দ্বিতীয় বাক্য।'], 'split on the Bangla danda');
eq(splitSentences('Version 3.5 is out.'), ['Version 3.5 is out.'], 'a decimal point is not a sentence end');
const long = splitSentences('word '.repeat(80));
ok(long.length > 1 && long.every(p => p.length <= 160), 'long text is cut to <= 160 chars');
ok(splitSentences(`${'a'.repeat(100)}, ${'b'.repeat(100)}.`)[0].endsWith(','), 'long sentences are cut at a comma');
eq(splitSentences(''), [], 'empty text');
eq(shortVerdict('Good - that matches your material. Here is a lot more detail about it.'), 'Good - that matches your material.', 'verdict = first sentence');
eq(shortVerdict('That is not quite right. Let us move on.'), 'That is not quite right. Let us move on.', 'a very short first sentence keeps the second');
ok(shortVerdict(`${'x '.repeat(200)}.`).endsWith('…') && shortVerdict(`${'x '.repeat(200)}.`).length <= 221, 'an over-long verdict is shortened');
eq(questionLines({ kind: 'main', number: 2, question: 'Why?', hint: '' }, tr), ['viva.voice.questionN{"n":2}', 'Why?'], 'main question lines');
eq(questionLines({ kind: 'retry', number: 2, question: 'Try again: why?', hint: 'Think of water.' }, tr), ['Think of water.', 'Try again: why?'], 'retry: hint, then the question');
eq(questionLines({ kind: 'probe', number: 2, question: 'And ATP?' }, tr), ['viva.voice.followUp', 'And ATP?'], 'probe: follow-up intro');
eq(questionLines(null, tr), [], 'no turn, no lines');
eq(questionLines({ kind: 'main', number: 1, question: 'প্রশ্ন?' }, null), ['প্রশ্ন?'], 'interface in another language: no intro');
eq(feedbackLines({ turn: { reaction: '', band: 'weak' }, next: null }, null), [], 'interface in another language: no verdict fallback');
eq(feedbackLines({ turn: { reaction: 'Good - that matches your material.', band: 'strong' }, next: { kind: 'main', number: 2, question: 'Next?' } }, tr),
    ['Good - that matches your material.', 'viva.voice.questionN{"n":2}', 'Next?'], 'feedback = verdict + next question');
eq(feedbackLines({ turn: { reaction: '', band: 'weak' }, next: null }, tr), ['viva.voice.verdict.weak'], 'no reaction -> band verdict');
eq(summaryLines({ score: 72, grade: 'B', revise: [{ name: 'Photolysis' }] }, tr),
    ['viva.voice.summary{"score":72,"grade":"B"}', 'viva.voice.reviseTop{"name":"Photolysis"}'], 'summary + top thing to revise');
eq(summaryLines({ score: null, revise: [] }, tr), ['viva.voice.summaryNoScore', 'viva.voice.reviseNone'], 'summary without a score');
eq(summaryLines(null, tr), [], 'no scorecard');
eq(['idle', 'speaking', 'listening', 'grace', 'transcribing', 'sending', 'paused', 'editing', 'off'].map(orbState),
    ['paused', 'speaking', 'listening', 'listening', 'thinking', 'thinking', 'paused', 'paused', 'paused'], 'orb states');
ok(speechBudget(['x'.repeat(10)]) >= 6000 && speechBudget(['x'.repeat(100000)]) === 180000, 'speech budget bounds');

// --- voice-activity check --------------------------------------------------------------
{
    let v = null;
    let emits = 0;
    let t = 0;
    for (let i = 0; i < 20; i += 1) { const r = vadStep(v, 0.01, (t += 100)); v = r.vad; emits += r.emit ? 1 : 0; }
    eq(emits, 0, 'room noise is not speech');
    let r = vadStep(v, 0.4, (t += 100));
    ok(r.emit && r.vad.voiced, 'a loud frame is speech');
    v = r.vad;
    r = vadStep(v, 0.4, (t += 100));
    ok(!r.emit && r.vad.voiced, 'VOICE events are throttled');
    v = r.vad;
    r = vadStep(v, 0.4, (t += VAD.emitMs));
    ok(r.emit, 'and emitted again after emitMs');
    let loud = null;
    for (let i = 0; i < 100; i += 1) loud = vadStep(loud, 0.2, i * 100).vad;
    ok(loud.floor <= VAD.floorMax, 'the floor is capped in steady noise');
    ok(vadStep(loud, 0.01, 99999).vad.floor === 0.01, 'the floor drops at once in silence');
    ok(!vadStep(null, Number.NaN, 0).emit, 'a bad level is silence');
}

if (failures.length) {
    console.error(`check:voiceloop FAILED (${failures.length} of ${checks}):\n  ${failures.join('\n  ')}`);
    process.exit(1);
}
console.log(`check:voiceloop: OK (${checks} checks)`);
