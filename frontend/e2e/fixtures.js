// Shared fixtures and helpers for the StudyMate end-to-end suite.
import { fileURLToPath } from 'node:url';
import { test as base, expect } from '@playwright/test';

export { expect };

export const USERS = { student: 'e2e_student', staff: 'e2e_staff', friend: 'e2e_friend' };

/** Stored sessions written by global.setup.js (gitignored). */
export const STATE = Object.fromEntries(
    Object.keys(USERS).map(key => [key, fileURLToPath(new URL(`.auth/${key}.json`, import.meta.url))]),
);

export const PASSWORD = process.env.E2E_PASSWORD || '';

/** A name that is unique per run and per project, so parallel projects never collide. */
export const unique = (prefix, testInfo) => `${prefix} ${testInfo.project.name} ${Date.now().toString(36)}${Math.floor(Math.random() * 1e4)}`;

/**
 * ``test`` with an automatic guard: an uncaught exception in the page or a
 * Content-Security-Policy violation fails the test that caused it.
 */
export const test = base.extend({
    page: async ({ page }, use) => {
        const errors = [];
        page.on('pageerror', err => errors.push(`pageerror: ${err.message}`));
        await page.addInitScript(() => {
            document.addEventListener('securitypolicyviolation', e => {
                console.error(`CSP violation: ${e.violatedDirective} ${e.blockedURI}`);
            });
        });
        page.on('console', msg => {
            if (msg.type() === 'error' && msg.text().startsWith('CSP violation')) errors.push(msg.text());
        });
        await use(page);
        expect(errors, 'uncaught page errors / CSP violations').toEqual([]);
    },
});

/** Open a hash route and wait until the app has rendered its page heading. */
export async function openRoute(page, hash) {
    await page.goto(`/${hash.startsWith('#') ? hash : `#${hash}`}`);
    await expect(page.locator('h1').first()).toBeVisible();
}

/** Set the colour theme before the app boots (the Shell reads localStorage). */
export async function useTheme(page, theme) {
    await page.addInitScript(t => { window.localStorage.setItem('sm_theme', t); }, theme);
}

async function csrf(context) {
    const cookies = await context.cookies();
    const token = cookies.find(c => c.name === 'csrftoken');
    return token ? token.value : '';
}

/**
 * Call the JSON API with the session of ``page`` (setup data that is not
 * the subject of the test: ids, a quiz to open, ...).
 */
export async function api(page, method, path, data) {
    const ctx = page.context();
    if (!(await csrf(ctx))) await ctx.request.get('/');
    const res = await ctx.request.fetch(`/api/${path.replace(/^\//, '')}`, {
        method,
        data,
        headers: { 'X-CSRFToken': await csrf(ctx), Accept: 'application/json' },
    });
    const text = await res.text();
    if (!res.ok()) throw new Error(`${method} /api/${path} -> ${res.status()}: ${text.slice(0, 300)}`);
    return text ? JSON.parse(text) : null;
}

export const listOf = d => (Array.isArray(d) ? d : (d && d.results) || []);

/** The seeded course of e2e_student and its documents (by file type). */
export async function seededCourse(page) {
    const courses = listOf(await api(page, 'GET', 'courses/?page_size=100'));
    const course = courses.find(c => c.code === 'E2E101');
    if (!course) throw new Error('Seeded course E2E101 is missing: run `manage.py seed_e2e`.');
    const docs = listOf(await api(page, 'GET', `documents/?course=${course.id}&page_size=100`));
    const pdf = docs.find(d => d.file_type === 'pdf' && d.title === 'Cell biology handout');
    const txt = docs.find(d => d.file_type === 'txt' && d.title === 'Photosynthesis notes');
    return { course, pdf, txt };
}

/** Generate a practice quiz on the seeded course through the API. */
export async function generateQuiz(page, courseId, count = 6) {
    return api(page, 'POST', 'generate/quiz/', { course: courseId, count, difficulty: 'easy' });
}

/** True for the phone project. */
export const isMobile = testInfo => testInfo.project.name === 'mobile';

/** Skip the tests of the enclosing describe block on the phone project. */
export const desktopOnly = () => test.skip(({ isMobile: phone }) => phone, 'desktop-only journey');

/** A username-safe unique token (letters, digits, underscore). */
export const uniqueSlug = (prefix, testInfo) => `${prefix}_${testInfo.project.name[0]}${Date.now().toString(36)}${Math.floor(Math.random() * 1e5)}`;

/** Sign out through the account menu (desktop) or the More sheet (phone). */
export async function signOut(page, testInfo) {
    if (isMobile(testInfo)) {
        const sheet = await openMoreSheet(page);
        await sheet.getByRole('button', { name: 'Sign out' }).click();
    } else {
        await page.getByRole('button', { name: 'Account menu' }).click();
        await page.getByRole('menuitem', { name: 'Sign out' }).click();
    }
}

/** Open the mobile More sheet and return it. */
export async function openMoreSheet(page) {
    await page.locator('nav.bottom-nav').getByRole('button', { name: 'More' }).click();
    const sheet = page.getByRole('dialog', { name: 'More' });
    await expect(sheet).toBeVisible();
    return sheet;
}
