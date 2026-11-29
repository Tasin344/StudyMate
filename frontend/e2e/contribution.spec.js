// 8. The three contributions (docs/superpowers/specs/2026-11-13-novel-contributions-design.md) on the
// showcase course ("BIO 101 - Photosynthesis", rebuilt by `manage.py seed_e2e` with a ten-day history
// whose mistakes trace back to the light-dependent reactions), with the deterministic local AI provider:
// the learner model on the concept map, the self-checking tutor and Bangla-English study.
// The course is seeded twice: e2e_showcase is only looked at (its map stays as seeded), e2e_showcase_quiz
// takes the live demo quiz (its mastery moves on every run, so those checks hold for any number of runs).
// What needs a real model (a Bangla answer text, a model judging a sentence "not in your material") is
// checked through the parts the local provider does produce, or through the UI with a recorded verdict;
// the server-side behaviour behind it has Django tests.
import { STATE, api, desktopOnly, expect, isMobile, showcaseCourse, test, unique } from './fixtures.js';

test.use({ storageState: STATE.showcase });

const ROOT = 'Light-dependent reactions';

/**
 * The live demo quiz (apps/learner/showcase/seed.py DEMO_ANSWERS): the three Calvin-cycle questions
 * answered wrong, the carbon-fixation and RuBisCO questions right.
 */
const DEMO_ANSWERS = [
    'It only runs at night',
    'One oxygen atom',
    'The water supply',
    'RuBP',
    'It attaches carbon dioxide to RuBP',
];

test.describe('learner model on the concept map', () => {
    test('the map shows the concepts of the material with mastery labels and the root cause', async ({ page }, testInfo) => {
        await page.goto('/#/');
        const { course } = await showcaseCourse(page);
        await page.goto(`/#/knowledge-map?course=${course.id}`);
        await expect(page.getByRole('heading', { level: 1, name: 'Your concept map' })).toBeVisible();
        await expect(page.getByRole('heading', { name: `Fix ${ROOT} first` })).toBeVisible();
        await expect(page.getByText(/You missed \d+ questions? about Calvin cycle/)).toBeVisible();

        if (!isMobile(testInfo)) {
            // Map view: every concept is a node named "<mastery> mastery: <name>, <band>".
            await expect(page.getByRole('button', { name: new RegExp(`^\\d+% mastery: ${ROOT}, Weak$`) })).toBeVisible();
            await expect(page.getByRole('button', { name: /^\d+% mastery: Chlorophyll, Mastered$/ })).toBeVisible();
        }

        await page.getByRole('tablist', { name: 'View' }).getByRole('tab', { name: 'List' }).click();
        const table = page.getByRole('table', { name: 'Concepts with their mastery and prerequisites' });
        await expect(table).toBeVisible();
        await expect(table.getByRole('row', { name: new RegExp(`^${ROOT}`) })).toContainText('Weak');
        // Before the demo quiz the student thinks the Calvin cycle is going fine.
        const calvin = table.getByRole('row', { name: /^Calvin cycle/ });
        await expect(calvin).toContainText('Learning');
        if (!isMobile(testInfo)) await expect(calvin).toContainText(ROOT); // "Builds on" (hidden on phones)
        await expect(table.getByRole('row', { name: /^Chlorophyll/ })).toContainText('Mastered');
        await expect(table.getByRole('row', { name: /^Limiting factor/ })).toContainText('Not tested yet');
    });

    test('the dashboard says what to fix next', async ({ page }) => {
        await page.goto('/#/');
        const focus = page.locator('section', { hasText: 'Focus next' }).last();
        await expect(focus).toBeVisible();
        await expect(focus).toContainText(ROOT);
    });
});

test.describe('learner model: the live demo quiz', () => {
    // Desktop and phone each take the demo quiz on their own seeded account (it moves mastery once).
    test.use({ storageState: async ({ isMobile: phone }, use) => use(phone ? STATE.showcaseQuizMobile : STATE.showcaseQuiz) });

    test('failing the Calvin-cycle questions moves the map, blames the light reactions and opens a repair session', async ({ page }) => {
        await page.goto('/#/');
        const { course, quiz } = await showcaseCourse(page);
        await page.goto(`/#/quizzes/${quiz('Calvin cycle check').id}`);
        await expect(page.getByRole('heading', { level: 1, name: 'Calvin cycle check' })).toBeVisible();
        const questions = page.locator('fieldset');
        await expect(questions).toHaveCount(DEMO_ANSWERS.length);
        for (let i = 0; i < DEMO_ANSWERS.length; i += 1) {
            await questions.nth(i).locator('label.quiz-option', { hasText: DEMO_ANSWERS[i] }).click();
        }
        await expect(page.getByText('5 of 5 questions answered')).toBeVisible();
        await page.getByRole('button', { name: 'Submit answers' }).click();

        // Mastery before -> after for the concepts of the quiz (and, inferred, what they build on).
        const changed = page.locator('section', { has: page.getByRole('heading', { name: 'Your concept map changed' }) }).last();
        await expect(changed).toBeVisible();
        const calvin = changed.getByRole('listitem').filter({ hasText: 'Calvin cycle' });
        await expect(calvin).toContainText(/\d+% → \d+%/);
        // Three misses never raise it (first run: learning -> weak; later runs: it stays weak).
        const [, before, after] = (await calvin.innerText()).match(/(\d+)% → (\d+)%/).map(Number);
        expect(after).toBeLessThanOrEqual(before);
        expect(after).toBeLessThan(40);
        await expect(changed.getByRole('listitem').filter({ hasText: ROOT })).toContainText('(inferred)');

        const cause = page.locator('section', { has: page.getByRole('heading', { name: `Fix ${ROOT} first` }) }).last();
        await expect(cause).toContainText(/You missed 3 questions about Calvin cycle\. They build on Light-dependent reactions, where your mastery is \d+%/);
        await expect(cause.getByRole('link', { name: 'See it on the map' })).toHaveAttribute('href', new RegExp(`course=${course.id}`));

        await cause.getByRole('link', { name: 'Start a 5-minute repair' }).click();
        await expect(page.getByRole('heading', { level: 1, name: `Repair: ${ROOT}` })).toBeVisible({ timeout: 30_000 });
        // Each step is a numbered heading (the number is aria-hidden).
        await expect(page.getByRole('heading', { level: 2, name: 'Re-read it' })).toBeVisible();
        await expect(page.getByRole('link', { name: /Page \d+ of Lecture 2 - The light-dependent reactions/ })).toBeVisible();
        await expect(page.getByRole('heading', { level: 2, name: /Review \d+ flashcards?$/ })).toBeVisible();
        await expect(page.getByRole('heading', { level: 2, name: /Check yourself: \d+ questions?$/ })).toBeVisible();
    });
});

/**
 * A new chat on the showcase course, opened in the tutor.  Other tests add chats to the same account in
 * parallel, so the chat is picked from the list by its (unique) title rather than as "the newest".
 */
async function openNewChat(page, testInfo) {
    await page.goto('/#/');
    const { course } = await showcaseCourse(page);
    const session = await api(page, 'POST', 'chats/', { course: course.id, title: unique('Contribution chat', testInfo) });
    await page.goto('/#/chat');
    const conversation = await selectChat(page, session.title);
    return { conversation, session, course };
}

async function selectChat(page, title) {
    // The chat's own button (its name starts with the title; the delete button's does not).
    const name = new RegExp(`^${title.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}`);
    await page.getByRole('complementary', { name: 'Chats' }).getByRole('button', { name }).click();
    const conversation = page.getByRole('region', { name: 'Conversation' });
    await expect(conversation.getByText(title)).toBeVisible();
    return conversation;
}

async function ask(conversation, question) {
    await conversation.getByLabel('Your question').fill(question);
    await conversation.getByRole('button', { name: 'Send question' }).click();
}

test.describe('self-checking tutor', () => {
    desktopOnly();

    test('every sentence gets a verdict, the answer a grounding score, and a sentence opens the reader at its evidence', async ({ page }, testInfo) => {
        const { conversation } = await openNewChat(page, testInfo);
        await ask(conversation, 'Why does the Calvin cycle need the light-dependent reactions?');

        const check = conversation.getByTestId('verification').last();
        await expect(check).toBeVisible({ timeout: 30_000 });
        await expect(check.getByRole('img', { name: /^Grounding score: \d+% of the checked sentences are backed by your material$/ })).toBeVisible();
        await expect(check).toContainText(/\d+ supported · \d+ partly · \d+ not backed/);
        const toggle = check.getByRole('button', { name: 'Show the sentence check' });
        if (await toggle.count()) await toggle.click();
        const sentences = check.getByRole('list', { name: 'Sentence check' });
        await expect(sentences.getByText('Supported').first()).toBeVisible();

        const evidence = sentences.getByRole('link').first();
        await expect(evidence).toHaveAttribute('href', /^#\/read\/[0-9a-f-]+\?page=\d+&hl=/);
        await evidence.click();
        await expect(page).toHaveURL(/#\/read\/[0-9a-f-]+\?page=\d+&hl=/);
        await expect(page.getByTestId('reader-evidence')).toContainText("Evidence for your tutor's answer");
    });

    test('strict mode is a setting of the chat, and a question outside the material is reported as such', async ({ page }, testInfo) => {
        const { conversation, session } = await openNewChat(page, testInfo);
        // Strict mode lives in the composer's "Answer settings" popover.
        await conversation.getByTestId('answer-settings').click();
        const strict = conversation.getByRole('switch', { name: 'Strict mode' });
        await expect(strict).toHaveAttribute('aria-checked', 'false');
        const saved = page.waitForResponse(r => r.url().endsWith(`/api/chats/${session.id}/`) && r.request().method() === 'PATCH');
        await strict.click();
        await expect(strict).toHaveAttribute('aria-checked', 'true');
        expect((await saved).ok()).toBe(true);

        await page.reload();
        const reopened = await selectChat(page, session.title);
        await expect(reopened.getByTestId('answer-settings')).toContainText('Strict');
        await reopened.getByTestId('answer-settings').click();
        await expect(reopened.getByRole('switch', { name: 'Strict mode' })).toHaveAttribute('aria-checked', 'true');
        await page.keyboard.press('Escape');

        await ask(reopened, 'Who discovered penicillin?');
        await expect(reopened.getByText(/not found in your uploaded material/i).last()).toBeVisible({ timeout: 30_000 });
    });

    test('sentences the material does not support are flagged and strict mode says what it removed', async ({ page }, testInfo) => {
        // A model judge marks a sentence "not in your material"; offline, the deterministic judge only sees
        // extracts of the material.  The answer below carries the verdicts a model judge recorded, so this
        // checks what the student sees (apps/api/tests_verification.py checks how the verdicts are made).
        const { conversation, session } = await openNewChat(page, testInfo);
        await ask(conversation, 'What does the Calvin cycle produce?');
        await expect(conversation.getByTestId('verification').last()).toBeVisible({ timeout: 30_000 });

        await page.route(`**/api/chats/${session.id}/`, async (route) => {
            if (route.request().method() !== 'GET') return route.continue();
            const response = await route.fetch();
            const body = await response.json();
            const answer = [...body.messages].reverse().find(m => m.role === 'assistant');
            const verification = answer.metadata.verification;
            const claims = verification.claims.filter(c => c.checkable);
            claims.push({
                ...claims[0], i: 99, text: 'The Calvin cycle also releases oxygen into the air.',
                verdict: 'unsupported', evidence: null, reason: '', reason_code: 'not_found', judge: 'llm',
            });
            answer.metadata.verification = {
                ...verification, claims, judge: 'llm', model: 'nvidia/nemotron-3-ultra-550b-a55b:free',
                counts: { ...verification.counts, unsupported: 1 }, flagged: 1,
                score: (claims.length - 1) / claims.length,
            };
            answer.metadata.strict = { method: 'filtered', removed: 1, original: 'The Calvin cycle also releases oxygen into the air.' };
            return route.fulfill({ response, json: body });
        });
        await page.reload();
        const check = (await selectChat(page, session.title)).getByTestId('verification').last();
        await expect(check.getByText('Not in your material')).toBeVisible();
        await expect(check.getByText('The Calvin cycle also releases oxygen into the air.')).toBeVisible();
        await expect(check).toContainText('1 not backed');
        await expect(check.getByTestId('strict-note')).toContainText(/Strict mode removed 1/);
        await check.getByRole('button', { name: 'Show the original answer' }).click();
        await expect(check.getByText('The Calvin cycle also releases oxygen into the air.').last()).toBeVisible();
    });
});

test.describe('Bangla-English study', () => {
    desktopOnly();

    test('a Banglish question shows what was searched for and cites the English slides', async ({ page }, testInfo) => {
        const { conversation } = await openNewChat(page, testInfo);
        await ask(conversation, 'photosynthesis e chlorophyll er kaj ki?');
        const searched = conversation.getByTestId('retrieval-query').last();
        await expect(searched).toBeVisible({ timeout: 30_000 });
        await expect(searched).toContainText('Searched your material for:');
        await expect(searched).toContainText(/chlorophyll/i);
        await expect(conversation.locator('a[href^="#/read/"]').first()).toBeVisible();
        // With a model the answer itself is in Bangla with the English terms in brackets; the local
        // provider answers with the cited passages, so only the retrieval side is asserted here.
    });

    test('a Bangla-script question on the English slides finds them too', async ({ page }, testInfo) => {
        const { conversation } = await openNewChat(page, testInfo);
        await ask(conversation, 'ক্যালভিন চক্রে ATP আর NADPH কোথা থেকে আসে?');
        const searched = conversation.getByTestId('retrieval-query').last();
        await expect(searched).toBeVisible({ timeout: 30_000 });
        await expect(searched).toContainText(/calvin/i);
        await expect(conversation.locator('a[href^="#/read/"]').first()).toBeVisible();
    });
});
