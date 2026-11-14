// Voice input (bilingual/VoiceInput.jsx) in the tutor: Chromium's fake microphone is
// recorded, encoded as 16 kHz mono WAV and sent to POST /api/ai/transcribe/ (mocked
// here - the suite never calls a live model); the transcript is appended to the
// question box and never sent. Also: a blocked microphone, and offline mode (no
// speech model on the server) with and without the browser's own speech recognition.
import { STATE, api, expect, isMobile, seededCourse, test, unique } from './fixtures.js';

test.use({
    storageState: STATE.student,
    permissions: ['microphone'],
    launchOptions: {
        executablePath: process.env.PW_CHROMIUM_PATH || undefined,
        args: ['--use-fake-ui-for-media-stream', '--use-fake-device-for-media-stream'],
    },
});

const CAPS = { available: true, reason: '', max_seconds: 120, max_bytes: 4194304, sample_rate: 16000, languages: ['auto', 'en', 'bn'] };

/** Mock GET/POST /api/ai/transcribe/; returns the list of POSTed bodies. */
async function mockTranscribe(page, { caps = CAPS, reply = { status: 200, json: { text: 'What does chlorophyll absorb?', language: 'auto', duration: 1.5, model: 'gemini-test' } } } = {}) {
    const posts = [];
    await page.route('**/api/ai/transcribe/', async (route) => {
        const request = route.request();
        if (request.method() === 'GET') return route.fulfill({ json: caps });
        posts.push(request.postDataBuffer());
        return route.fulfill({ status: reply.status, json: reply.json });
    });
    return posts;
}

/** Open a fresh tutor chat on the seeded course and return its question box and mic button. */
async function openTutor(page, testInfo) {
    const { course } = await seededCourse(page);
    const title = unique('Voice chat', testInfo);
    await api(page, 'POST', 'chats/', { course: course.id, title });
    await page.goto('/#/chat');
    await expect(page.getByRole('heading', { level: 1, name: 'Ask anything' })).toBeVisible();
    if (isMobile(testInfo)) await page.getByText(title).first().click();
    const conversation = page.getByRole('region', { name: 'Conversation' });
    const question = conversation.getByLabel('Your question');
    await expect(question).toBeEnabled();
    return { conversation, question, mic: conversation.getByRole('button', { name: 'Voice input' }) };
}

/** The WAV inside a multipart body: sample rate, channels, bits and seconds. */
function wavInfo(body) {
    const at = body.indexOf('RIFF');
    expect(at, 'the upload carries a RIFF/WAVE file').toBeGreaterThan(-1);
    expect(body.toString('latin1', at + 8, at + 12)).toBe('WAVE');
    return {
        channels: body.readUInt16LE(at + 22), rate: body.readUInt32LE(at + 24), bits: body.readUInt16LE(at + 34),
        seconds: body.readUInt32LE(at + 40) / body.readUInt32LE(at + 28),
    };
}

test('records, transcribes and appends the transcript without sending it', async ({ page }, testInfo) => {
    const posts = await mockTranscribe(page);
    const asked = [];
    page.on('request', r => { if (/\/ask/.test(r.url())) asked.push(r.url()); });
    const { conversation, question, mic } = await openTutor(page, testInfo);
    await question.fill('About plants:');

    await mic.click();
    await expect(mic).toHaveAttribute('aria-pressed', 'true');
    const timer = conversation.getByRole('timer');
    await expect(timer).toBeVisible();
    await expect(timer).toHaveAttribute('aria-label', /Recorded 0:0[1-9] of at most 2:00/, { timeout: 5000 });
    await mic.click();

    await expect(question).toHaveValue('About plants: What does chlorophyll absorb?');
    await expect(question).toBeFocused();
    await expect(mic).toHaveAttribute('aria-pressed', 'false');
    await expect(conversation.getByRole('status').filter({ hasText: 'Your words were added' })).toHaveCount(1);
    await expect(timer).toHaveCount(0);

    expect(posts).toHaveLength(1);
    const wav = wavInfo(posts[0]);
    expect(wav).toMatchObject({ channels: 1, rate: 16000, bits: 16 });
    expect(wav.seconds).toBeGreaterThan(0.6);
    expect(wav.seconds).toBeLessThan(10);
    expect(posts[0].toString('latin1')).toMatch(/name="language"\r\n\r\nauto/);
    expect(asked, 'dictation never sends the question').toEqual([]);
});

test('explains how to allow a blocked microphone', async ({ page }, testInfo) => {
    await page.addInitScript(() => {
        navigator.mediaDevices.getUserMedia = () => Promise.reject(new DOMException('Permission denied', 'NotAllowedError'));
    });
    const posts = await mockTranscribe(page);
    const { question, mic } = await openTutor(page, testInfo);
    await mic.click();
    await expect(page.getByText(/Microphone access is blocked\. Allow the microphone for this site/)).toBeVisible();
    await expect(mic).toHaveAttribute('aria-pressed', 'false');
    await expect(question).toHaveValue('');
    expect(posts).toEqual([]);
});

test('offline: the browser speech recognition takes over when the server has no model', async ({ page }, testInfo) => {
    await page.addInitScript(() => {
        // A stand-in for the Web Speech API (Chromium's own needs Google's servers).
        window.SpeechRecognition = class {
            start() {
                window.__speechLang = this.lang;
                setTimeout(() => {
                    this.onresult({ results: [[{ transcript: 'Light reactions' }]] });
                    this.onend();
                }, 200);
            }
            stop() {}
            abort() {}
        };
    });
    const posts = await mockTranscribe(page, { caps: { ...CAPS, available: false, reason: 'offline' } });
    const { question, mic } = await openTutor(page, testInfo);
    await mic.click();
    await expect(question).toHaveValue('Light reactions');
    expect(await page.evaluate(() => window.__speechLang)).toBe('en-US');
    expect(posts, 'nothing is recorded or uploaded in offline mode').toEqual([]);
});

test('offline without browser speech recognition: asks to type instead', async ({ page }, testInfo) => {
    await page.addInitScript(() => { delete window.webkitSpeechRecognition; delete window.SpeechRecognition; });
    const posts = await mockTranscribe(page, {
        reply: { status: 503, json: { error: { code: 'transcription_unavailable', reason: 'offline', message: 'x' } } },
    });
    const { question, mic } = await openTutor(page, testInfo);
    await mic.click();
    await expect(mic).toHaveAttribute('aria-pressed', 'true');
    await page.waitForTimeout(1000);
    await mic.click();
    await expect(page.getByText('Voice input needs the AI model, which is offline right now. Please type instead.')).toBeVisible();
    await expect(question).toHaveValue('');
    expect(posts).toHaveLength(1);
});
