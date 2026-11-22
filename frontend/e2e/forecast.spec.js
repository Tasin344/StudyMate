// 11. Past-paper exam forecast (docs/superpowers/specs/2026-11-14-second-round-design.md, section 3)
// on the showcase course (`manage.py seed_e2e` seeds its four finals 2021-2024) with the
// deterministic local AI provider: the forecast ranks the concepts "likely to cost you marks"
// with the past questions behind them; the student uploads another paper (a TXT mock exam),
// sees it split into questions and counted, and builds a practice set that opens as a quiz.
// Runs on e2e_showcase_quiz, whose course the journeys change anyway; everything this spec
// uploads or creates is deleted again. A new course shows the empty state that explains
// what to upload.
import AxeBuilder from '@axe-core/playwright';
import { STATE, api, createCourse, expect, listOf, test, unique } from './fixtures.js';

const MOCK = `BIO 101 Mock Examination
Time: 1 hour   Full marks: 20
Answer all questions.

1. (a) Explain how the light-dependent reactions use light energy to split water. [6]
(b) What is photolysis? [4]
2. Explain how temperature acts as a limiting factor of photosynthesis. [10]
`;

async function showcase(page) {
    const course = listOf(await api(page, 'GET', 'courses/?page_size=100')).find(c => c.code === 'BIO 101');
    if (!course) throw new Error('Showcase course BIO 101 is missing: run `manage.py seed_e2e`.');
    return course;
}

test.describe('exam forecast', () => {
    test.use({ storageState: STATE.showcaseQuiz });

    test('ranks the concepts likely to cost marks, takes a new paper and builds a practice set', async ({ page }, testInfo) => {
        await page.goto('/#/');
        const course = await showcase(page);
        const term = unique('Mock', testInfo).slice(0, 90);
        let quizId = null;
        try {
            await page.goto(`/#/forecast/${course.id}`);
            await expect(page.getByRole('heading', { level: 1, name: 'What will cost you marks' })).toBeVisible();
            await expect(page.getByRole('heading', { name: 'Likely to cost you marks' })).toBeVisible();
            const concepts = page.getByTestId('forecast-concept');
            await expect(concepts.first()).toBeVisible();
            await expect(page.getByTestId('at-risk')).toContainText(/≈ [\d.]+ of 60 marks at risk/);
            // Every row says its risk in words, not only in colour.
            await expect(concepts.first()).toContainText(/High risk|Medium risk|Low risk/);

            // The past questions behind the top concept, with their paper and marks.
            const first = concepts.first();
            await first.getByRole('button', { name: /Show .*past question/ }).click();
            await expect(first.getByRole('button', { name: /Hide the past question/ })).toHaveAttribute('aria-expanded', 'true');
            await expect(first.getByText(/20\d\d Final · Q\d/).first()).toBeVisible();
            await expect(first.getByRole('link', { name: 'See it on the concept map' })).toHaveAttribute('href', /#\/knowledge-map\?course=/);

            // Upload a mock exam: it is split into questions and joins the forecast.
            await page.getByTestId('paper-file').setInputFiles({ name: 'mock.txt', mimeType: 'text/plain', buffer: Buffer.from(MOCK) });
            await page.getByLabel('Year').fill('2025');
            await page.getByLabel('Exam', { exact: true }).fill(term);
            await page.getByRole('button', { name: 'Upload paper' }).click();
            const row = page.getByTestId('paper-row').filter({ hasText: term });
            await expect(row).toContainText('3 questions · 20 marks', { timeout: 30_000 });
            await expect(page.getByText(/\d+ papers · 2021–2025/)).toBeVisible();

            // "Practise these" builds a quiz modelled on the past questions and opens it.
            await page.getByTestId('practise-these').click();
            await expect(page).toHaveURL(/#\/quizzes\/[0-9a-f-]{36}/, { timeout: 30_000 });
            quizId = page.url().split('#/quizzes/')[1];
            await expect(page.getByRole('heading', { name: /Past-paper practice/ })).toBeVisible();
            await expect(page.getByText(/short answer/i).first()).toBeVisible();
        } finally {
            const papers = (await api(page, 'GET', `learner/papers/?course=${course.id}`)).results;
            for (const paper of papers.filter(p => p.term === term)) await api(page, 'DELETE', `learner/papers/${paper.id}/`);
            if (quizId) await api(page, 'DELETE', `quizzes/${quizId}/`);
        }
    });

    test('the forecast page has no serious accessibility problems', async ({ page }) => {
        await page.goto('/#/');
        const course = await showcase(page);
        await page.goto(`/#/forecast/${course.id}`);
        const first = page.getByTestId('forecast-concept').first();
        await first.getByRole('button', { name: /Show .*past question/ }).click();
        await expect(first.getByText(/20\d\d Final · Q\d/).first()).toBeVisible();
        const results = await new AxeBuilder({ page }).analyze();
        const serious = results.violations.filter(v => ['serious', 'critical'].includes(v.impact));
        expect(serious.map(v => `${v.id}: ${v.nodes.map(n => n.target.join(' ')).join(', ')}`)).toEqual([]);
    });
});

test.describe('exam forecast without papers', () => {
    test.use({ storageState: STATE.student });

    test('a course without past papers explains what to upload', async ({ page }, testInfo) => {
        await page.goto('/#/');
        const course = await createCourse(page, testInfo, 'Forecast');
        try {
            await page.goto(`/#/forecast/${course.id}`);
            const empty = page.getByTestId('forecast-empty');
            await expect(empty.getByRole('heading', { name: 'Upload past papers to see your forecast' })).toBeVisible();
            await expect(empty.getByRole('list').first().getByRole('listitem')).toHaveCount(3);  // the three steps
            // Beside them: a demo student's real forecast (LANDING_EXAMPLE_USER on the e2e server), labelled.
            const example = empty.getByTestId('landing-example');
            await expect(example).toContainText("a demo student's real forecast");
            await expect(example.getByTestId('landing-at-risk')).toContainText('marks at risk');
            await expect(page.getByRole('heading', { name: 'Past papers', exact: true })).toBeVisible();
            await expect(page.getByRole('button', { name: 'Upload paper' })).toBeDisabled();
            // The course page links here.
            await page.goto(`/#/courses/${course.id}`);
            await page.getByRole('link', { name: 'Exam forecast' }).first().click();
            await expect(page).toHaveURL(new RegExp(`#/forecast/${course.id}$`));
        } finally {
            await api(page, 'DELETE', `courses/${course.id}/`);
        }
    });
});
