// 14. "Solve the questions of the attached PDF" (apps/api/chat_solve.py): the tutor reads the
// uploaded paper itself and works its questions out. The e2e server runs offline, so the
// stream is a page.route fixture (the server side is covered by apps/api/tests_solve.py):
//   * while the model reads: "Reading <paper> (3 pages) and working out its questions…";
//   * the worked answer renders its "###"/"####" headings as headings and drops "---"
//     rules, says it was worked out by the AI (not quoted), links the paper, and offers no
//     "Videos on this" and no sentence check; axe;
//   * a busy model is a toast with the question put back, not an answer.
import AxeBuilder from '@axe-core/playwright';
import { STATE, api, expect, seededCourse, test, unique } from './fixtures.js';

const QUESTION = 'solve all the question by your self and teach me';
const DOC = '8b5ea056-2a7c-4c28-b7f0-e2e07b8cfc5c';
const SOLUTION = [
    '### বহুনির্বাচনি প্রশ্ন (MCQs)\n\n',
    '### 1. Which of the following is cyclic but not symmetric?\n',
    'Tests the definitions of cyclic and symmetric expressions.\n',
    '**(গ) a²b + b²c + c²a**\n\n---\n\n',
    '#### খ) If (x + 2) is a factor of P(x), find the value of a.\n',
    'Since (x + 2) is a factor, P(−2) = 0, so a = 2.\n**a = 2**\n\n',
    // A model that writes LaTeX anyway: shown as a textbook prints it (src/lib/mathText.js).
    'D is the midpoint, so its position vector is \\frac{\\vec{a} + \\vec{b}}{2} and \\sqrt{16 - x^2} needs x^2 \\leq 16.\n',
].join('');

let seq = 0;
const created = [];
const message = (fields) => ({
    id: `00000000-0000-0000-0001-${String(++seq).padStart(12, '0')}`, role: 'assistant', content: '',
    answer_status: 'solution', answer_style: 'simple', language: 'en', metadata: {}, web_results: [], citations: [],
    created_at: new Date().toISOString(), ...fields,
});
const sse = (events) => events.map(e => `data: ${JSON.stringify(e)}\n\n`).join('');
const solving = { document: DOC, title: 'Math_Model_Question_50marks.pdf', pages: 3, reads: 'file' };

async function openChat(page, testInfo) {
    const { course } = await seededCourse(page);
    const chat = await api(page, 'POST', 'chats/', { course: course.id, title: unique('Solve chat', testInfo) });
    await page.goto('/#/chat');
    await expect(page.getByRole('heading', { level: 1, name: 'Ask anything' })).toBeVisible();
    await page.getByRole('button', { name: chat.title }).first().click();
    // The chat is deleted when the test ends (the seeded student is shared by every spec).
    created.push(chat.id);
    return page.getByRole('region', { name: 'Conversation' });
}

async function ask(conversation, question) {
    await conversation.getByLabel('Your question').fill(question);
    await conversation.getByRole('button', { name: 'Send question' }).click();
}

test.describe('the tutor solves an uploaded paper', () => {
    test.use({ storageState: STATE.student });
    test.skip(({ isMobile }) => isMobile, 'the chat journeys run on desktop');
    test.afterEach(async ({ page }) => {
        await page.unrouteAll({ behavior: 'ignoreErrors' });
        while (created.length) await api(page, 'DELETE', `chats/${created.pop()}/`).catch(() => {});
    });

    test('reads the paper, works the questions out and says the working is the AI\'s', async ({ page }, testInfo) => {
        await page.route('**/ask_stream/', async route => {
            const answer = message({ content: SOLUTION, model_used: 'gemini', metadata: { intent: 'solve', solve: { ...solving, truncated: false, cut: '' } } });
            await route.fulfill({
                status: 200, contentType: 'text/event-stream',
                body: sse([{ solving }, ...SOLUTION.match(/\S+\s*/g).map(token => ({ token })),
                    { done: true, question: message({ role: 'user', content: QUESTION, answer_status: '' }), answer,
                      session_id: 'fixture', not_found: false, web_search_available: false, verifying: false }]),
            });
        });
        const conversation = await openChat(page, testInfo);
        await ask(conversation, QUESTION);
        const line = conversation.getByTestId('solve-line').last();
        await expect(line).toContainText('Worked out from Math_Model_Question_50marks.pdf by the AI, not quoted from it');
        await expect(line.getByRole('link', { name: 'Math_Model_Question_50marks.pdf' })).toHaveAttribute('href', `#/read/${DOC}`);
        // Markdown headings render as text, not as "###"/"####" or a "---" line.
        await expect(conversation.getByText('1. Which of the following is cyclic but not symmetric?')).toBeVisible();
        await expect(conversation.getByText('খ) If (x + 2) is a factor of P(x), find the value of a.')).toBeVisible();
        await expect(conversation.getByText(/^#{2,}/)).toHaveCount(0);
        await expect(conversation.getByText('---', { exact: true })).toHaveCount(0);
        await expect(conversation.getByText('D is the midpoint, so its position vector is (a⃗ + b⃗)/2 and √(16 - x²) needs x² ≤ 16.')).toBeVisible();
        await expect(conversation.getByText(/\\frac|\\vec|\\sqrt/)).toHaveCount(0);
        await expect(conversation.getByTestId('videos-on-this')).toHaveCount(0);
        const scan = await new AxeBuilder({ page }).include('[aria-label="Conversation"]').withTags(['wcag2a', 'wcag2aa']).analyze();
        expect(scan.violations.filter(v => ['serious', 'critical'].includes(v.impact)).map(v => v.id)).toEqual([]);
    });

    test('while the model reads, the paper and its page count are named', async ({ page }, testInfo) => {
        await page.route('**/ask_stream/', route => route.fulfill({
            status: 200, contentType: 'text/event-stream', body: sse([{ solving }]),
        }));
        const conversation = await openChat(page, testInfo);
        // The fixture's stream ends without "done", so the chat reloads from the server:
        // hold that reload to look at the bubble the student sees while the model reads.
        let release;
        const held = new Promise(resolve => { release = resolve; });
        await page.route('**/api/chats/*/', async route => {
            if (route.request().method() === 'GET') await held;
            await route.continue();
        });
        await ask(conversation, QUESTION);
        await expect(conversation.getByTestId('solve-line').last())
            .toContainText('Reading Math_Model_Question_50marks.pdf (3 pages) and working out its questions');
        release();
    });

    test('a busy model is a message to try again, with the question kept', async ({ page }, testInfo) => {
        const busy = 'Solving the questions needs the AI model, and it is busy right now. Please try again in a minute.';
        await page.route('**/ask_stream/', route => route.fulfill({
            status: 200, contentType: 'text/event-stream',
            body: sse([{ solving }, { error: { code: 'solve_unavailable', message: busy } }]),
        }));
        const conversation = await openChat(page, testInfo);
        await ask(conversation, QUESTION);
        await expect(page.getByText(busy)).toBeVisible();
        await expect(conversation.getByLabel('Your question')).toHaveValue(QUESTION);
    });
});
