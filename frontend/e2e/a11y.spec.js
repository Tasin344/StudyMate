// 7. Accessibility: axe-core on every main route, dark and light theme, on
// both projects (desktop + phone).  Serious and critical violations of WCAG
// 2.0/2.1 A and AA fail the test; every violation (any impact) is written to
// test-results/axe/ for docs/qa/accessibility.md (`node e2e/axe-summary.js`).
import fs from 'node:fs';
import path from 'node:path';
import AxeBuilder from '@axe-core/playwright';
import { STATE, api, expect, generateQuiz, listOf, seededCourse, test, useTheme } from './fixtures.js';

const TAGS = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa'];
const BLOCKING = new Set(['serious', 'critical']);

// [name, hash or resolver, session, prepare?]  (resolvers get the seeded ids of their session)
const ROUTES = [
    ['dashboard', '#/', 'student'],
    ['courses', '#/courses', 'student'],
    ['course-detail', ids => `#/courses/${ids.course}`, 'student'],
    ['documents', '#/documents', 'student'],
    ['reader', ids => `#/read/${ids.pdf}`, 'student'],
    // Read with the tutor: the pane beside the page (desktop) or the open bottom sheet (phones).
    ['reader-tutor', ids => `#/read/${ids.pdf}?page=2`, 'student', openReaderTutor],
    ['chat', '#/chat', 'student'],
    ['quizzes', '#/quizzes', 'student'],
    ['quiz-runner', ids => `#/quizzes/${ids.quiz}`, 'student'],
    ['review', '#/review', 'student'],
    ['planner', '#/planner', 'student'],
    ['exam-prep', '#/exam-prep', 'student'],
    ['notes', '#/notes', 'student'],
    ['notifications', '#/notifications', 'student'],
    ['settings', '#/settings', 'student'],
    ['support', '#/support', 'student'],
    ['groups', '#/groups', 'student'],
    ['leaderboard', '#/leaderboard', 'student'],
    ['analytics', '#/analytics', 'student'],
    ['profile', '#/profile', 'student'],
    // The contributions, on the showcase course (e2e_showcase, `manage.py seed_e2e`).
    ['concept-map', ids => `#/knowledge-map?course=${ids.course}`, 'showcase'],
    ['concept-list', ids => `#/knowledge-map?course=${ids.course}`, 'showcase', showListView],
    ['concept-detail', ids => `#/knowledge-map?course=${ids.course}&concept=${ids.root}`, 'showcase'],
    ['repair', ids => `#/repair/${ids.root}`, 'showcase'],
    // Teach-back: the form (nothing submitted) and the latest checked attempt of e2e_showcase_quiz.
    ['teach-back', ids => `#/teach/${ids.root}`, 'showcase'],
    ['teach-back-result', ids => `#/teach/${ids.root}`, 'showcaseQuiz', showTeachBackResult],
    // Watch plan (videos for what costs marks): the plan, or how it is chosen before the first build.
    ['watch-plan', ids => `#/watch/${ids.course}`, 'showcase'],
    // Answer marking: the question list (past papers of the showcase course) and the answer form.
    ['marking', ids => `#/mark/${ids.course}`, 'showcase'],
    ['tutor-verified', '#/chat', 'showcase', openSeededChat],
    ['admin', '#/admin', 'staff'],
    ['admin announcements', '#/admin/announcements', 'staff'],
    ['landing', '#/', null],
    ['login', '#/login', null],
    ['register', '#/register', null],
    ['forgot-password', '#/forgot', null],
    ['privacy', '#/privacy', null],
    ['terms', '#/terms', null],
];

const idsPromises = {};
async function routeIds(page, session) {
    if (!idsPromises[session]) {
        idsPromises[session] = session.startsWith('showcase') ? showcaseIds(page) : (async () => {
            const { course, pdf } = await seededCourse(page);
            const quizzes = listOf(await api(page, 'GET', `quizzes/?course=${course.id}&page_size=50`));
            const quiz = quizzes[0] || await generateQuiz(page, course.id);
            return { course: course.id, pdf: pdf.id, quiz: quiz.id };
        })();
    }
    return idsPromises[session];
}

/** The showcase course and its root cause (the light-dependent reactions). */
async function showcaseIds(page) {
    const course = listOf(await api(page, 'GET', 'courses/?page_size=100')).find(c => c.code === 'BIO 101');
    const map = await api(page, 'GET', `learner/map/?course=${course.id}`);
    const root = map.nodes.find(n => n.name === 'Light-dependent reactions');
    return { course: course.id, root: root.id };
}

/** The latest teach-back attempt (one with a planted misconception is checked first if there is none). */
async function showTeachBackResult(page) {
    const view = page.getByTestId('teachback-history').getByRole('button', { name: /View|দেখুন/ });
    if (!(await view.count())) {
        await page.getByTestId('teachback-text').fill('The light-dependent reactions are the first stage of '
            + 'photosynthesis. They happen in the stroma. They need chlorophyll and light energy.');
        await page.getByTestId('teachback-submit').click();
    } else {
        await view.first().click();
    }
    await expect(page.getByTestId('teachback-result')).toBeVisible();
}

async function showListView(page) {
    await page.getByRole('tab', { name: /List|তালিকা/ }).click();
    await expect(page.getByRole('table')).toBeVisible();
}

/** The reader with its tutor showing (the sheet is opened on phones) and its chat loaded. */
async function openReaderTutor(page) {
    await expect(page.locator('canvas').first()).toBeVisible();
    const fab = page.getByTestId('reader-tutor-fab');
    if (await fab.isVisible()) {
        await fab.click();
        await expect(page.getByRole('dialog', { name: 'Read with the tutor' })).toBeVisible();
    }
    await expect(page.locator('[data-testid=reader-tutor]:visible').getByLabel('Your question')).toBeEnabled();
}

/** A seeded chat whose answer carries the sentence check (verdict chips, grounding score). */
async function openSeededChat(page) {
    const list = page.getByRole('complementary', { name: 'Chats' });
    if (await list.isVisible()) {
        await list.getByRole('button', { name: /^Why does the Calvin cycle need/ }).click();
    } else {
        // Phones show the list first, full width.
        await page.getByRole('button', { name: /^Why does the Calvin cycle need/ }).click();
    }
    const check = page.getByTestId('verification').first();
    await expect(check).toBeVisible();
    const toggle = check.getByRole('button', { name: 'Show the sentence check' });
    if (await toggle.count()) await toggle.click();
}

/** Wait for data-driven content: no loading skeleton, network quiet. */
async function settle(page) {
    await expect(page.locator('h1, h2').first()).toBeVisible();
    await expect(page.locator('[aria-busy="true"]')).toHaveCount(0);
    await page.waitForLoadState('networkidle').catch(() => {});
}

function record(testInfo, name, theme, violations) {
    const dir = path.join(testInfo.project.outputDir, 'axe');
    fs.mkdirSync(dir, { recursive: true });
    const summary = violations.map(v => ({
        id: v.id, impact: v.impact, help: v.help, nodes: v.nodes.length,
        targets: v.nodes.slice(0, 5).map(n => n.target.join(' ')),
        // e.g. the measured colours and ratio for color-contrast
        details: v.nodes.slice(0, 5).map(n => (n.any[0] || n.all[0] || {}).message || ''),
    }));
    fs.writeFileSync(path.join(dir, `${testInfo.project.name}__${theme}__${name}.json`), JSON.stringify(summary, null, 1));
    return summary;
}

/** Open a route (resolving seeded ids) and assert no serious/critical axe violations. */
async function checkRoute(page, testInfo, [name, target, session, prepare], label) {
    let hash = target;
    if (typeof target === 'function') {
        await page.goto('/#/');
        hash = target(await routeIds(page, session));
    }
    await page.goto(`/${hash}`);
    await settle(page);
    if (name === 'reader') await expect(page.locator('canvas').first()).toBeVisible();
    if (prepare) {
        await prepare(page);
        await settle(page);
    }

    const results = await new AxeBuilder({ page }).withTags(TAGS).analyze();
    const summary = record(testInfo, name, label, results.violations);
    const blocking = summary.filter(v => BLOCKING.has(v.impact));
    expect(blocking, JSON.stringify(blocking, null, 1)).toEqual([]);
}

/**
 * Show the Bangla interface without touching the test user's stored profile:
 * the saved choice is set in storage and the profile read is answered as a bn user.
 */
async function useBangla(page) {
    await page.addInitScript(() => { window.localStorage.setItem('sm_lang', 'bn'); });
    await page.route('**/api/auth/profile/', async (route) => {
        if (route.request().method() !== 'GET') return route.continue();
        const response = await route.fetch();
        if (!response.ok()) return route.fulfill({ response });
        return route.fulfill({ response, json: { ...(await response.json()), preferred_language: 'bn' } });
    });
}

for (const theme of ['dark', 'light']) {
    for (const route of ROUTES) {
        const [name, , session] = route;
        test.describe(`axe ${theme}`, () => {
            if (session) test.use({ storageState: STATE[session] });

            test(`${name} has no serious or critical WCAG violations (${theme})`, async ({ page }, testInfo) => {
                await useTheme(page, theme);
                await checkRoute(page, testInfo, route, theme);
            });
        });
    }
}

// The Bangla interface on representative screens (longer strings, Bengali fonts).
const BANGLA_ROUTES = new Set([
    'dashboard', 'course-detail', 'quiz-runner', 'planner', 'settings', 'leaderboard', 'login', 'register', 'privacy',
    'concept-map', 'concept-list', 'concept-detail', 'repair', 'teach-back', 'teach-back-result', 'watch-plan', 'marking',
]);
for (const route of ROUTES.filter(([n]) => BANGLA_ROUTES.has(n))) {
    const [name, , session] = route;
    test.describe('axe bn', () => {
        if (session) test.use({ storageState: STATE[session] });

        test(`${name} has no serious or critical WCAG violations (Bangla)`, async ({ page }, testInfo) => {
            await useTheme(page, 'dark');
            await useBangla(page);
            await checkRoute(page, testInfo, route, 'bn');
            await expect(page.locator('html')).toHaveAttribute('lang', 'bn');
        });
    });
}
