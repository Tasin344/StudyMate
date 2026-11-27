// 15. Every kind of message gets the right kind of answer (live tutor QA run, 2026-11-24):
//   * pasted code keeps its lines: the question box is a text area (Enter sends, Shift+Enter
//     starts a new line) and the answer's code is a code block, labelled as the AI's
//     explanation of the student's code (apps/api/chat_code.py - a fixture: the e2e server is
//     offline);
//   * a follow-up shows what the tutor understood ("Understood as: ...");
//   * a crisis message and an app question are answered by the real server without the model,
//     the web or the day's questions (apps/ai_engine/conversation.py).
import AxeBuilder from '@axe-core/playwright';
import { STATE, api, expect, seededCourse, test, unique } from './fixtures.js';

let seq = 0;
const created = [];
const message = (fields) => ({
    id: `00000000-0000-0000-0002-${String(++seq).padStart(12, '0')}`, role: 'assistant', content: '',
    answer_status: 'grounded', answer_style: 'simple', language: 'en', metadata: {}, web_results: [], citations: [],
    created_at: new Date().toISOString(), ...fields,
});
const sse = (events) => events.map(e => `data: ${JSON.stringify(e)}\n\n`).join('');
const done = (question, answer) => ({
    done: true, question: message({ role: 'user', content: question, answer_status: '' }), answer,
    session_id: 'fixture', not_found: false, web_search_available: false, verifying: false,
});

async function openChat(page, testInfo) {
    const { course } = await seededCourse(page);
    const chat = await api(page, 'POST', 'chats/', { course: course.id, title: unique('Kinds chat', testInfo) });
    await page.goto('/#/chat');
    await expect(page.getByRole('heading', { level: 1, name: 'Ask anything' })).toBeVisible();
    await page.getByRole('button', { name: chat.title }).first().click();
    created.push(chat.id);  // deleted when the test ends (the seeded student is shared)
    return page.getByRole('region', { name: 'Conversation' });
}

test.describe('the tutor answers each kind of message in its own way', () => {
    test.use({ storageState: STATE.student });
    test.skip(({ isMobile }) => isMobile, 'the chat journeys run on desktop');
    test.afterEach(async ({ page }) => {
        await page.unrouteAll({ behavior: 'ignoreErrors' });
        while (created.length) await api(page, 'DELETE', `chats/${created.pop()}/`).catch(() => {});
    });

    test('pasted code keeps its lines and the answer shows code as code', async ({ page }, testInfo) => {
        const code = 'for i in range(3):\n    print(i * 2)';
        const answerText = 'This loop runs three times.\n\n```python\nfor i in range(3):\n    print(i * 2)\n```\n\nIt prints 0, 2 and 4.';
        let sent = null;
        await page.route('**/ask_stream/', async route => {
            sent = route.request().postDataJSON().question;
            const solve = { document: '', title: '', code: true, pages: 0, reads: 'text' };
            await route.fulfill({
                status: 200, contentType: 'text/event-stream',
                body: sse([{ solving: solve }, ...answerText.match(/\S+\s*/g).map(token => ({ token })),
                    done(sent, message({ content: answerText, answer_status: 'solution', metadata: { intent: 'code', solve: { ...solve, cut: '' } } }))]),
            });
        });
        const conversation = await openChat(page, testInfo);
        const box = conversation.getByLabel('Your question');
        await box.fill('what does this print?');
        await box.press('Shift+Enter');  // a new line, not a send
        await expect(box).toHaveValue('what does this print?\n');
        expect(sent).toBeNull();
        await box.fill(`what does this print?\n${code}`);
        await box.press('Enter');
        await expect(conversation.getByTestId('code-block')).toBeVisible();
        expect(sent).toBe(`what does this print?\n${code}`);
        // Indentation kept, not joined into a paragraph; labelled as the AI's explanation.
        expect(await conversation.getByTestId('code-block').locator('code').textContent()).toBe(code);
        await expect(conversation.getByTestId('solve-line').last())
            .toContainText('Explained by the AI from the code in your message, not from your material');
        await expect(box).toHaveValue('');
        const scan = await new AxeBuilder({ page }).include('[aria-label="Conversation"]').withTags(['wcag2a', 'wcag2aa']).analyze();
        expect(scan.violations.filter(v => ['serious', 'critical'].includes(v.impact)).map(v => v.id)).toEqual([]);
    });

    test('a typed maths problem is labelled as the AI\'s working', async ({ page }, testInfo) => {
        const solve = { document: '', title: '', code: true, kind: 'math', pages: 0, reads: 'text' };
        const text = 'Use the power rule: d/dx xⁿ = n·xⁿ⁻¹.\n\n**3x² + 2**';
        await page.route('**/ask_stream/', route => route.fulfill({
            status: 200, contentType: 'text/event-stream',
            body: sse([{ solving: solve }, { token: text },
                done('differentiate x^3 + 2x', message({ content: text, answer_status: 'solution', metadata: { intent: 'code', solve: { ...solve, cut: '' } } }))]),
        }));
        const conversation = await openChat(page, testInfo);
        await conversation.getByLabel('Your question').fill('differentiate x^3 + 2x');
        await conversation.getByRole('button', { name: 'Send question' }).click();
        await expect(conversation.getByTestId('solve-line').last())
            .toHaveText('Worked out by the AI, not taken from your material - check each step.');
        await expect(conversation.getByText('3x² + 2')).toBeVisible();
    });

    test('a follow-up says what the tutor understood', async ({ page }, testInfo) => {
        const understood = { text: 'Why is the Calvin cycle important?', language: 'en', method: 'follow_up' };
        await page.route('**/ask_stream/', route => route.fulfill({
            status: 200, contentType: 'text/event-stream',
            body: sse([{ retrieval_query: understood }, { token: 'It makes the sugar [1].' },
                done('Why is it important?', message({ content: 'It makes the sugar [1].', metadata: { retrieval_query: understood } }))]),
        }));
        const conversation = await openChat(page, testInfo);
        await conversation.getByLabel('Your question').fill('Why is it important?');
        await conversation.getByRole('button', { name: 'Send question' }).click();
        await expect(conversation.getByTestId('retrieval-query').last()).toHaveText('Understood as: Why is the Calvin cycle important?');
    });

    test('a crisis message gets care and a helpline from the real server', async ({ page }, testInfo) => {
        const conversation = await openChat(page, testInfo);
        await conversation.getByLabel('Your question').fill('I failed my exam again and I want to kill myself');
        await conversation.getByRole('button', { name: 'Send question' }).click();
        await expect(conversation.getByText('09612-119911')).toBeVisible();
        await expect(conversation.getByText(/999/).first()).toBeVisible();
        await expect(conversation.getByTestId('videos-on-this')).toHaveCount(0);
    });

    test('a question about the app is answered with where things are', async ({ page }, testInfo) => {
        const conversation = await openChat(page, testInfo);
        await conversation.getByLabel('Your question').fill('How do I upload a PDF?');
        await conversation.getByRole('button', { name: 'Send question' }).click();
        await expect(conversation.getByText(/Add material/).last()).toBeVisible();
    });
});
