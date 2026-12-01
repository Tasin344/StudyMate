// Design pass 2, workstream A (study surfaces), locked in by measurement: the tutor composer (mic and
// send as tall as the question box and on its line, one "Answer settings" control), the tutor page's
// conversation filling the screen above the phone's bottom bar, the chat list's delete shown on hover
// or focus only, the course tutor's welcome sized to its content, material snippets that never repeat
// the title (row actions in a menu), and the dashboard (one primary action, balanced columns, a kind
// streak, course badges from the code's letters).
import AxeBuilder from '@axe-core/playwright';
import { STATE, api, createCourse, expect, isMobile, seededCourse, showcaseCourse, test, unique, settled } from './fixtures.js';

const WCAG = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa'];
async function serious(page, selector) {
    let builder = new AxeBuilder({ page }).withTags(WCAG);
    if (selector) builder = builder.include(selector);
    await settled(page);
    const scan = await builder.analyze();
    return scan.violations.filter(v => ['serious', 'critical'].includes(v.impact)).map(v => `${v.id}: ${v.nodes.length}`);
}

// ta / mic / send of one composer, measured in one go.
async function composerBoxes(scope) {
    return scope.getByTestId('composer').evaluate(form => {
        const box = el => { const r = el.getBoundingClientRect(); return { top: r.top, bottom: r.bottom, height: r.height }; };
        return {
            ta: box(form.querySelector('textarea')),
            mic: box(form.querySelector('[data-testid="voice-input"]')),
            send: box(form.querySelector('button[type="submit"]')),
        };
    });
}

test.describe('study surfaces (showcase)', () => {
    test.use({ storageState: STATE.showcase });

    test('dashboard: one primary action + options menu, balanced columns, a kind streak, code badges', async ({ page }, testInfo) => {
        await page.goto('/#/');
        await expect(page.getByRole('heading', { level: 2, name: 'Today' })).toBeVisible();
        await expect(page.getByRole('heading', { level: 1 })).not.toContainText('Good night');

        const header = page.locator('main header').first();
        await expect(header.locator('a, button')).toHaveCount(2);
        await expect(header.getByRole('link', { name: 'Ask the tutor' })).toBeVisible();
        await header.getByRole('button', { name: 'More actions' }).click();
        const menu = page.getByRole('menu', { name: 'More actions' });
        await expect(menu.getByRole('menuitem')).toHaveText([/Practise a viva/, /New course/]);
        await page.keyboard.press('Escape');
        await expect(menu).toHaveCount(0);

        const progress = page.getByTestId('dashboard-progress');
        await expect(progress).not.toContainText(/(^|\D)0\s*day streak/);
        const badges = await page.getByTestId('course-initials').allTextContents();
        expect(badges.length).toBeGreaterThan(0);
        expect(badges).toContain('BIO');

        const layout = await page.evaluate(() => {
            const main = document.querySelector('[data-testid="dashboard-main"]').getBoundingClientRect();
            const aside = document.querySelector('[data-testid="dashboard-progress"]').getBoundingClientRect();
            return { main: main.bottom, aside: aside.bottom, sameRow: Math.abs(main.top - aside.top) < 2,
                     sideways: document.documentElement.scrollWidth - document.documentElement.clientWidth };
        });
        expect(layout.sideways).toBeLessThanOrEqual(0);
        if (!isMobile(testInfo)) {
            expect(layout.sameRow).toBe(true);
            expect(Math.abs(layout.main - layout.aside)).toBeLessThanOrEqual(2);
        }
    });

    test('materials: the snippet never starts with the title; Download and Remove are in the row menu', async ({ page }) => {
        await page.goto('/#/');
        const { course } = await showcaseCourse(page);
        await page.goto(`/#/courses/${course.id}`);
        const rows = page.getByTestId('document-row');
        await expect(rows.first()).toBeVisible();
        const repeats = await rows.evaluateAll(list => {
            const norm = s => String(s || '').toLowerCase().replace(/[^\p{L}\p{M}\p{N}]+/gu, ' ').trim();
            return list.map(row => {
                const title = norm(row.querySelector('h3').textContent);
                const snippet = norm((row.querySelector('[data-testid="document-snippet"]') || {}).textContent);
                return { title, snippet, repeats: !!snippet && snippet.startsWith(title) };
            });
        });
        expect(repeats.filter(r => r.snippet).length).toBeGreaterThan(0);
        expect(repeats.filter(r => r.repeats)).toEqual([]);

        const row = rows.first();
        await expect(row.getByRole('link', { name: 'Read' })).toBeVisible();
        await expect(row.locator('a[href*="/download/"]')).toHaveCount(0);
        const options = row.getByTestId('document-options');
        await options.click();
        const menu = page.getByRole('menu');
        await expect(menu.getByRole('menuitem', { name: 'Download' })).toHaveAttribute('href', /\/api\/documents\/[0-9a-f-]+\/download\/$/);
        await expect(menu.getByRole('menuitem', { name: 'Remove' })).toBeVisible();
        await page.keyboard.press('Escape');
        await expect(menu).toHaveCount(0);
        await expect(options).toBeFocused();
    });

    test('composer: mic and send are as tall as the question box and on its line; settings fold into one control', async ({ page }, testInfo) => {
        await page.goto('/#/');
        const { course } = await showcaseCourse(page);
        await page.goto(`/#/courses/${course.id}`);
        if (isMobile(testInfo)) await page.getByRole('tab', { name: /Tutor/ }).click();
        const tutor = page.getByRole('region', { name: 'Course tutor' });
        await expect(tutor.getByLabel('Your question')).toBeEnabled();

        const c = await composerBoxes(tutor);
        for (const b of [c.mic, c.send]) {
            expect(Math.abs(b.height - c.ta.height)).toBeLessThanOrEqual(1);
            expect(Math.abs(b.bottom - c.ta.bottom)).toBeLessThanOrEqual(1);
        }

        // One control instead of two rows of toggles; it opens upward and keeps every option.
        const settings = tutor.getByTestId('answer-settings');
        await expect(settings).toContainText(/Explain|Hint|Detailed/);
        await expect(tutor.getByRole('radiogroup', { name: 'Answer mode' })).toHaveCount(0);
        await settings.click();
        const panel = tutor.getByRole('dialog', { name: 'Answer settings' });
        await expect(panel.getByRole('radiogroup', { name: 'Answer mode' }).getByRole('radio')).toHaveCount(3);
        await expect(panel.getByRole('switch', { name: 'Strict mode' })).toBeVisible();
        await expect(panel.getByRole('radiogroup', { name: 'Answer language' }).getByRole('radio')).toHaveCount(3);
        await expect(panel.getByRole('radio', { checked: true }).first()).toBeFocused();
        const [p, s] = [await panel.boundingBox(), await settings.boundingBox()];
        expect(p.y + p.height).toBeLessThanOrEqual(s.y + 1);
        expect(await serious(page, '[data-testid="course-tutor"]')).toEqual([]);
        await page.keyboard.press('Escape');
        await expect(panel).toHaveCount(0);
        await expect(settings).toBeFocused();
    });
});

test.describe('tutor surfaces (student)', () => {
    test.use({ storageState: STATE.student });

    test('course tutor: an empty chat is a short welcome with suggested questions, not a tall empty box', async ({ page }, testInfo) => {
        await page.goto('/#/');
        const course = await createCourse(page, testInfo, 'Welcome');
        try {
            await page.goto(`/#/courses/${course.id}`);
            if (isMobile(testInfo)) await page.getByRole('tab', { name: /Tutor/ }).click();
            const tutor = page.getByRole('region', { name: 'Course tutor' });
            await expect(tutor).toHaveAttribute('data-view', 'empty');
            await expect(tutor.getByText(`Ask your ${course.code} tutor`)).toBeVisible();
            await expect(tutor.getByTestId('tutor-suggestions').getByRole('button')).toHaveCount(4);
            // Sized to its content: the question box follows the welcome without a gap.
            const gap = await tutor.evaluate(sec => {
                const welcome = sec.querySelector('[data-testid="tutor-welcome"]').getBoundingClientRect();
                const form = sec.querySelector('[data-testid="composer"]').getBoundingClientRect();
                return form.top - welcome.bottom;
            });
            expect(gap).toBeLessThanOrEqual(32);
            expect(await serious(page, '[data-testid="course-tutor"]')).toEqual([]);
        } finally {
            await api(page, 'DELETE', `courses/${course.id}/`);
        }
    });

    test('tutor page: the conversation fills the screen and the question box stays above the bottom bar', async ({ page }, testInfo) => {
        const phone = isMobile(testInfo);
        await page.setViewportSize(phone ? { width: 390, height: 844 } : { width: 1440, height: 900 });
        await page.goto('/#/');
        const { course } = await seededCourse(page);
        const session = await api(page, 'POST', 'chats/', { course: course.id, title: unique('Layout chat', testInfo) });
        try {
            await page.goto('/#/chat');
            await page.reload();
            const list = page.getByRole('complementary', { name: 'Chats' });
            await list.getByRole('button', { name: new RegExp(`^${session.title}`) }).click();
            const conversation = page.getByRole('region', { name: 'Conversation' });
            await expect(conversation.getByLabel('Your question')).toBeEnabled();
            const m = await page.evaluate(() => {
                const sec = document.querySelector('[data-testid="chat-conversation"]');
                const ta = sec.querySelector('textarea').getBoundingClientRect();
                const thread = sec.querySelector('.overflow-y-auto').getBoundingClientRect();
                const nav = document.querySelector('.bottom-nav');
                const navTop = nav && getComputedStyle(nav).display !== 'none' ? nav.getBoundingClientRect().top : innerHeight;
                return { taBottom: ta.bottom, thread: thread.height, navTop, scrollY };
            });
            expect(m.scrollY).toBe(0);
            expect(m.taBottom).toBeLessThanOrEqual(m.navTop - 4);
            expect(m.thread).toBeGreaterThanOrEqual(phone ? 380 : 480);

            if (!phone) {
                // The chat list's delete appears on hover or keyboard focus only (pointer devices).
                // Desktop Chrome has a mouse: (hover: hover). Touch screens always show the button.
                expect(await page.evaluate(() => matchMedia('(hover: hover)').matches)).toBe(true);
                const row = list.getByRole('listitem').filter({ hasText: session.title });
                const del = row.getByRole('button', { name: `Delete chat ${session.title}` });
                await page.evaluate(() => document.activeElement && document.activeElement.blur());
                await page.mouse.move(5, 5);
                await expect.poll(() => del.evaluate(el => getComputedStyle(el).opacity)).toBe('0');
                await row.hover();
                await expect.poll(() => del.evaluate(el => getComputedStyle(el).opacity)).toBe('1');
                await page.mouse.move(5, 5);
                await del.focus();  // keyboard users reach it too
                await expect.poll(() => del.evaluate(el => getComputedStyle(el).opacity)).toBe('1');
            }
        } finally {
            await api(page, 'DELETE', `chats/${session.id}/`);
        }
    });
});

test.describe('the course list deep link', () => {
    test.use({ storageState: STATE.student });

    test('#/courses?new=1 opens the new-course dialog (the dashboard\'s "New course")', async ({ page }) => {
        await page.goto('/#/courses?new=1');
        await expect(page.getByRole('dialog', { name: 'New course' })).toBeVisible();
        await expect(page).toHaveURL(/#\/courses$/);  // the query is dropped: a reload shows the list
    });
});
