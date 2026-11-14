// Unit tests for the voice-input audio helpers (src/lib/audio.js).
// Run: node --test scripts/test-audio.mjs   (no browser, no dependencies)
import assert from 'node:assert/strict';
import { test } from 'node:test';

import {
    TARGET_RATE, downmix, encodeWav, levelOf, pickRecorderType, recordingName, recordingToWav, resample,
} from '../src/lib/audio.js';

const sine = (rate, seconds, hz = 440, amp = 0.5) =>
    Float32Array.from({ length: Math.round(rate * seconds) }, (_, i) => amp * Math.sin(2 * Math.PI * hz * i / rate));

/** Parse a WAV header the way a server would. */
function readWav(buffer) {
    const view = new DataView(buffer);
    const text = (offset, n) => String.fromCharCode(...new Uint8Array(buffer, offset, n));
    return {
        riff: text(0, 4), riffSize: view.getUint32(4, true), wave: text(8, 4), fmt: text(12, 4),
        fmtSize: view.getUint32(16, true), format: view.getUint16(20, true), channels: view.getUint16(22, true),
        rate: view.getUint32(24, true), byteRate: view.getUint32(28, true), align: view.getUint16(32, true),
        bits: view.getUint16(34, true), data: text(36, 4), dataSize: view.getUint32(40, true),
        sample: (i) => view.getInt16(44 + i * 2, true),
    };
}

test('encodeWav writes a valid 16-bit PCM mono header', () => {
    const buffer = encodeWav(new Float32Array(16000), 16000);
    const wav = readWav(buffer);
    assert.equal(buffer.byteLength, 44 + 32000);
    assert.deepEqual(
        [wav.riff, wav.wave, wav.fmt, wav.data, wav.riffSize, wav.fmtSize, wav.format, wav.channels, wav.rate, wav.byteRate, wav.align, wav.bits, wav.dataSize],
        ['RIFF', 'WAVE', 'fmt ', 'data', 36 + 32000, 16, 1, 1, 16000, 32000, 2, 16, 32000],
    );
    assert.equal(wav.dataSize / wav.byteRate, 1); // duration the server computes
});

test('encodeWav maps and clips sample values', () => {
    const wav = readWav(encodeWav(Float32Array.from([0, 1, -1, 0.5, -0.5, 2, -3, NaN]), 8000));
    assert.deepEqual([0, 1, 2, 3, 4, 5, 6, 7].map(wav.sample), [0, 32767, -32768, 16384, -16384, 32767, -32768, 0]);
});

test('downmix averages channels and copies a single channel', () => {
    assert.deepEqual(Array.from(downmix([Float32Array.from([1, 0.5]), Float32Array.from([0, -0.5])])), [0.5, 0]);
    const mono = Float32Array.from([0.25, -0.25]);
    const copy = downmix([mono]);
    assert.deepEqual(Array.from(copy), [0.25, -0.25]);
    assert.notEqual(copy, mono);
    assert.equal(downmix([]).length, 0);
    // Channels of different lengths: the shortest wins.
    assert.equal(downmix([new Float32Array(5), new Float32Array(3)]).length, 3);
});

test('resample keeps the duration and the signal level', () => {
    for (const from of [48000, 44100, 22050, 8000]) {
        const out = resample(sine(from, 1, 300), from, TARGET_RATE);
        assert.ok(Math.abs(out.length - TARGET_RATE) <= 1, `${from} -> ${out.length}`);
        const rms = Math.sqrt(out.reduce((s, v) => s + v * v, 0) / out.length);
        assert.ok(Math.abs(rms - 0.5 / Math.SQRT2) < 0.02, `${from}: rms ${rms}`);
    }
    assert.deepEqual(Array.from(resample(Float32Array.from([0.1, 0.2]), 16000, 16000)), Array.from(Float32Array.from([0.1, 0.2])));
    // 48 kHz -> 16 kHz averages groups of three samples.
    assert.deepEqual(Array.from(resample(Float32Array.from([0, 0.3, 0.6, 0.3, 0.3, 0.3]), 48000, 16000)).map(v => +v.toFixed(4)), [0.3, 0.3]);
    assert.throws(() => resample(new Float32Array(4), 0, 16000), RangeError);
});

test('downsampling attenuates frequencies above the new Nyquist limit', () => {
    const out = resample(sine(48000, 1, 12000), 48000, TARGET_RATE); // 12 kHz cannot exist at 16 kHz
    const rms = Math.sqrt(out.reduce((s, v) => s + v * v, 0) / out.length);
    assert.ok(rms < 0.5 / Math.SQRT2 / 2, `aliased energy too high: ${rms}`);
});

test('recordingToWav: stereo 48 kHz -> mono 16 kHz WAV, cut at the limit', () => {
    const left = sine(48000, 3);
    const { wav, seconds } = recordingToWav([left, left], 48000, { maxSeconds: 2 });
    const header = readWav(wav);
    assert.equal(seconds, 2);
    assert.equal(header.rate, 16000);
    assert.equal(header.channels, 1);
    assert.equal(header.dataSize, 2 * 16000 * 2);
    const { seconds: whole } = recordingToWav([left], 48000);
    assert.equal(whole, 3);
});

test('levelOf: silence is 0, a loud signal is capped at 1', () => {
    assert.equal(levelOf(new Uint8Array(256).fill(128)), 0);
    assert.equal(levelOf(Uint8Array.from({ length: 256 }, (_, i) => (i % 2 ? 255 : 0))), 1);
    const quiet = levelOf(Uint8Array.from({ length: 256 }, (_, i) => 128 + Math.round(8 * Math.sin(i / 4))));
    assert.ok(quiet > 0 && quiet < 0.5);
    assert.equal(levelOf(new Uint8Array(0)), 0);
});

test('pickRecorderType prefers Opus and falls back to the browser default', () => {
    assert.equal(pickRecorderType(() => true), 'audio/webm;codecs=opus');
    assert.equal(pickRecorderType(type => type.startsWith('audio/ogg')), 'audio/ogg;codecs=opus'); // Firefox
    assert.equal(pickRecorderType(type => type === 'audio/mp4'), 'audio/mp4'); // Safari
    assert.equal(pickRecorderType(() => false), '');
    assert.equal(pickRecorderType(() => { throw new Error('x'); }), '');
});

test('recordingName follows the MIME type', () => {
    assert.equal(recordingName('audio/wav'), 'speech.wav');
    assert.equal(recordingName('audio/ogg;codecs=opus'), 'speech.ogg');
    assert.equal(recordingName('audio/mp4'), 'speech.m4a');
    assert.equal(recordingName('audio/webm;codecs=opus'), 'speech.webm');
    assert.equal(recordingName(''), 'speech.webm');
});
