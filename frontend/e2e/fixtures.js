// Shared fixtures and helpers for the StudyMate end-to-end suite.
import { fileURLToPath } from 'node:url';
import { test as base, expect } from '@playwright/test';

export { expect };

export const USERS = {
    student: 'e2e_student', staff: 'e2e_staff', friend: 'e2e_friend',
    // The showcase course twice: one copy is only looked at, the other's demo quiz is taken (contribution.spec.js).
    showcase: 'e2e_showcase', showcaseQuiz: 'e2e_showcase_quiz',
    // The phone project's copy (the demo quiz can be taken once per seed; projects run in parallel).
    showcaseQuizMobile: 'e2e_showcase_quiz_m',
};

/** Stored sessions written by global.setup.js (gitignored). */
export const STATE = Object.fromEntries(
    Object.keys(USERS).map(key => [key, fileURLToPath(new URL(`.auth/${key}.json`, import.meta.url))]),
);

export const PASSWORD = process.env.E2E_PASSWORD || '';

/** A name that is unique per run and per project, so parallel projects never collide. */
export const unique = (prefix, testInfo) => `${prefix} ${testInfo.project.name} ${Date.now().toString(36)}${Math.floor(Math.random() * 1e4)}`;

/** Console errors that mean the app broke: CSP violations and render crashes caught by the ErrorBoundary. */
const FATAL_CONSOLE = /^(CSP violation|ErrorBoundary:)/;

/**
 * ``test`` with an automatic guard: an uncaught exception in the page, a
 * render crash ("This page hit a problem") or a Content-Security-Policy
 * violation fails the test that caused it.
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
            if (msg.type() === 'error' && FATAL_CONSOLE.test(msg.text())) errors.push(msg.text());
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

/** The showcase course of e2e_showcase (``seed_e2e``): BIO 101, its documents and quizzes by title. */
export async function showcaseCourse(page) {
    const courses = listOf(await api(page, 'GET', 'courses/?page_size=100'));
    const course = courses.find(c => c.code === 'BIO 101');
    if (!course) throw new Error('Showcase course BIO 101 is missing: run `manage.py seed_e2e`.');
    const docs = listOf(await api(page, 'GET', `documents/?course=${course.id}&page_size=100`));
    const quizzes = listOf(await api(page, 'GET', `quizzes/?course=${course.id}&page_size=100`));
    return {
        course,
        doc: title => docs.find(d => d.title.startsWith(title)),
        quiz: title => quizzes.find(q => q.title === title),
    };
}

/** Generate a practice quiz on the seeded course through the API. */
export async function generateQuiz(page, courseId, count = 6) {
    return api(page, 'POST', 'generate/quiz/', { course: courseId, count, difficulty: 'easy' });
}

/** A new course of the signed-in user with a unique code and title. */
export async function createCourse(page, testInfo, prefix = 'Journey') {
    const code = `J${Date.now().toString(36).slice(-5).toUpperCase()}${Math.floor(Math.random() * 90 + 10)}`;
    return api(page, 'POST', 'courses/', { code, title: unique(prefix, testInfo) });
}

/** Upload a TXT document through the API and wait until it is processed. */
export async function uploadText(page, courseId, title, text) {
    const ctx = page.context();
    if (!(await csrf(ctx))) await ctx.request.get('/');
    const res = await ctx.request.post('/api/documents/upload/', {
        multipart: {
            course: String(courseId),
            title,
            file: { name: 'notes.txt', mimeType: 'text/plain', buffer: Buffer.from(text) },
        },
        headers: { 'X-CSRFToken': await csrf(ctx), Accept: 'application/json' },
    });
    expect(res.ok(), `upload: ${res.status()} ${(await res.text()).slice(0, 200)}`).toBeTruthy();
    const doc = await res.json();
    await expect.poll(async () => (await api(page, 'GET', `documents/${doc.id}/`)).status, { timeout: 30_000 }).toBe('ready');
    return doc;
}

export const SAMPLE_NOTES = [
    'Mitochondria',
    '',
    'Mitochondria are the organelles that release energy from glucose during aerobic respiration. They produce ATP, the energy currency of the cell.',
    '',
    'The nucleus stores the genetic material of the cell as DNA and controls which proteins the cell makes.',
    '',
    'Ribosomes build proteins by joining amino acids in the order given by messenger RNA.',
    '',
].join('\n');

/** A course with one ready document and a freshly generated flashcard deck (all cards due). */
export async function freshDeck(page, testInfo, count = 3) {
    const course = await createCourse(page, testInfo, 'Deck course');
    await uploadText(page, course.id, 'Cell organelles', SAMPLE_NOTES);
    const deck = await api(page, 'POST', 'generate/flashcards/', { course: course.id, count });
    return { course, deck };
}

/**
 * A page signed in as another seeded account (``'friend'``, ``'staff'``) in
 * its own browser context, with the same uncaught-error guard as ``page``.
 * Call ``done()`` at the end of the test: it asserts no errors and closes.
 */
export async function pageAs(browser, key, testInfo) {
    const context = await browser.newContext({ ...contextOptions(testInfo), storageState: STATE[key] });
    const page = await context.newPage();
    const errors = [];
    page.on('pageerror', err => errors.push(`pageerror: ${err.message}`));
    page.on('console', msg => {
        if (msg.type() === 'error' && FATAL_CONSOLE.test(msg.text())) errors.push(msg.text());
    });
    return {
        page,
        async done() {
            await context.close();
            expect(errors, `uncaught page errors (${key})`).toEqual([]);
        },
    };
}

/** The options of the current project (viewport, base URL, ...) for a new context. */
function contextOptions(testInfo) {
    const { baseURL, viewport, userAgent, deviceScaleFactor, isMobile: phone, hasTouch, locale, reducedMotion } = testInfo.project.use;
    return { baseURL, viewport, userAgent, deviceScaleFactor, isMobile: phone, hasTouch, locale, reducedMotion };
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

/**
 * Wait for running CSS transitions/animations that end (a theme switch fades colours for 0.25 s):
 * axe measured white text on a half-faded light background once under full-suite load (1.03:1,
 * leaderboard in light theme) while the same check passed 12 of 12 alone. Endless animations
 * (spinners, background drift) are not waited for; 3 s at most.
 */
export async function settled(page) {
    await page.evaluate(() => Promise.race([
        Promise.all(document.getAnimations()
            .filter(a => { const t = a.effect && a.effect.getTiming(); return t && t.iterations !== Infinity; })
            .map(a => a.finished.catch(() => null))),
        new Promise(resolve => setTimeout(resolve, 3000)),
    ]));
}
