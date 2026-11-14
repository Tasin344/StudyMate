// Audio helpers for voice input (bilingual/VoiceInput.jsx).
//
// The browser records with MediaRecorder (WebM/Opus, Ogg/Opus or MP4/AAC,
// whatever it supports), the recording is decoded with Web Audio and turned
// into 16 kHz mono 16-bit PCM WAV - one format every speech model accepts -
// before it is uploaded to POST /api/ai/transcribe/.
//
// downmix / resample / encodeWav / recordingToWav / levelOf are pure
// functions on typed arrays (unit-tested in node: scripts/test-audio.mjs).
// Everything runs on the main thread: the CSP allows workers only from
// 'self', and encoding a two-minute recording takes a few milliseconds.

/** The sample rate recordings are sent at (the server expects it, see views_voice.py). */
export const TARGET_RATE = 16000;

/** Average the channels of a recording into one (mono) channel. */
export function downmix(channels) {
    if (!channels || channels.length === 0) return new Float32Array(0);
    if (channels.length === 1) return Float32Array.from(channels[0]);
    const length = Math.min(...channels.map(c => c.length));
    const out = new Float32Array(length);
    for (const channel of channels) {
        for (let i = 0; i < length; i += 1) out[i] += channel[i];
    }
    for (let i = 0; i < length; i += 1) out[i] /= channels.length;
    return out;
}

/**
 * Change the sample rate. Downsampling averages every output sample's span
 * of input samples (a box low-pass filter, enough for speech); upsampling
 * interpolates linearly.
 */
export function resample(samples, fromRate, toRate) {
    if (!(fromRate > 0) || !(toRate > 0)) throw new RangeError('sample rates must be positive');
    if (fromRate === toRate) return Float32Array.from(samples);
    const ratio = fromRate / toRate;
    const length = Math.floor(samples.length / ratio);
    const out = new Float32Array(length);
    if (ratio > 1) {
        for (let i = 0; i < length; i += 1) {
            const start = Math.floor(i * ratio);
            const end = Math.min(samples.length, Math.max(start + 1, Math.floor((i + 1) * ratio)));
            let sum = 0;
            for (let j = start; j < end; j += 1) sum += samples[j];
            out[i] = sum / (end - start);
        }
    } else {
        for (let i = 0; i < length; i += 1) {
            const position = i * ratio;
            const left = Math.floor(position);
            const right = Math.min(samples.length - 1, left + 1);
            const fraction = position - left;
            out[i] = samples[left] * (1 - fraction) + samples[right] * fraction;
        }
    }
    return out;
}

/** 16-bit PCM mono WAV (RIFF) of ``samples`` (floats in -1..1, clipped). */
export function encodeWav(samples, sampleRate) {
    const dataBytes = samples.length * 2;
    const buffer = new ArrayBuffer(44 + dataBytes);
    const view = new DataView(buffer);
    const ascii = (offset, text) => { for (let i = 0; i < text.length; i += 1) view.setUint8(offset + i, text.charCodeAt(i)); };
    ascii(0, 'RIFF');
    view.setUint32(4, 36 + dataBytes, true);
    ascii(8, 'WAVE');
    ascii(12, 'fmt ');
    view.setUint32(16, 16, true); // fmt chunk size
    view.setUint16(20, 1, true); // PCM
    view.setUint16(22, 1, true); // mono
    view.setUint32(24, sampleRate, true);
    view.setUint32(28, sampleRate * 2, true); // byte rate
    view.setUint16(32, 2, true); // block align
    view.setUint16(34, 16, true); // bits per sample
    ascii(36, 'data');
    view.setUint32(40, dataBytes, true);
    for (let i = 0; i < samples.length; i += 1) {
        const s = Math.max(-1, Math.min(1, samples[i] || 0));
        view.setInt16(44 + i * 2, s < 0 ? Math.round(s * 0x8000) : Math.round(s * 0x7fff), true);
    }
    return buffer;
}

/**
 * Channels of a decoded recording -> WAV at ``targetRate`` mono, cut to
 * ``maxSeconds`` (so a recording that ran a moment past the limit is not
 * rejected by the server).
 */
export function recordingToWav(channels, sampleRate, { targetRate = TARGET_RATE, maxSeconds = Infinity } = {}) {
    let mono = resample(downmix(channels), sampleRate, targetRate);
    const maxSamples = Math.floor(maxSeconds * targetRate);
    if (mono.length > maxSamples) mono = mono.subarray(0, maxSamples);
    return { wav: encodeWav(mono, targetRate), seconds: mono.length / targetRate };
}

/** Input level 0..1 from an AnalyserNode's byte time-domain data (RMS, scaled for speech). */
export function levelOf(timeDomain) {
    if (!timeDomain || timeDomain.length === 0) return 0;
    let sum = 0;
    for (let i = 0; i < timeDomain.length; i += 1) {
        const v = (timeDomain[i] - 128) / 128;
        sum += v * v;
    }
    return Math.min(1, Math.sqrt(sum / timeDomain.length) * 4);
}

/** The first recording format MediaRecorder supports ('' lets the browser choose). */
export function pickRecorderType(isTypeSupported) {
    const Recorder = typeof window !== 'undefined' ? window.MediaRecorder : undefined;
    const supported = isTypeSupported
        || (Recorder && Recorder.isTypeSupported ? (type) => Recorder.isTypeSupported(type) : () => false);
    const types = ['audio/webm;codecs=opus', 'audio/ogg;codecs=opus', 'audio/webm', 'audio/mp4', 'audio/ogg'];
    return types.find(type => { try { return supported(type); } catch (e) { return false; } }) || '';
}

/** True where the browser can record audio (every modern browser on https or localhost). */
export function canRecord() {
    return typeof window !== 'undefined'
        && !!(navigator.mediaDevices && navigator.mediaDevices.getUserMedia)
        && typeof window.MediaRecorder !== 'undefined';
}

/** A file name with the extension of a recording's MIME type (the server sniffs the bytes anyway). */
export function recordingName(mimeType) {
    const type = String(mimeType || '');
    if (type.includes('wav')) return 'speech.wav';
    if (type.includes('ogg')) return 'speech.ogg';
    if (type.includes('mp4') || type.includes('aac')) return 'speech.m4a';
    return 'speech.webm';
}

/**
 * Decode a MediaRecorder recording with ``audioContext`` and encode it as
 * 16 kHz mono WAV. Resolves to ``{ blob, seconds }``.
 */
export async function blobToWav(blob, audioContext, options) {
    const bytes = await blob.arrayBuffer();
    const audio = await new Promise((resolve, reject) => {
        // The callback form as well: older Safari ignores the promise.
        const result = audioContext.decodeAudioData(bytes, resolve, reject);
        if (result && typeof result.then === 'function') result.then(resolve, reject);
    });
    const channels = [];
    for (let i = 0; i < audio.numberOfChannels; i += 1) channels.push(audio.getChannelData(i));
    const { wav, seconds } = recordingToWav(channels, audio.sampleRate, options);
    return { blob: new Blob([wav], { type: 'audio/wav' }), seconds };
}
