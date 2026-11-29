// 12. Viva simulator (docs/superpowers/specs/2026-11-14-second-round-design.md, section 4) on the
// showcase course (`manage.py seed_e2e`) with the deterministic local AI provider: the student sets up
// a viva on "Light-dependent reactions", answers the first question well (the examiner moves on),
// answers the second with "I do not know." (the examiner gives a hint and asks again), ends the viva
// and gets the scorecard: rubric bars, the questions it skipped and the concepts to revise.
// Answers move mastery, so the journey runs on e2e_showcase_quiz (its mastery moves on every run
// anyway, see contribution.spec.js); the entry points are checked on e2e_showcase without answering.
import AxeBuilder from '@axe-core/playwright';
import { STATE, api, expect, listOf, test } from './fixtures.js';

const ROOT = 'Light-dependent reactions';
const STRONG = 'The light-dependent reactions are the first stage of photosynthesis. They require chlorophyll and '
    + 'light energy. They split water, release oxygen and make ATP and NADPH for the Calvin cycle.';

async function showcase(page) {
    const course = listOf(await api(page, 'GET', 'courses/?page_size=100')).find(c => c.code === 'BIO 101');
    if (!course) throw new Error('Showcase course BIO 101 is missing: run `manage.py seed_e2e`.');
    const map = await api(page, 'GET', `learner/map/?course=${course.id}`);
    return { course, concept: map.nodes.find(n => n.name === ROOT) };
}

async function seriousViolations(page) {
    const scan = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa']).analyze();
    return scan.violations.filter(v => ['serious', 'critical'].includes(v.impact))
        .map(v => `${v.id}: ${v.nodes.map(n => n.target.join(' ')).join(', ')}`);
}

/** The Bangla interface without touching the stored profile (as a11y.spec.js does). */
async function useBangla(page) {
    await page.addInitScript(() => { window.localStorage.setItem('sm_lang', 'bn'); });
    await page.route('**/api/auth/profile/', async (route) => {
        if (route.request().method() !== 'GET') return route.continue();
        const response = await route.fetch();
        if (!response.ok()) return route.fulfill({ response });
        return route.fulfill({ response, json: { ...(await response.json()), preferred_language: 'bn' } });
    });
}

test.describe('viva simulator', () => {
    test.use({ storageState: STATE.showcaseQuiz });

    test('a strong answer moves on, a weak one gets a hint, and the scorecard lists what to revise', async ({ page }) => {
        await page.goto('/#/');
        const { course, concept } = await showcase(page);
        await page.goto(`/#/viva?course=${course.id}&topic=${concept.id}`);
        await expect(page.getByRole('heading', { level: 1, name: 'Viva simulator' })).toBeVisible();
        await expect(page.getByLabel('Topic')).toHaveValue(String(concept.id));
        await page.getByText('English', { exact: true }).click();
        await page.getByText('5 questions', { exact: true }).click();
        await page.getByRole('button', { name: 'Start viva' }).click();

        // The exam room: the examiner's first question, announced to screen readers.
        await expect(page).toHaveURL(/#\/viva\/\d+$/);
        const room = page.getByTestId('viva-room');
        await expect(room.getByText('Question 1 of 5')).toBeVisible();
        const turns = page.getByTestId('viva-turn');
        await expect(turns.first()).toContainText(ROOT);
        await expect(page.getByTestId('viva-live')).toContainText(ROOT);
        await expect(room.getByRole('button', { name: 'Mute the examiner' })).toHaveAttribute('aria-pressed', 'false');

        // A strong answer: the examiner moves on to question 2.
        const answer = page.getByLabel('Your answer', { exact: true });
        await answer.fill(STRONG);
        await page.getByRole('button', { name: 'Submit answer' }).click();
        await expect(turns.first().locator('[data-band="strong"]')).toBeVisible();
        await expect(room.getByText('Question 2 of 5')).toBeVisible();
        await expect(turns).toHaveCount(2);
        await expect(answer).toHaveValue('');

        // The exam room with a judged answer has no serious or critical WCAG violations.
        await turns.first().getByText('How your answer was judged').click();
        await expect(turns.first().locator('[data-rubric="accuracy"]')).toBeVisible();
        expect(await seriousViolations(page)).toEqual([]);

        // A weak answer: a hint, and the same question again.
        await answer.fill('I do not know.');
        await page.keyboard.press('Control+Enter');
        await expect(turns.nth(1).locator('[data-band="weak"]')).toBeVisible();
        await expect(turns).toHaveCount(3);
        const retry = turns.nth(2);
        await expect(retry).toHaveAttribute('data-turn', 'retry');
        await expect(retry).toContainText('Hint');
        await expect(retry).toContainText('Try again');

        // End the viva early: the scorecard.
        await room.getByRole('button', { name: 'End viva' }).click();
        await page.getByRole('alertdialog').getByRole('button', { name: 'End viva' }).click();
        const card = page.getByTestId('viva-scorecard');
        await expect(card.getByRole('heading', { name: 'Scorecard' })).toBeFocused();
        await expect(card.getByRole('img', { name: /Overall score \d+ out of 100, grade [A-DF][+-]?/ })).toBeVisible();
        await expect(card.locator('[data-rubric="completeness"]').first()).toBeVisible();
        const questions = card.getByTestId('viva-card-question');
        await expect(questions).toHaveCount(5);
        await expect(questions.nth(0)).toHaveAttribute('data-status', 'answered');
        await expect(questions.nth(1)).toContainText('hint used');
        await expect(questions.nth(4)).toHaveAttribute('data-status', 'skipped');
        await expect(card.getByTestId('viva-practise')).toHaveAttribute('href', /#\/repair\/\d+$/);
        await expect(card.getByRole('link', { name: 'Explain it back' }).first()).toHaveAttribute('href', /#\/teach\/\d+$/);
        expect(await seriousViolations(page)).toEqual([]);

        // The finished viva is in the history of the course.
        await page.goto(`/#/viva?course=${course.id}`);
        await expect(page.getByTestId('viva-history').getByRole('link').first()).toBeVisible();
    });

    test('the Bangla interface asks in Bangla', async ({ page }) => {
        await useBangla(page);
        await page.goto('/#/');
        const { course } = await showcase(page);
        await page.goto(`/#/viva?course=${course.id}`);
        await expect(page.locator('html')).toHaveAttribute('lang', 'bn');
        await expect(page.getByRole('heading', { level: 1, name: 'ভাইভা সিমুলেটর' })).toBeVisible();
        await page.getByRole('button', { name: 'ভাইভা শুরু করুন' }).click();
        const room = page.getByTestId('viva-room');
        await expect(room.getByText('প্রশ্ন ১ / ৫')).toBeVisible();
        await expect(page.getByTestId('viva-turn').first()).toContainText(/[\u0980-\u09FF]/);
        await room.getByRole('button', { name: 'ভাইভা শেষ করুন' }).click();
        await page.getByRole('alertdialog').getByRole('button', { name: 'ভাইভা শেষ করুন' }).click();
        await expect(page.getByTestId('viva-scorecard').getByRole('heading', { name: 'স্কোরকার্ড' })).toBeVisible();
    });
});

test.describe('viva entry points', () => {
    test.use({ storageState: STATE.showcase });

    test('the dashboard and the course page open the viva setup', async ({ page }) => {
        await page.goto('/#/');
        const { course } = await showcase(page);
        // The dashboard header keeps one primary action; the viva is in its options menu.
        await page.getByTestId('dashboard-more').click();
        await page.getByTestId('dashboard-viva').click();
        await expect(page).toHaveURL(/#\/viva$/);
        await expect(page.getByRole('heading', { level: 1, name: 'Viva simulator' })).toBeVisible();
        await page.goto(`/#/courses/${course.id}`);
        await expect(page.getByTestId('course-viva')).toHaveAttribute('href', `#/viva?course=${course.id}`);
    });
});
