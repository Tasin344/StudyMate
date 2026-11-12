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

// [name, hash or resolver, session]
const ROUTES = [
    ['dashboard', '#/', 'student'],
    ['courses', '#/courses', 'student'],
    ['course-detail', ids => `#/courses/${ids.course}`, 'student'],
    ['documents', '#/documents', 'student'],
    ['reader', ids => `#/read/${ids.pdf}`, 'student'],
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
    ['analytics', '#/analytics', 'student'],
    ['profile', '#/profile', 'student'],
    ['admin', '#/admin', 'staff'],
    ['login', '#/login', null],
    ['register', '#/register', null],
    ['forgot-password', '#/forgot', null],
    ['privacy', '#/privacy', null],
    ['terms', '#/terms', null],
];

let idsPromise = null;
async function routeIds(page) {
    if (!idsPromise) {
        idsPromise = (async () => {
            const { course, pdf } = await seededCourse(page);
            const quizzes = listOf(await api(page, 'GET', `quizzes/?course=${course.id}&page_size=50`));
            const quiz = quizzes[0] || await generateQuiz(page, course.id);
            return { course: course.id, pdf: pdf.id, quiz: quiz.id };
        })();
    }
    return idsPromise;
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
async function checkRoute(page, testInfo, name, target, label) {
    let hash = target;
    if (typeof target === 'function') {
        await page.goto('/#/');
        hash = target(await routeIds(page));
    }
    await page.goto(`/${hash}`);
    await settle(page);
    if (name === 'reader') await expect(page.locator('canvas').first()).toBeVisible();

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
    for (const [name, target, session] of ROUTES) {
        test.describe(`axe ${theme}`, () => {
            if (session) test.use({ storageState: STATE[session] });

            test(`${name} has no serious or critical WCAG violations (${theme})`, async ({ page }, testInfo) => {
                await useTheme(page, theme);
                await checkRoute(page, testInfo, name, target, theme);
            });
        });
    }
}

// The Bangla interface on representative screens (longer strings, Bengali fonts).
const BANGLA_ROUTES = new Set(['dashboard', 'course-detail', 'quiz-runner', 'planner', 'settings', 'login', 'register', 'privacy']);
for (const [name, target, session] of ROUTES.filter(([n]) => BANGLA_ROUTES.has(n))) {
    test.describe('axe bn', () => {
        if (session) test.use({ storageState: STATE[session] });

        test(`${name} has no serious or critical WCAG violations (Bangla)`, async ({ page }, testInfo) => {
            await useTheme(page, 'dark');
            await useBangla(page);
            await checkRoute(page, testInfo, name, target, 'bn');
            await expect(page.locator('html')).toHaveAttribute('lang', 'bn');
        });
    });
}
