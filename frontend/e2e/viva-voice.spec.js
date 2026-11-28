// 12b. Viva voice conversation (hands-free, voice to voice) on the showcase course (`manage.py seed_e2e`)
// with the deterministic local AI provider. speechSynthesis and SpeechRecognition are replaced by
// scripted stubs (the stub "speaks" instantly and records the texts; the recogniser says a scripted
// answer and then stays silent), the microphone is Chromium's fake device. Covers: the setup toggle
// (remembered), question spoken -> mic opens -> live transcript -> 2.5 s silence -> "Sending in 2 s" ->
// auto-send -> verdict + next question spoken -> ... -> End viva -> the result is spoken; Edit in the
// grace, Pause / Resume / Repeat / Switch to typing; the blocked microphone; the recorder path for
// browsers without Web Speech (Firefox) with /api/ai/transcribe/ mocked (the local provider has no
// speech model: 503) and its "type instead" fallback; a Bangla viva on a device without a Bangla voice.
// The hands-free journey also runs on the phone project (390 px); the rest are desktop-only.
import AxeBuilder from '@axe-core/playwright';
import { STATE, api, desktopOnly, expect, listOf, test } from './fixtures.js';

const ROOT = 'Light-dependent reactions';
const STRONG = 'The light-dependent reactions are the first stage of photosynthesis. They require chlorophyll and '
    + 'light energy. They split water, release oxygen and make ATP and NADPH for the Calvin cycle.';

test.use({
    storageState: STATE.showcaseQuiz,
    launchOptions: {
        executablePath: process.env.PW_CHROMIUM_PATH || undefined,
        args: ['--use-fake-ui-for-media-stream', '--use-fake-device-for-media-stream'],
    },
});

/** Runs in the page before the app: scripted speech in and out. */
function voiceStubs({ answers = [], deny = false, recognition = true, voices = ['en-US'], preferVoice = false }) {
    if (preferVoice) window.localStorage.setItem('sm_viva_voice', '1');
    window.__spoken = [];
    window.__answers = answers.slice();
    window.__recognition = { starts: 0, lang: '', active: new Set() };
    const synth = {
        speaking: false, pending: false, paused: false, current: null,
        getVoices: () => voices.map(lang => ({ lang, name: `Fake ${lang}`, voiceURI: lang, default: false, localService: true })),
        speak(u) {
            window.__spoken.push(u.text);
            synth.speaking = true;
            const id = setTimeout(() => { synth.speaking = false; synth.current = null; if (u.onend) u.onend({}); }, 30);
            synth.current = { u, id };
        },
        cancel() {
            const c = synth.current;
            synth.current = null;
            synth.speaking = false;
            if (c) { clearTimeout(c.id); if (c.u.onerror) c.u.onerror({ error: 'interrupted' }); }
        },
        pause() {}, resume() {}, addEventListener() {}, removeEventListener() {},
    };
    Object.defineProperty(window, 'speechSynthesis', { value: synth, configurable: true });
    window.SpeechSynthesisUtterance = class { constructor(text) { this.text = text; } };
    if (deny) navigator.mediaDevices.getUserMedia = () => Promise.reject(new DOMException('Permission denied', 'NotAllowedError'));
    if (!recognition) {
        delete window.SpeechRecognition;
        delete window.webkitSpeechRecognition;
        return;
    }
    class FakeRecognition {
        start() {
            window.__recognition.starts += 1;
            window.__recognition.lang = this.lang;
            window.__recognition.active.add(this);
            this.live = true;
            setTimeout(() => {
                if (!this.live) return;
                if (deny) { if (this.onerror) this.onerror({ error: 'not-allowed' }); if (this.onend) this.onend(); return; }
                if (this.onstart) this.onstart();
                const text = window.__answers.shift();
                if (!text) return; // silence from now on: the app's own timers decide
                const words = text.split(' ');
                let said = 0;
                const tick = () => {
                    if (!this.live) return;
                    said = Math.min(words.length, said + 6);
                    const result = [{ transcript: words.slice(0, said).join(' '), confidence: 0.9 }];
                    result.isFinal = said >= words.length;
                    if (this.onresult) this.onresult({ resultIndex: 0, results: [result] });
                    if (said < words.length) setTimeout(tick, 120);
                };
                setTimeout(tick, 150);
            }, 60);
        }
        stop() { window.__recognition.active.delete(this); if (!this.live) return; this.live = false; setTimeout(() => { if (this.onend) this.onend(); }, 20); }
        abort() { window.__recognition.active.delete(this); this.live = false; setTimeout(() => { if (this.onend) this.onend(); }, 0); }
    }
    window.SpeechRecognition = FakeRecognition;
    window.webkitSpeechRecognition = FakeRecognition;
}

const spoken = (page) => page.evaluate(() => window.__spoken.join(' '));

async function showcase(page) {
    const course = listOf(await api(page, 'GET', 'courses/?page_size=100')).find(c => c.code === 'BIO 101');
    if (!course) throw new Error('Showcase course BIO 101 is missing: run `manage.py seed_e2e`.');
    const map = await api(page, 'GET', `learner/map/?course=${course.id}`);
    return { course, concept: map.nodes.find(n => n.name === ROOT) };
}

/** Set up and start a 5-question viva on the root concept; returns the session id. */
async function startViva(page, { language = 'English', toggle = false } = {}) {
    await page.goto('/#/');
    const { course, concept } = await showcase(page);
    await page.goto(`/#/viva?course=${course.id}&topic=${concept.id}`);
    await expect(page.getByLabel('Topic')).toHaveValue(String(concept.id));
    await page.getByText(language, { exact: true }).click();
    await page.getByText('5 questions', { exact: true }).click();
    if (toggle) {
        const sw = page.getByRole('switch', { name: 'Voice conversation' });
        await expect(sw).toHaveAttribute('aria-checked', 'false');
        await sw.click();
        await expect(sw).toHaveAttribute('aria-checked', 'true');
        expect(await page.evaluate(() => window.localStorage.getItem('sm_viva_voice'))).toBe('1');
    }
    await page.getByRole('button', { name: 'Start viva' }).click();
    await expect(page).toHaveURL(/#\/viva\/\d+$/);
    return Number(page.url().match(/#\/viva\/(\d+)$/)[1]);
}

const finish = (page, id) => api(page, 'POST', `learner/viva/${id}/finish/`, {}).catch(() => null);

test.describe('viva voice conversation', () => {
    test('hands-free: question spoken, answer heard and sent by itself, feedback + next question spoken, result read aloud', async ({ page }) => {
        test.setTimeout(150_000);
        await page.addInitScript(voiceStubs, { answers: [STRONG, 'I do not know.'] });
        const id = await startViva(page, { toggle: true });
        const voice = page.getByTestId('viva-voice');
        const status = page.getByTestId('viva-voice-status');
        const turns = page.getByTestId('viva-turn');

        // The examiner speaks question 1 (the Start click was the gesture), then listens by itself.
        await expect.poll(() => spoken(page)).toContain('Question 1.');
        await expect.poll(() => spoken(page)).toContain(ROOT);
        await expect(page.getByRole('switch', { name: 'Voice conversation' })).toHaveAttribute('aria-checked', 'true');
        await expect(page.getByLabel('Your answer', { exact: true })).toHaveCount(0);
        await expect(page.getByTestId('viva-voice-transcript')).toContainText('first stage of photosynthesis');
        expect(await page.evaluate(() => window.__recognition.lang)).toBe('en-US');

        // 2.5 s of silence -> "Sending in 2 s - tap to edit" -> sent as a spoken answer.
        await expect(page.getByTestId('viva-voice-grace')).toBeVisible({ timeout: 10_000 });
        await expect(status).toHaveText('Sending in 2 s');
        await expect(turns.first().locator('[data-band="strong"]')).toBeVisible({ timeout: 30_000 });
        await expect(turns.first()).toContainText('spoken');
        await expect(page.getByTestId('viva-room').getByText('Question 2 of 5')).toBeVisible();
        // ... and the examiner says the verdict (the reaction's first sentence) and asks question 2.
        const firstSentence = (text) => text.replace(/\s+/g, ' ').trim().split(/(?<=[.!?])\s+/)[0];
        const judged = (await api(page, 'GET', `learner/viva/${id}/`)).turns[0];
        await expect.poll(() => spoken(page)).toContain(firstSentence(judged.reaction));
        await expect.poll(() => spoken(page)).toContain('Question 2.');

        // A weak answer ("I do not know."): the examiner gives the hint and asks again (all spoken).
        await expect(turns).toHaveCount(3, { timeout: 40_000 });
        await expect(turns.nth(2)).toHaveAttribute('data-turn', 'retry');
        const retry = (await api(page, 'GET', `learner/viva/${id}/`)).current;
        await expect.poll(() => spoken(page)).toContain(retry.question);
        if (retry.hint) await expect.poll(() => spoken(page)).toContain(firstSentence(retry.hint));

        // The room in voice mode (listening, nothing said): no serious WCAG violations, nothing wider than the screen.
        await expect(voice).toHaveAttribute('data-phase', 'listening');
        await expect(status).toHaveText('Listening - answer aloud');
        const scan = await new AxeBuilder({ page }).include('[data-testid="viva-voice"]').withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa']).analyze();
        expect(scan.violations.filter(v => ['serious', 'critical'].includes(v.impact)).map(v => v.id)).toEqual([]);
        expect(await page.evaluate(() => document.scrollingElement.scrollWidth <= window.innerWidth)).toBe(true);

        // Repeat question / Pause / Resume.
        await expect(voice).toHaveAttribute('data-phase', 'listening');
        const before = (await page.evaluate(() => window.__spoken.length));
        await page.getByTestId('viva-voice-repeat').click();
        await expect.poll(() => page.evaluate(() => window.__spoken.length)).toBeGreaterThan(before);
        await expect(voice).toHaveAttribute('data-phase', 'listening');
        await page.getByTestId('viva-voice-pause').click();
        await expect(voice).toHaveAttribute('data-phase', 'paused');
        await expect(status).toHaveText('Paused');
        await expect(page.getByTestId('viva-voice-live')).toContainText('Paused');
        const starts = await page.evaluate(() => window.__recognition.starts);
        await page.getByRole('button', { name: 'Resume' }).click();
        await expect(voice).toHaveAttribute('data-phase', 'listening');
        await expect.poll(() => page.evaluate(() => window.__recognition.starts)).toBeGreaterThan(starts);

        // End viva: the scorecard reads the result and the top thing to revise aloud.
        await page.getByTestId('viva-room').getByRole('button', { name: 'End viva' }).click();
        await page.getByRole('alertdialog').getByRole('button', { name: 'End viva' }).click();
        await expect(page.getByTestId('viva-scorecard')).toBeVisible();
        await expect(page.getByTestId('viva-voice-summary')).toBeVisible();
        await expect.poll(() => spoken(page)).toMatch(/The viva is over\. (Your overall score is \d+ out of 100|No answer could be judged)/);
        await expect.poll(() => spoken(page)).toMatch(/The main thing to revise is .+\.|Nothing stands out to revise/);
    });

});

// The other paths once (desktop): every journey starts a viva (RATE_LIMIT_VIVA_START per user).
test.describe('viva voice conversation: editing, keys and fallbacks', () => {
    desktopOnly();

    test('Edit in the grace puts the words in the answer box; Space, Escape and Switch to typing', async ({ page }) => {
        test.setTimeout(120_000);
        await page.addInitScript(voiceStubs, { answers: ['Chlorophyll absorbs light energy'], preferVoice: true });
        const id = await startViva(page);
        const voice = page.getByTestId('viva-voice');
        await expect(page.getByRole('switch', { name: 'Voice conversation' })).toHaveAttribute('aria-checked', 'true');
        await expect(page.getByTestId('viva-voice-grace')).toBeVisible({ timeout: 15_000 });
        await page.getByTestId('viva-voice-edit').click();
        await expect(voice).toHaveAttribute('data-phase', 'editing');
        const answer = page.getByLabel('Your answer', { exact: true });
        await expect(answer).toHaveValue('Chlorophyll absorbs light energy');
        await answer.fill('Chlorophyll absorbs light energy and water is split.');
        const sent = page.waitForRequest(r => r.url().includes(`/learner/viva/${id}/answer/`) && r.method() === 'POST');
        await page.getByRole('button', { name: 'Submit answer' }).click();
        expect((await sent).postDataJSON()).toMatchObject({ text: 'Chlorophyll absorbs light energy and water is split.', input_mode: 'voice' });
        // The examiner speaks the feedback, then listens again by itself.
        await expect(voice).toHaveAttribute('data-phase', 'listening', { timeout: 30_000 });

        // Escape pauses, Space (outside a control) on "listening" ends the answer: nothing heard -> says so.
        await page.locator('h1').click();
        await page.keyboard.press('Escape');
        await expect(voice).toHaveAttribute('data-phase', 'paused');
        await page.getByRole('button', { name: 'Resume' }).click();
        await expect(voice).toHaveAttribute('data-phase', 'listening');
        await page.locator('h1').click();
        await page.keyboard.press('Space');
        await expect(voice).toHaveAttribute('data-phase', 'paused');
        await expect(page.getByTestId('viva-voice-notice')).toHaveText('I did not hear anything. Press Resume when you are ready.');

        // Switch to typing (remembered), and back to voice from the room's switch.
        await page.getByTestId('viva-voice-typing').click();
        await expect(page.getByTestId('viva-voice')).toHaveCount(0);
        await expect(answer).toBeVisible();
        const sw = page.getByRole('switch', { name: 'Voice conversation' });
        await expect(sw).toHaveAttribute('aria-checked', 'false');
        expect(await page.evaluate(() => window.localStorage.getItem('sm_viva_voice'))).toBe('0');
        const before = await page.evaluate(() => window.__spoken.length);
        await sw.click();
        await expect(sw).toHaveAttribute('aria-checked', 'true');
        await expect.poll(() => page.evaluate(() => window.__spoken.length)).toBeGreaterThan(before);
        await expect(voice).toHaveAttribute('data-phase', 'listening');
        await finish(page, id);
    });

    test('a blocked microphone falls back to typing with a clear message', async ({ page }) => {
        await page.addInitScript(voiceStubs, { deny: true, preferVoice: true });
        const id = await startViva(page);
        const fallback = page.getByTestId('viva-voice-fallback');
        await expect(fallback).toHaveAttribute('data-notice', 'denied');
        await expect(fallback).toContainText('The microphone is blocked');
        await expect(page.getByLabel('Your answer', { exact: true })).toBeVisible();
        await expect(page.getByRole('switch', { name: 'Voice conversation' })).toHaveAttribute('aria-checked', 'false');
        await expect.poll(() => spoken(page)).toContain(ROOT); // the question was still asked aloud
        await finish(page, id);
    });

    test('without Web Speech (Firefox) the answer is recorded and transcribed; a 503 means "type instead"', async ({ page }) => {
        test.setTimeout(120_000);
        await page.addInitScript(voiceStubs, { recognition: false, preferVoice: true });
        const uploads = [];
        let available = true;
        await page.route('**/api/ai/transcribe/', async (route) => {
            if (route.request().method() === 'GET') return route.fulfill({ json: { available: true, max_seconds: 120 } });
            uploads.push((route.request().postDataBuffer() || Buffer.alloc(0)).length);
            if (!available) return route.fulfill({ status: 503, json: { error: { code: 'unavailable', reason: 'offline', message: 'No speech model.' } } });
            return route.fulfill({ json: { text: STRONG, duration: 6.2, language: 'en' } });
        });
        const id = await startViva(page);
        const voice = page.getByTestId('viva-voice');
        // The fake microphone beeps (the level check may hear it as speech): tap Done talking.
        const doneTalking = () => page.getByRole('button', { name: 'Done talking' }).click({ timeout: 5_000 }).catch(() => {});
        await expect(page.getByTestId('viva-voice-status')).toHaveText(/Listening/, { timeout: 15_000 });
        await doneTalking();
        await expect.poll(() => uploads.length).toBe(1);
        expect(uploads[0]).toBeGreaterThan(1000); // a real recording (16 kHz WAV) was sent
        await expect(page.getByTestId('viva-voice-transcript')).toContainText('first stage of photosynthesis');
        await expect(page.getByTestId('viva-turn').first().locator('[data-band="strong"]')).toBeVisible({ timeout: 30_000 });
        await expect.poll(() => spoken(page)).toContain('Question 2.');

        available = false;
        await expect(voice).toHaveAttribute('data-phase', 'listening', { timeout: 15_000 });
        await expect(page.getByTestId('viva-voice-status')).toHaveText(/Listening/);
        await doneTalking();
        const fallback = page.getByTestId('viva-voice-fallback');
        await expect(fallback).toHaveAttribute('data-notice', 'unavailable');
        await expect(fallback).toHaveText('Voice answers are not available right now. Type your answer instead.');
        await expect(page.getByLabel('Your answer', { exact: true })).toBeVisible();
        await finish(page, id);
    });

    test('a Bangla viva on a device without a Bangla voice says so once and still listens in Bangla', async ({ page }) => {
        await page.addInitScript(voiceStubs, { preferVoice: true, voices: ['en-US'] });
        const id = await startViva(page, { language: 'বাংলা' });
        await expect(page.getByTestId('viva-voice-novoice')).toBeVisible();
        await expect(page.getByTestId('viva-voice')).toHaveAttribute('data-phase', 'listening');
        await expect(page.getByTestId('viva-turn').first()).toContainText(/[\u0980-\u09FF]/);
        expect(await page.evaluate(() => window.__recognition.lang)).toBe('bn-BD');
        expect(await spoken(page)).toBe(''); // an English voice never reads Bangla

        // Leaving the exam room while listening closes the microphone.
        expect(await page.evaluate(() => window.__recognition.active.size)).toBe(1);
        await page.evaluate(() => { window.location.hash = '#/'; });
        await expect(page.getByTestId('viva-voice')).toHaveCount(0);
        await expect.poll(() => page.evaluate(() => window.__recognition.active.size)).toBe(0);
        await finish(page, id);
    });
});
