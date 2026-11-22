// 7. Phone layout (mobile project only): the bottom navigation, the More
// sheet, no sideways scrolling on the main routes, and the bottom banners
// (email verification + install prompt) stacked clear of each other and of
// the bottom nav, in English and in Bangla.
import fs from 'node:fs';
import { STATE, api, expect, openMoreSheet, test, uniqueSlug } from './fixtures.js';

const BN = JSON.parse(fs.readFileSync(new URL('../src/locales/bn.json', import.meta.url), 'utf8'));

test.describe('phone navigation', () => {
    test.use({ storageState: STATE.student });

    test('the bottom nav reaches Dashboard, Courses, Tutor and Planner', async ({ page }) => {
        await page.goto('/#/courses');
        const nav = page.locator('nav.bottom-nav');
        await expect(nav).toBeVisible();
        const stops = [
            ['Home', /#\/$/, /^Good (morning|afternoon|evening|night)/],
            ['Courses', /#\/courses$/, 'Your courses'],
            ['Tutor', /#\/chat$/, 'Ask anything'],
            ['Planner', /#\/planner$/, 'Your plan'],
        ];
        for (const [label, url, heading] of stops) {
            const link = nav.getByRole('link', { name: label });
            await link.click();
            await expect(page).toHaveURL(url);
            await expect(link).toHaveAttribute('aria-current', 'page');
            await expect(page.getByRole('heading', { level: 1 }).first()).toHaveText(heading);
        }
    });

    test('the More sheet lists Settings and Notifications and opens them', async ({ page }) => {
        await page.goto('/#/');
        let sheet = await openMoreSheet(page);
        for (const name of ['Settings', 'Notifications', 'Help & feedback', 'Study groups', 'Flashcards']) {
            await expect(sheet.getByRole('link', { name })).toBeVisible();
        }
        await expect(sheet.getByRole('link', { name: 'Admin console' })).toHaveCount(0);
        await sheet.getByRole('link', { name: 'Settings' }).click();
        await expect(page).toHaveURL(/#\/settings$/);
        await expect(sheet).toHaveCount(0);

        sheet = await openMoreSheet(page);
        await sheet.getByRole('link', { name: 'Notifications' }).click();
        await expect(page).toHaveURL(/#\/notifications$/);
        await expect(page.getByRole('heading', { level: 1, name: 'Stay on track' })).toBeVisible();
    });

    const ROUTES = [
        '#/', '#/courses', '#/chat', '#/planner', '#/quizzes', '#/review', '#/documents', '#/analytics',
        '#/knowledge-map', '#/profile', '#/settings', '#/notifications', '#/groups', '#/exam-prep', '#/support',
    ];
    test('no main route scrolls sideways at 390 px', async ({ page }) => {
        test.setTimeout(120_000);
        const wide = [];
        for (const route of ROUTES) {
            await page.goto(`/${route}`);
            await expect(page.getByRole('heading', { level: 1 }).first()).toBeVisible();
            await expect(page.locator('main .animate-pulse')).toHaveCount(0);
            const { scroll, view } = await page.evaluate(() => ({
                scroll: document.documentElement.scrollWidth, view: document.documentElement.clientWidth,
            }));
            if (scroll > view) wide.push(`${route}: ${scroll}px > ${view}px`);
        }
        expect(wide).toEqual([]);
    });
});

/** Register a fresh (unverified) account in this context and sign it in. */
async function signUpUnverified(page, testInfo, language) {
    const username = uniqueSlug('phone', testInfo);
    const password = `Pw-${username}-9x!`;
    await page.goto('/#/login');
    await api(page, 'POST', 'auth/register/', {
        username, email: `${username}@e2e.studymate.test`, full_name: 'Phone Tester',
        password, password_confirm: password, accept_terms: true,
    });
    await api(page, 'POST', 'auth/login/', { username, password });
    await api(page, 'PATCH', 'auth/profile/', { preferred_language: language });
    await page.evaluate(lang => window.localStorage.setItem('sm_lang', lang), language);
    // The install banner is only offered to someone who used the app on 3 different days.
    await page.evaluate(() => window.localStorage.setItem('sm_visit_days', JSON.stringify(['2026-01-01', '2026-01-02', '2026-01-03'])));
}

const overlaps = (a, b) => a.x < b.x + b.width && b.x < a.x + a.width && a.y < b.y + b.height && b.y < a.y + a.height;

for (const [language, names] of [
    ['en', { verify: 'Verify your email address', install: 'Install StudyMate for one-tap access' }],
    ['bn', { verify: BN.verifyEmail.verifyYourEmailAddress, install: BN.ui.installStudymateForOneTap }],
]) {
    test(`the verification prompt and the install banner stack clear of each other and the nav (${language})`, async ({ page }, testInfo) => {
        await signUpUnverified(page, testInfo, language);
        await page.goto('/#/courses');
        await page.reload(); // same-document hash change: boot the app again, now signed in
        await expect(page.locator('html')).toHaveAttribute('lang', language);
        const verify = page.getByRole('complementary', { name: names.verify });
        await expect(verify).toBeVisible();

        // Chromium only offers installation on a real origin: fire the event the app listens for.
        await page.evaluate(() => {
            const e = new Event('beforeinstallprompt', { cancelable: true });
            e.prompt = () => {};
            e.userChoice = Promise.resolve({ outcome: 'dismissed' });
            window.dispatchEvent(e);
        });
        const install = page.getByRole('complementary', { name: names.install });
        await expect(install).toBeVisible();

        const nav = await page.locator('nav.bottom-nav').boundingBox();
        const boxes = { verify: await verify.boundingBox(), install: await install.boundingBox() };
        const viewport = page.viewportSize();
        expect(overlaps(boxes.verify, boxes.install), 'banners overlap').toBe(false);
        for (const [name, box] of Object.entries(boxes)) {
            expect(overlaps(box, nav), `${name} covers the bottom nav`).toBe(false);
            expect(box.x >= 0 && box.x + box.width <= viewport.width && box.y >= 0, `${name} leaves the screen`).toBe(true);
        }

        // Dismissing one leaves the other in place and usable.
        await install.getByRole('button', { name: language === 'en' ? 'Dismiss' : BN.ui.dismiss }).click();
        await expect(install).toHaveCount(0);
        await expect(verify).toBeVisible();
        expect(overlaps(await verify.boundingBox(), nav)).toBe(false);
    });
}
