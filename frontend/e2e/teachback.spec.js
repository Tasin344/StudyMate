// 9. Teach-back mode (docs/superpowers/specs/2026-11-14-second-round-design.md, section 1) on the
// showcase course (`manage.py seed_e2e`) with the deterministic local AI provider: the student
// explains "Light-dependent reactions" with a planted misconception ("they happen in the stroma"),
// StudyMate marks every sentence against the material (the misconception as Wrong, linked to the
// page that says otherwise), lists the key points that were missed and moves the concept's mastery.
// Checks run on e2e_showcase_quiz, whose mastery moves on every run anyway (contribution.spec.js);
// a poor explanation keeps the light-dependent reactions the weak root cause the demo quiz expects.
// Opening the screen from the dashboard is checked on e2e_showcase (nothing is submitted there).
import AxeBuilder from '@axe-core/playwright';
import { STATE, api, expect, listOf, test } from './fixtures.js';

const ROOT = 'Light-dependent reactions';
const MISCONCEPTION = 'The light-dependent reactions are the first stage of photosynthesis. '
    + 'They happen in the stroma. They need chlorophyll and light energy.';

async function rootConcept(page) {
    const course = listOf(await api(page, 'GET', 'courses/?page_size=100')).find(c => c.code === 'BIO 101');
    if (!course) throw new Error('Showcase course BIO 101 is missing: run `manage.py seed_e2e`.');
    const map = await api(page, 'GET', `learner/map/?course=${course.id}`);
    return map.nodes.find(n => n.name === ROOT);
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

async function openTeachBack(page) {
    await page.goto('/#/');
    const concept = await rootConcept(page);
    await page.goto(`/#/teach/${concept.id}`);
    return concept;
}

test.describe('teach-back', () => {
    test.use({ storageState: STATE.showcaseQuiz });

    test('explaining a concept marks every sentence, lists the missed points and moves mastery', async ({ page }) => {
        await openTeachBack(page);
        await expect(page.getByRole('heading', { level: 1, name: `Explain “${ROOT}”` })).toBeVisible();
        // The definition stays hidden until the student peeks.
        await expect(page.locator('#tb-definition')).toBeHidden();
        await page.getByRole('button', { name: 'Peek at the definition' }).click();
        await expect(page.locator('#tb-definition')).toContainText('first stage of photosynthesis');
        await page.getByRole('button', { name: 'Hide the definition' }).click();

        const box = page.getByLabel('Your explanation', { exact: true });
        await box.fill('Too short to check.');
        await page.getByRole('button', { name: 'Check my explanation' }).click();
        await expect(box).toHaveAttribute('aria-invalid', 'true');
        await expect(page.getByTestId('teachback-result')).toHaveCount(0);

        await box.fill(MISCONCEPTION);
        await page.getByRole('button', { name: 'Check my explanation' }).click();
        const result = page.getByTestId('teachback-result');
        await expect(result.getByRole('heading', { name: 'Explanation score' })).toBeVisible();
        await expect(result.getByRole('img', { name: /Explanation score: \d+ out of 100/ })).toBeVisible();

        const sentences = page.getByTestId('teachback-sentences');
        await expect(sentences.getByRole('listitem').filter({ hasText: 'first stage of photosynthesis' })).toContainText('Correct');
        const wrong = sentences.getByRole('listitem').filter({ hasText: 'They happen in the stroma.' });
        await expect(wrong).toContainText('Wrong');
        await expect(wrong).toContainText('compare it with the page');
        const evidence = wrong.getByRole('link');
        await expect(evidence).toHaveAttribute('href', /#\/read\/[0-9a-f-]+\?page=\d+&hl=/);

        const missed = page.getByTestId('teachback-missed');
        await expect(missed.getByRole('heading', { name: 'You missed' })).toBeVisible();
        await expect(missed.getByRole('listitem').first()).toBeVisible();
        await expect(missed.getByRole('link').first()).toHaveAttribute('href', /#\/read\/[0-9a-f-]+\?page=\d+/);
        await expect(page.getByTestId('teachback-mastery')).toContainText(/\d+% → \d+%/);
        await expect(page.getByTestId('teachback-comment')).toContainText('contradicts your material');
        await expect(page.getByTestId('teachback-breakdown')).toContainText(/1 wrong/);

        const history = page.getByTestId('teachback-history');
        await expect(history.getByRole('button', { name: /^View attempt from/ }).first()).toBeVisible();

        // The result view has no serious or critical WCAG violations.
        const scan = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa']).analyze();
        const blocking = scan.violations.filter(v => ['serious', 'critical'].includes(v.impact));
        expect(blocking.map(v => `${v.id}: ${v.nodes.map(n => n.target.join(' ')).join(', ')}`)).toEqual([]);

        // A marked sentence opens the reader on the page that says otherwise.
        await evidence.click();
        await expect(page).toHaveURL(/#\/read\/[0-9a-f-]+\?page=\d+&hl=/);

        // Back from the reader, the attempt is in the history.
        await page.goBack();
        await expect(page.getByTestId('teachback-history')).toBeVisible();
    });

    test('the Bangla interface', async ({ page }) => {
        await useBangla(page);
        await openTeachBack(page);
        await expect(page.locator('html')).toHaveAttribute('lang', 'bn');
        await expect(page.getByRole('heading', { level: 1, name: `“${ROOT}” বুঝিয়ে বলুন` })).toBeVisible();
        await page.getByLabel('আপনার ব্যাখ্যা', { exact: true }).fill(MISCONCEPTION);
        await page.getByRole('button', { name: 'আমার ব্যাখ্যা যাচাই করুন' }).click();
        const result = page.getByTestId('teachback-result');
        await expect(result.getByRole('heading', { name: 'ব্যাখ্যার স্কোর' })).toBeVisible();
        await expect(page.getByTestId('teachback-sentences').getByRole('listitem')
            .filter({ hasText: 'They happen in the stroma.' })).toContainText('ভুল');
        await expect(page.getByTestId('teachback-missed').getByRole('heading', { name: 'যা বাদ পড়েছে' })).toBeVisible();
        await expect(page.getByRole('button', { name: 'আবার চেষ্টা করুন' })).toBeVisible();
    });
});

test.describe('teach-back entry points', () => {
    test.use({ storageState: STATE.showcase });

    test('the dashboard and the concept map open teach-back on the concept', async ({ page }) => {
        await page.goto('/#/');
        const concept = await rootConcept(page);
        const focus = page.locator('section', { hasText: 'Focus next' }).last();
        await focus.getByRole('link', { name: 'Explain it back' }).click();
        await expect(page).toHaveURL(new RegExp(`#/teach/${concept.id}$`));
        await expect(page.getByRole('heading', { level: 1, name: `Explain “${ROOT}”` })).toBeVisible();

        await page.goto(`/#/knowledge-map?course=${encodeURIComponent((await api(page, 'GET', `learner/concepts/${concept.id}/`)).course.id)}&concept=${concept.id}`);
        await expect(page.getByRole('link', { name: 'Explain it back' }).first()).toHaveAttribute('href', `#/teach/${concept.id}`);
    });
});
