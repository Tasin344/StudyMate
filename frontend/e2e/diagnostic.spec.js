// The starting check of a new course (apps/learner/diagnostic.py): a fresh
// student uploads notes, the course page offers one question per main topic,
// the answers set the concept map, and the card then points at the map.
import AxeBuilder from '@axe-core/playwright';
import { api, expect, test, unique, uniqueSlug, uploadText } from './fixtures.js';

const NOTES = [
    'Light energy is the energy carried by sunlight. Chlorophyll is a green pigment that absorbs light energy in the chloroplast.',
    'The chloroplast is the organelle where photosynthesis happens.',
    'The light reactions are the first stage of photosynthesis. The light reactions require chlorophyll and light energy to split water and make ATP and NADPH.',
    'ATP is the energy currency of the cell.',
    'The Calvin cycle is the second stage of photosynthesis. The Calvin cycle uses ATP and NADPH from the light reactions to fix carbon dioxide into sugar.',
    'Carbon fixation is the step where carbon dioxide is attached to RuBP.',
    'Glucose is a sugar made by the Calvin cycle.',
].join('\n\n');

/** A new student (no answers anywhere) with a course whose concept map is built. */
async function newStudentWithCourse(page, testInfo) {
    const username = uniqueSlug('check', testInfo);
    const password = `Pw-${username}-9x!`;
    await page.goto('/#/login');
    await api(page, 'POST', 'auth/register/', {
        username, email: `${username}@e2e.studymate.test`, full_name: 'Nadia New',
        password, password_confirm: password, accept_terms: true,
    });
    await api(page, 'POST', 'auth/login/', { username, password });
    const code = `CK${Date.now().toString(36).slice(-5).toUpperCase()}${Math.floor(Math.random() * 90 + 10)}`;
    const course = await api(page, 'POST', 'courses/', { code, title: unique('Biology', testInfo) });
    await uploadText(page, course.id, 'Photosynthesis notes', NOTES);
    await api(page, 'POST', 'learner/rebuild/', { course: course.id, refresh: true });
    await expect.poll(async () => ((await api(page, 'GET', `learner/map/?course=${course.id}`)).nodes || []).length,
        { timeout: 60_000 }).toBeGreaterThanOrEqual(4);
    return course;
}

test.describe('starting check', () => {
    test('a new course offers it; the answers set the concept map and the card points there', async ({ page }, testInfo) => {
        test.setTimeout(150_000);
        const course = await newStudentWithCourse(page, testInfo);

        // The onboarding checklist sends the student to this course.
        const onboarding = await api(page, 'GET', 'account/onboarding/');
        const step = onboarding.steps.find(s => s.key === 'quiz');
        expect(step.label).toBe('Take the starting check');
        expect(step.href).toBe(`#/courses/${course.id}`);

        await page.goto(`/#/courses/${course.id}`);
        await page.reload(); // signed in through the API: boot the app again
        // A new account sees the email reminder pinned to the bottom: dismiss it like a student would.
        await page.getByRole('button', { name: 'Dismiss email verification reminder' }).click();
        const card = page.getByTestId('diagnostic-card');
        await expect(card).toBeVisible({ timeout: 15_000 });
        await expect(card.getByRole('heading', { name: /Start with a \d+-minute check/ })).toBeVisible();
        await expect(card).toContainText(/one on each main topic/);

        const scan = await new AxeBuilder({ page }).include('[data-testid="diagnostic-card"]')
            .withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa']).analyze();
        expect(scan.violations.filter(v => ['serious', 'critical'].includes(v.impact)).map(v => v.id)).toEqual([]);

        await card.getByRole('button', { name: 'Start the check' }).click();
        await expect(page.getByRole('heading', { name: /starting check/ })).toBeVisible({ timeout: 30_000 });
        const questions = page.locator('main fieldset');
        const count = await questions.count();
        expect(count).toBeGreaterThanOrEqual(3);
        for (let i = 0; i < count; i += 1) {
            const option = questions.nth(i).locator('label').first();
            await option.scrollIntoViewIfNeeded();
            await option.click();
        }
        await page.getByRole('button', { name: 'Submit answers' }).click();
        await expect(page.getByText(/Mastery updated for \d+ concepts?/)).toBeVisible({ timeout: 20_000 });

        // Every question was about a concept: the map has mastery from the answers.
        const map = await api(page, 'GET', `learner/map/?course=${course.id}`);
        expect(map.nodes.filter(n => n.evidence > 0).length).toBeGreaterThanOrEqual(3);

        await page.getByRole('button', { name: /^Back to / }).first().click();
        await expect(card.getByRole('heading', { name: 'Your starting map is ready' })).toBeVisible();
        await expect(card.getByRole('link', { name: 'Open my concept map' })).toHaveAttribute('href', `#/knowledge-map?course=${course.id}`);
        await card.getByRole('button', { name: 'Hide' }).click();
        await expect(card).toHaveCount(0);
        await page.reload();
        await expect(page.getByRole('heading', { level: 1 })).toBeVisible();
        await expect(page.getByTestId('diagnostic-card')).toHaveCount(0);
    });

    test('"Not now" hides the offer on this device; the check stays available', async ({ page }, testInfo) => {
        test.setTimeout(120_000);
        const course = await newStudentWithCourse(page, testInfo);
        await page.goto(`/#/courses/${course.id}`);
        await page.reload(); // signed in through the API: boot the app again
        // A new account sees the email reminder pinned to the bottom: dismiss it like a student would.
        await page.getByRole('button', { name: 'Dismiss email verification reminder' }).click();
        const card = page.getByTestId('diagnostic-card');
        await expect(card).toBeVisible({ timeout: 15_000 });
        await card.getByRole('button', { name: 'Not now' }).click();
        await expect(card).toHaveCount(0);
        await page.reload();
        await expect(page.getByRole('heading', { level: 1 })).toBeVisible();
        await expect(page.getByTestId('diagnostic-card')).toHaveCount(0);
        expect((await api(page, 'GET', `learner/diagnostic/?course=${course.id}`)).state).toBe('ready');
    });
});
