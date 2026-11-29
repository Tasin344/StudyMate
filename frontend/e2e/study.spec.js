// 2. Studying: courses, uploads, the PDF reader, the AI tutor (local fallback
// answers) and quizzes with every question type.
import { STATE, api, createCourse, desktopOnly, expect, seededCourse, test, unique, uploadText } from './fixtures.js';

// Material for the quiz journey: enough separate facts for every question type in a fresh course.
const QUIZ_NOTES = [
    'Photosynthesis is the process by which green plants make glucose from carbon dioxide and water using light energy.',
    'Chlorophyll is the green pigment in chloroplasts that absorbs mostly red and blue light.',
    'The light-dependent reactions take place in the thylakoid membranes and produce ATP and NADPH.',
    'Oxygen is released as a by-product when water molecules are split during the light-dependent reactions.',
    'The Calvin cycle takes place in the stroma and fixes carbon dioxide into sugar.',
    'The enzyme RuBisCO catalyses the first step of carbon fixation in the Calvin cycle.',
    'Stomata are small pores on the underside of leaves that let carbon dioxide in and water vapour out.',
    'Guard cells open and close the stomata to balance gas exchange against water loss.',
    'Light intensity, carbon dioxide concentration and temperature are the main limiting factors of photosynthesis.',
    'C4 plants such as maize concentrate carbon dioxide in bundle sheath cells to reduce photorespiration.',
    'Cellular respiration releases the energy stored in glucose and happens in the mitochondria.',
    'The overall equation of photosynthesis is six carbon dioxide plus six water gives one glucose plus six oxygen.',
].join(' ');

test.use({ storageState: STATE.student });

test.describe('course material', () => {
    desktopOnly();

    test('creates a course and uploads a TXT file that becomes ready', async ({ page }, testInfo) => {
        const title = unique('Journey course', testInfo);
        const code = `J${Date.now().toString(36).slice(-6).toUpperCase()}`;
        await page.goto('/#/courses');
        await page.getByRole('button', { name: 'New course' }).first().click();
        const dialog = page.getByRole('dialog', { name: 'New course' });
        await dialog.getByLabel('Code').fill(code);
        await dialog.getByLabel('Title').fill(title);
        await dialog.getByRole('button', { name: 'Create course' }).click();
        await expect(dialog).toHaveCount(0);

        await page.getByRole('link', { name: new RegExp(title) }).click();
        await expect(page.getByRole('heading', { level: 1, name: title })).toBeVisible();

        await page.getByRole('button', { name: 'Add material' }).click();
        await page.getByRole('menuitem', { name: /Upload a file/ }).click();
        const upload = page.getByRole('dialog', { name: 'Upload material' });
        await upload.locator('input[type="file"]').setInputFiles({
            name: 'osmosis.txt',
            mimeType: 'text/plain',
            buffer: Buffer.from('Osmosis\n\nOsmosis is the movement of water across a semi-permeable membrane from a dilute solution to a concentrated one. It needs no energy from the cell.\n'),
        });
        await upload.getByLabel('Title (optional)').fill('Osmosis notes');
        await upload.getByRole('button', { name: 'Upload', exact: true }).click();
        await expect(upload).toHaveCount(0);

        const row = page.locator('div.glass').filter({ has: page.getByRole('heading', { name: 'Osmosis notes' }) });
        await expect(row.getByText('Ready', { exact: true })).toBeVisible({ timeout: 30_000 });
        await expect(row.getByRole('link', { name: 'Read' })).toBeVisible();
    });

    test('the reader opens the seeded PDF on page 2', async ({ page }) => {
        await page.goto('/#/');
        const { pdf } = await seededCourse(page);
        await page.goto(`/#/read/${pdf.id}?page=2`);
        await expect(page.getByRole('heading', { level: 1, name: 'Cell biology handout' })).toBeVisible();
        await expect(page.getByRole('img', { name: /Page 2/ })).toBeVisible();
        await expect(page.locator('canvas').first()).toBeVisible();
        await expect(page.getByLabel('Page number')).toHaveValue('2');
        await expect(page.getByRole('button', { name: /Next page/i })).toBeEnabled();
    });
});

test.describe('AI tutor', () => {
    desktopOnly();

    test('answers from the course material with a citation and switches to Hint mode', async ({ page }, testInfo) => {
        await page.goto('/#/chat');
        await expect(page.getByRole('heading', { level: 1, name: 'Ask anything' })).toBeVisible();
        await page.getByRole('button', { name: 'New chat' }).first().click();
        const dialog = page.getByRole('dialog', { name: 'New chat' });
        await dialog.getByLabel('Course').selectOption({ label: /E2E101/ }).catch(async () => {
            // Some browsers need the exact option text.
            const option = await dialog.getByLabel('Course').locator('option', { hasText: 'E2E101' }).first().getAttribute('value');
            await dialog.getByLabel('Course').selectOption(option);
        });
        const chatTitle = unique('Tutor chat', testInfo);
        await dialog.getByLabel('Title (optional)').fill(chatTitle);
        await dialog.getByRole('button', { name: 'Start chat' }).click();
        await expect(dialog).toHaveCount(0);

        const conversation = page.getByRole('region', { name: 'Conversation' });
        await conversation.getByLabel('Your question').fill('What happens in the Calvin cycle?');
        await conversation.getByRole('button', { name: 'Send question' }).click();

        // The local fallback answers from the seeded notes and cites them.
        const citation = conversation.locator('a[href^="#/read/"]').first();
        await expect(citation).toBeVisible({ timeout: 30_000 });
        await expect(citation).toHaveAttribute('href', /^#\/read\/[0-9a-f-]+(\?page=\d+)?$/);
        await expect(conversation.getByText(/Calvin cycle|stroma|carbon/i).first()).toBeVisible();

        // The answer mode lives in the composer's "Answer settings" popover.
        await conversation.getByTestId('answer-settings').click();
        const modes = conversation.getByRole('radiogroup', { name: 'Answer mode' });
        const saved = page.waitForResponse(r => /\/api\/chats\/[^/]+\/$/.test(r.url()) && r.request().method() === 'PATCH');
        await modes.getByRole('radio', { name: 'Hint' }).click();
        await expect(modes.getByRole('radio', { name: 'Hint' })).toHaveAttribute('aria-checked', 'true');
        expect((await saved).ok()).toBe(true);
        await expect(conversation.getByTestId('answer-settings')).toContainText('Hint');
        // The mode is saved on the chat: it survives a reload (this chat, not whichever is newest).
        await page.reload();
        await page.getByRole('complementary', { name: 'Chats' }).getByRole('button', { name: new RegExp(`^${chatTitle}`) }).click();
        const reopened = page.getByRole('region', { name: 'Conversation' });
        await expect(reopened.getByText(chatTitle)).toBeVisible();
        await reopened.getByTestId('answer-settings').click();
        await expect(reopened.getByRole('radiogroup', { name: 'Answer mode' }).getByRole('radio', { name: 'Hint' }))
            .toHaveAttribute('aria-checked', 'true');
    });
});

test.describe('quizzes', () => {
    test('generates a quiz, answers every question type, reviews feedback and practises mistakes', async ({ page }, testInfo) => {
        // A course of its own: quizzes never repeat a question, so the shared seeded course runs out of
        // new true/false questions after a few runs (its quizzes persist) and the mix would vary.
        await page.goto('/#/');
        const course = await createCourse(page, testInfo, 'Quiz journey');
        try {
            await uploadText(page, course.id, 'Photosynthesis notes', QUIZ_NOTES);
            await page.goto(`/#/courses/${course.id}`);
            await page.reload();
            await expect(page.getByRole('heading', { level: 1, name: course.title })).toBeVisible();

            const generated = page.waitForResponse(r => r.url().includes('/api/generate/quiz/') && r.request().method() === 'POST');
            await page.getByRole('button', { name: 'Generate quiz' }).first().click();
            const response = await generated;
            expect(response.ok(), await response.text()).toBeTruthy();
            const quiz = await response.json();
            const types = new Set(quiz.questions.map(q => q.question_type));
            expect([...types].sort()).toEqual(['mcq', 'short_answer', 'true_false']);

            const card = page.locator('div.glass').filter({ has: page.getByRole('heading', { name: quiz.title, exact: true }) }).first();
            await card.getByRole('button', { name: 'Start quiz' }).click();
            await expect(page.getByRole('heading', { level: 1, name: quiz.title })).toBeVisible();

            const fieldsets = page.locator('fieldset');
            await expect(fieldsets).toHaveCount(quiz.questions.length);
            for (let i = 0; i < quiz.questions.length; i += 1) {
                const q = quiz.questions[i];
                const box = fieldsets.nth(i);
                if (q.question_type === 'true_false') await box.getByRole('radio', { name: 'True' }).click();
                else if (q.question_type === 'short_answer') await box.getByLabel('Your answer').fill('I am not sure about this one.');
                else await box.locator('label.quiz-option').first().click();
            }
            const n = quiz.questions.length;
            await expect(page.getByText(new RegExp(`^${n} of ${n} questions? answered$`))).toBeVisible();
            await page.getByRole('button', { name: 'Submit answers' }).click();

            // Per-question feedback: a verdict chip for every question.
            await expect(page.getByRole('heading', { name: 'Review your answers' })).toBeVisible();
            const verdicts = page.getByRole('img', { name: /^(Correct|Incorrect|Partial credit)$/ });
            await expect(verdicts).toHaveCount(quiz.questions.length);
            await expect(page.getByRole('img', { name: /^(Incorrect|Partial credit)$/ }).first()).toBeVisible();

            await page.getByRole('button', { name: `Back to ${course.code}` }).first().click();
            await page.getByRole('button', { name: 'Practice my mistakes', exact: true }).click();
            await expect(page.getByRole('button', { name: 'Submit answers' })).toBeVisible();
            await expect(page.locator('fieldset').first()).toBeVisible();
            await expect(page.getByRole('heading', { level: 1 })).not.toHaveText(quiz.title);
        } finally {
            await api(page, 'DELETE', `courses/${course.id}/`).catch(() => {});
        }
    });
});
