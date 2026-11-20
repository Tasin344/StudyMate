// 13. Tutor answers from the web (apps/api/chat_web.py). The e2e server runs with web
// search off (WEB_SEARCH_ENABLED=0, as in CI) and offline AI, so the tutor's stream
// is a page.route fixture here - never the network:
//   * a question the material does not answer: "Searching/Searched the web for ...",
//     the answer labelled "From the web — not your course material", and the web
//     results it cites as numbered links that open in a new tab; axe;
//   * strict mode: a not-found answer offers "Search the web", which asks the same
//     question again with web_search: true;
//   * a {reset} event clears a streamed refusal before the web answer.
// The real server (web search off) still answers with a plain not-found reply.
import AxeBuilder from '@axe-core/playwright';
import { STATE, api, expect, seededCourse, test, unique } from './fixtures.js';

const QUESTION = 'who is the pm of bd right now?';
const RESULTS = [
    { title: 'Prime Minister of Bangladesh - Wikipedia', url: 'https://en.wikipedia.org/wiki/Prime_Minister_of_Bangladesh',
      snippet: 'Tarique Rahman is the current prime minister of Bangladesh, in office since 17 February 2026.', source: 'web' },
    { title: 'Unrelated page the answer does not cite', url: 'https://example.com/unrelated', snippet: 'Something else.', source: 'web' },
];
const WEB_TEXT = 'Tarique Rahman is the prime minister of Bangladesh, in office since 17 February 2026 [1].';
// The answer's "[1]" is rendered as a superscript citation, so the sentence is matched without it.
const WEB_SHOWN = /Tarique Rahman is the prime minister of Bangladesh, in office since 17 February 2026/;

let seq = 0;
const message = (fields) => ({
    id: `00000000-0000-0000-0000-${String(++seq).padStart(12, '0')}`, role: 'assistant', content: '',
    answer_status: 'grounded', answer_style: 'simple', language: 'en', metadata: {}, web_results: [], citations: [],
    created_at: new Date().toISOString(), ...fields,
});
const webAnswer = () => message({
    content: WEB_TEXT, answer_status: 'web_source', web_results: RESULTS,
    metadata: { web: { query: QUESTION, found: true } },
});
const done = (answer) => ({
    done: true, question: message({ role: 'user', content: QUESTION, answer_status: '' }), answer,
    session_id: 'fixture', not_found: answer.answer_status === 'not_found', web_search_available: true, verifying: false,
});
const sse = (events) => events.map(e => `data: ${JSON.stringify(e)}\n\n`).join('');

async function openChat(page, testInfo) {
    const { course } = await seededCourse(page);
    const chat = await api(page, 'POST', 'chats/', { course: course.id, title: unique('Web chat', testInfo) });
    await page.goto('/#/chat');
    await expect(page.getByRole('heading', { level: 1, name: 'Ask anything' })).toBeVisible();
    await page.getByRole('button', { name: chat.title }).first().click();
    return page.getByRole('region', { name: 'Conversation' });
}

async function ask(conversation, question) {
    await conversation.getByLabel('Your question').fill(question);
    await conversation.getByRole('button', { name: 'Send question' }).click();
}

test.describe('tutor answers from the web', () => {
    test.use({ storageState: STATE.student });
    test.skip(({ isMobile }) => isMobile, 'the chat journeys run on desktop');

    test('a question the material does not answer is answered from the web, labelled, with its sources', async ({ page }, testInfo) => {
        const bodies = [];
        await page.route('**/api/chats/*/ask_stream/', async (route) => {
            bodies.push(route.request().postDataJSON());
            await route.fulfill({
                status: 200, contentType: 'text/event-stream',
                body: sse([{ web_search: { query: QUESTION } }, { token: 'Tarique Rahman ' }, { token: 'is the prime minister [1].' },
                           done(webAnswer())]),
            });
        });
        await page.goto('/#/');
        const conversation = await openChat(page, testInfo);
        await ask(conversation, QUESTION);

        await expect(conversation.getByTestId('web-answer-badge')).toHaveText('From the web — not your course material');
        await expect(conversation.getByTestId('web-search-line')).toHaveText(`Searched the web for “${QUESTION}”`);
        await expect(conversation.getByText(WEB_SHOWN)).toBeVisible();
        const sources = conversation.getByTestId('web-sources');
        const link = sources.getByRole('link', { name: 'Prime Minister of Bangladesh - Wikipedia (opens in a new tab)' });
        await expect(link).toHaveAttribute('href', RESULTS[0].url);
        await expect(link).toHaveAttribute('target', '_blank');
        await expect(link).toHaveAttribute('rel', /noopener/);
        await expect(sources.getByText('en.wikipedia.org')).toBeVisible();
        // Only the results the answer cites are listed.
        await expect(sources.getByRole('listitem')).toHaveCount(1);
        expect(bodies[0].web_search).toBeUndefined();

        const results = await new AxeBuilder({ page }).include('[aria-label="Conversation"]').analyze();
        const serious = results.violations.filter(v => ['serious', 'critical'].includes(v.impact));
        expect(serious.map(v => `${v.id}: ${v.nodes.map(n => n.target.join(' ')).join(', ')}`)).toEqual([]);
    });

    test('strict mode: a not-found answer offers "Search the web", which asks again from the web', async ({ page }, testInfo) => {
        const bodies = [];
        await page.route('**/api/chats/*/ask_stream/', async (route) => {
            const body = route.request().postDataJSON();
            bodies.push(body);
            const events = body.web_search
                ? [{ web_search: { query: QUESTION } }, { token: WEB_TEXT }, done(webAnswer())]
                : [{ token: 'This answer was not found in your uploaded material for this course.' },
                   done(message({ answer_status: 'not_found', metadata: { web: { offer: true } },
                                  content: 'This answer was not found in your uploaded material for this course. Strict mode keeps the tutor to your material; use “Search the web” to look it up online — web answers are marked as external sources.' }))];
            await route.fulfill({ status: 200, contentType: 'text/event-stream', body: sse(events) });
        });
        await page.goto('/#/');
        const conversation = await openChat(page, testInfo);
        await ask(conversation, QUESTION);

        const button = conversation.getByRole('button', { name: 'Search the web' });
        await expect(button).toBeVisible();
        await expect(conversation.getByTestId('web-answer-badge')).toHaveCount(0);
        await button.click();
        await expect(conversation.getByTestId('web-answer-badge')).toBeVisible();
        expect(bodies.map(b => [b.question, !!b.web_search])).toEqual([[QUESTION, false], [QUESTION, true]]);
        await expect(conversation.getByText(WEB_SHOWN)).toBeVisible();
    });

    test('a streamed refusal is cleared before the web answer', async ({ page }, testInfo) => {
        await page.route('**/api/chats/*/ask_stream/', async (route) => {
            await route.fulfill({
                status: 200, contentType: 'text/event-stream',
                body: sse([{ token: 'NOT_FOUND_IN_MATERIAL' }, { reset: true }, { web_search: { query: QUESTION } },
                           { token: WEB_TEXT }, done(webAnswer())]),
            });
        });
        await page.goto('/#/');
        const conversation = await openChat(page, testInfo);
        await ask(conversation, QUESTION);
        await expect(conversation.getByText(WEB_SHOWN)).toBeVisible();
        await expect(conversation.getByText('NOT_FOUND_IN_MATERIAL')).toHaveCount(0);
    });

    test('with web search off (the e2e server) the tutor still says plainly that the material has no answer', async ({ page }, testInfo) => {
        await page.goto('/#/');
        const conversation = await openChat(page, testInfo);
        await ask(conversation, 'search the web and tell me who is the pm of bd right now');
        await expect(conversation.getByText(/not found in your uploaded material/)).toBeVisible({ timeout: 30_000 });
        await expect(conversation.getByTestId('web-answer-badge')).toHaveCount(0);
        await expect(conversation.getByRole('button', { name: 'Search the web' })).toHaveCount(0);
    });
});
