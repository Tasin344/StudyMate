// Text-to-speech for the viva examiner (window.speechSynthesis; never required).
// The question is always shown as text too: speech is an extra that the student can
// mute, and it stays silent when the device has no voice for the session language
// (many devices have no Bangla voice).

const MUTE_KEY = 'sm_viva_muted';
const LANG_TAGS = { bn: ['bn-BD', 'bn-IN', 'bn'], en: ['en-GB', 'en-US', 'en-IN', 'en'] };

const synth = () => (typeof window !== 'undefined' && window.speechSynthesis) || null;

export const speechSupported = () => Boolean(synth() && typeof window.SpeechSynthesisUtterance === 'function');

export function isMuted() {
    try { return window.localStorage.getItem(MUTE_KEY) === '1'; } catch { return false; }
}

export function setMuted(muted) {
    try { window.localStorage.setItem(MUTE_KEY, muted ? '1' : '0'); } catch { /* private mode: not remembered */ }
    if (muted) stopSpeaking();
}

/** The best installed voice for `lang` ('en' | 'bn'), or null. */
export function voiceFor(lang) {
    const engine = synth();
    if (!engine) return null;
    const voices = engine.getVoices() || [];
    const tags = LANG_TAGS[lang] || LANG_TAGS.en;
    for (const tag of tags) {
        const exact = voices.find(v => (v.lang || '').toLowerCase() === tag.toLowerCase());
        if (exact) return exact;
    }
    const prefix = tags[tags.length - 1].toLowerCase();
    return voices.find(v => (v.lang || '').toLowerCase().replace('_', '-').startsWith(prefix)) || null;
}

/** Voices load asynchronously in Chrome: resolve once they are known (or after a short wait). */
export function voicesReady(timeoutMs = 1500) {
    const engine = synth();
    if (!engine) return Promise.resolve([]);
    const now = engine.getVoices() || [];
    if (now.length) return Promise.resolve(now);
    return new Promise((resolve) => {
        const done = () => { engine.removeEventListener?.('voiceschanged', done); clearTimeout(timer); resolve(engine.getVoices() || []); };
        const timer = setTimeout(done, timeoutMs);
        engine.addEventListener?.('voiceschanged', done);
    });
}

export function stopSpeaking() {
    const engine = synth();
    if (engine) { try { engine.cancel(); } catch { /* nothing is speaking */ } }
}

/**
 * Speak `text` in `lang`. Returns 'spoken' | 'muted' | 'no-voice' | 'unsupported'.
 * English falls back to the default voice; Bangla needs a Bangla voice (an English
 * voice reading Bengali script is unintelligible), else it stays silent.
 */
export function speak(text, lang, { onEnd } = {}) {
    if (!speechSupported()) return 'unsupported';
    if (isMuted()) return 'muted';
    const voice = voiceFor(lang);
    if (!voice && lang === 'bn') return 'no-voice';
    stopSpeaking();
    const utterance = new window.SpeechSynthesisUtterance(String(text || ''));
    utterance.lang = voice ? voice.lang : (LANG_TAGS[lang] || LANG_TAGS.en)[0];
    if (voice) utterance.voice = voice;
    utterance.rate = 0.95;
    if (onEnd) { utterance.onend = onEnd; utterance.onerror = onEnd; }
    synth().speak(utterance);
    return 'spoken';
}
