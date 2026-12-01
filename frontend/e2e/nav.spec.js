// The navigation (src/components/navigation.js): the four daily destinations
// one click away, everything else grouped - Learn, Practise, Plan & exams - in
// the desktop "Study tools" panel and the phone's More sheet, the account menu
// only about the account.
import AxeBuilder from '@axe-core/playwright';
import { STATE, expect, openMoreSheet, test } from './fixtures.js';

const WCAG = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa'];

test.use({ storageState: STATE.student });

test.describe('navigation groups (desktop)', () => {
    test.skip(({ isMobile }) => isMobile, 'desktop header');

    test('four daily links and a Study tools panel with every study page by group', async ({ page }) => {
        await page.goto('/#/');
        const header = page.getByRole('navigation', { name: 'Primary' }).first();
        await expect(header.getByRole('link')).toHaveText(['Dashboard', 'Courses', 'Tutor', 'Planner']);
        const tools = header.getByRole('button', { name: 'Study tools' });
        await expect(tools).toHaveAttribute('aria-expanded', 'false');
        await tools.click();
        await expect(tools).toHaveAttribute('aria-expanded', 'true');
        const panel = page.locator('#study-tools');
        const groups = {
            Learn: ['Courses', 'Tutor', 'Library', 'Knowledge map'],
            Practise: ['Quizzes', 'Flashcards', 'Viva practice', 'Study groups', 'Leaderboard'],
            'Plan & exams': ['Planner', 'Exam forecast', 'Analytics'],
        };
        // Course tools (watch plan, answer marking) live on the course page; study plans in the planner.
        await expect(panel.getByRole('link')).toHaveCount(12);
        for (const name of ['Watch plan', 'Answer marking', 'Exam prep']) await expect(panel.getByRole('link', { name: new RegExp(`^${name}`) })).toHaveCount(0);
        for (const [group, pages] of Object.entries(groups)) {
            const list = panel.getByRole('list', { name: group });
            await expect(list.getByRole('link')).toHaveCount(pages.length);
            for (const name of pages) await expect(list.getByRole('link', { name: new RegExp(`^${name}`) })).toBeVisible();
        }
        const scan = await new AxeBuilder({ page }).include('header').withTags(WCAG).analyze();
        expect(scan.violations.filter(v => ['serious', 'critical'].includes(v.impact)).map(v => v.id)).toEqual([]);

        // Escape closes it and gives the focus back.
        await page.keyboard.press('Escape');
        await expect(panel).toHaveCount(0);
        await expect(tools).toBeFocused();

        // A page from the panel: it opens, the panel closes, the button shows where you are.
        await tools.click();
        await panel.getByRole('link', { name: /^Exam forecast/ }).click();
        await expect(page).toHaveURL(/#\/forecast/);
        await expect(panel).toHaveCount(0);
        await expect(tools).toHaveClass(/text-accent/);

        // A click elsewhere closes it.
        await tools.click();
        await expect(panel).toBeVisible();
        await page.locator('main').click({ position: { x: 5, y: 5 } });
        await expect(panel).toHaveCount(0);
    });

    test('the account menu is about the account only', async ({ page }) => {
        await page.goto('/#/');
        await page.getByRole('button', { name: 'Account menu' }).click();
        const menu = page.getByRole('menu');
        for (const name of ['Profile', 'Settings', 'Help & feedback', 'Notifications', 'Sign out']) {
            await expect(menu.getByRole('menuitem', { name })).toBeVisible();
        }
        for (const name of ['Flashcards', 'Knowledge map', 'Exam prep', 'Viva practice', 'Admin console']) {
            await expect(menu.getByRole('menuitem', { name })).toHaveCount(0);
        }
    });
});

test.describe('navigation groups (phone)', () => {
    test.skip(({ isMobile }) => !isMobile, 'phone sheet');

    test('the More sheet has the same groups, without the bottom-bar pages, then the account', async ({ page }) => {
        await page.goto('/#/');
        const sheet = await openMoreSheet(page);
        await expect(sheet.getByRole('heading', { level: 2 })).toHaveText(['Learn', 'Practise', 'Plan & exams', 'Account']);
        const learn = sheet.getByRole('region', { name: 'Learn' });
        await expect(learn.getByRole('link')).toHaveText(['Library', 'Knowledge map']);
        await expect(sheet.getByRole('link', { name: 'Courses', exact: true })).toHaveCount(0);
        await sheet.getByRole('region', { name: 'Plan & exams' }).getByRole('link', { name: 'Exam forecast' }).click();
        await expect(page).toHaveURL(/#\/forecast/);
        await expect(page.locator('nav.bottom-nav').getByRole('button', { name: 'More' })).toHaveClass(/text-accent/);
    });
});

test.describe('unknown addresses', () => {
    test('a page that does not exist says so under one top-level heading, with a way back', async ({ page }) => {
        // SQA sweep: the not-found page had no h1 (its title was an h3), so screen readers found no page heading.
        await page.goto('/#/no-such-page');
        await expect(page.getByRole('heading', { level: 1, name: 'Page not found' })).toBeVisible();
        await expect(page.getByRole('heading', { level: 1 })).toHaveCount(1);
        await page.getByRole('link', { name: 'Go to dashboard' }).click();
        await expect(page).toHaveURL(/#\/$/);
    });
});
