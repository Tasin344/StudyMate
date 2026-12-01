// The design pass of 2026-11-21, locked in: the public landing page, the course page's single
// primary action + options menu + study-tool tiles, the forecast's headline number and short
// list, the concept map fitting its frame (list first on phones), calm disabled buttons, no
// model names for students, and the install banner only for returning visitors.
import AxeBuilder from '@axe-core/playwright';
import { STATE, api, expect, isMobile, openMoreSheet, showcaseCourse, test, settled } from './fixtures.js';

const WCAG = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa'];
async function serious(page, selector) {
    let builder = new AxeBuilder({ page }).withTags(WCAG);
    if (selector) builder = builder.include(selector);
    await settled(page);
    const scan = await builder.analyze();
    return scan.violations.filter(v => ['serious', 'critical'].includes(v.impact)).map(v => `${v.id}: ${v.nodes.length}`);
}

test.describe('landing page (signed out)', () => {
    test.use({ storageState: { cookies: [], origins: [] } });

    test('the bare address explains StudyMate; deep links and sign-out still reach the sign-in page', async ({ page }) => {
        await page.goto('/');
        await expect(page.getByRole('heading', { level: 1, name: 'Know what will cost you marks. Fix it before the exam.' })).toBeVisible();
        await expect(page).toHaveURL(/#\/$/);  // the first visit's 401 bounce to #/login was undone
        await expect(page.getByRole('heading', { name: 'Measured, not promised' })).toBeVisible();
        await expect(page.getByText('Measured on small test sets written for this project.', { exact: false })).toBeVisible();
        expect(await serious(page)).toEqual([]);

        await page.getByRole('link', { name: 'Create an account' }).first().click();
        await expect(page).toHaveURL(/#\/register$/);
        await page.goto('/#/');
        await page.getByRole('link', { name: 'Sign in' }).click();
        await expect(page.getByRole('heading', { level: 1, name: 'Welcome back' })).toBeVisible();

        // A signed-out deep link is still the sign-in page, not the landing page.
        await page.goto('/#/courses');
        await page.reload();
        await expect(page.getByRole('heading', { level: 1, name: 'Welcome back' })).toBeVisible();
    });

    test('the example card is the demo student\'s live forecast, labelled; without one it shows no numbers', async ({ page }) => {
        // The e2e server sets LANDING_EXAMPLE_USER=e2e_showcase: the card is its real BIO 101 forecast.
        const live = await (await page.request.get('/api/public/landing-example/')).json();
        expect(live.course.code).toBe('BIO 101');
        expect(Object.keys(live)).not.toContain('username');
        await page.goto('/#/');
        const card = page.getByTestId('landing-example');
        await expect(card.getByTestId('landing-at-risk')).toContainText(String(live.at_risk_marks));
        await expect(card.getByTestId('landing-at-risk')).toContainText(`of ${live.typical_total} marks at risk`);
        await expect(card.getByRole('list', { name: 'The three topics most likely to cost marks' }).getByRole('listitem')).toHaveCount(live.concepts.length);
        await expect(card.getByRole('listitem').first()).toContainText(live.concepts[0].name);
        await expect(card).toContainText('Live example: the demo student\'s forecast for BIO 101');
        if (live.cause) await expect(card).toContainText(`Fix ${live.cause.name} first`);

        await page.route('**/api/public/landing-example/', route => route.fulfill({ status: 404, json: {} }));
        await page.reload();
        await expect(card.getByText('Marks at risk, for you')).toBeVisible();
        await expect(card.getByTestId('landing-at-risk')).toHaveCount(0);
        expect(await serious(page, '[data-testid="landing-example"]')).toEqual([]);
    });

    test('the landing page in Bangla', async ({ page }) => {
        await page.addInitScript(() => window.localStorage.setItem('sm_lang', 'bn'));
        await page.goto('/#/');
        await expect(page.locator('html')).toHaveAttribute('lang', 'bn');
        await expect(page.getByRole('heading', { level: 1, name: 'কোথায় নম্বর হারাবে, জেনে নাও। পরীক্ষার আগেই ঠিক করো।' })).toBeVisible();
        expect(await serious(page)).toEqual([]);
    });
});

test.describe('design of the signed-in pages', () => {
    test.use({ storageState: STATE.showcase });

    test('course page: one primary action, an options menu that works by keyboard, five study tiles', async ({ page }, testInfo) => {
        await page.goto('/#/');
        const { course } = await showcaseCourse(page);
        await page.goto(`/#/courses/${course.id}`);
        await expect(page.getByRole('heading', { level: 1, name: course.title })).toBeVisible();

        const tools = page.getByRole('navigation', { name: 'Study this course' });
        await expect(tools.getByRole('listitem')).toHaveCount(5);
        for (const id of ['course-quiz', 'course-forecast', 'course-mark', 'course-viva', 'course-watch']) await expect(tools.getByTestId(id)).toBeAttached();
        if (!isMobile(testInfo)) {
            // All five in one row on a laptop.
            const tops = await tools.getByRole('listitem').evaluateAll(items => items.map(li => Math.round(li.getBoundingClientRect().top)));
            expect(new Set(tops).size).toBe(1);
        }

        const more = page.getByTestId('course-more');
        await more.focus();
        await page.keyboard.press('Enter');
        const menu = page.getByRole('menu', { name: 'Course options' });
        await expect(menu.getByRole('menuitem', { name: 'Edit course' })).toBeFocused();
        await page.keyboard.press('ArrowDown');
        await expect(menu.getByRole('menuitem', { name: /Share with class|Class sharing/ })).toBeFocused();
        await page.keyboard.press('Escape');
        await expect(menu).toHaveCount(0);
        await expect(more).toBeFocused();

        // Phones: no row of material is squeezed by its buttons; nothing scrolls sideways.
        const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
        expect(overflow).toBeLessThanOrEqual(0);
        const row = page.getByTestId('document-row').first();
        const [title, rowBox] = [await row.locator('h3').locator('xpath=../..').boundingBox(), await row.boundingBox()];
        expect(title.width / rowBox.width).toBeGreaterThan(isMobile(testInfo) ? 0.6 : 0.4);
        expect(await serious(page, 'main')).toEqual([]);
    });

    test('forecast: the marks at risk lead, eight topics first, mastery coloured like the map', async ({ page }) => {
        await page.goto('/#/');
        const { course } = await showcaseCourse(page);
        await page.goto(`/#/forecast/${course.id}`);
        const atRisk = page.getByTestId('at-risk');
        await expect(atRisk).toHaveText(/^≈ [\d.]+ of 60 marks at risk$/);
        const size = await atRisk.locator('span').nth(1).evaluate(el => parseFloat(getComputedStyle(el).fontSize));
        expect(size).toBeGreaterThanOrEqual(56);

        const concepts = page.getByTestId('forecast-concept');
        const total = (await api(page, 'GET', `learner/forecast/?course=${course.id}`)).concepts.length;
        expect(total).toBeGreaterThan(8);
        await expect(concepts).toHaveCount(8);
        await page.getByTestId('forecast-all').click();
        await expect(concepts).toHaveCount(total);
        await page.getByTestId('forecast-all').click();
        await expect(concepts).toHaveCount(8);

        // A weak mastery bar is rose (as on the concept map), never the "good" green.
        const weak = concepts.filter({ hasText: /· Weak/ }).first();
        await expect(weak.locator('.bg-rose')).toHaveCount(1);
        await expect(weak.locator('.bg-emerald')).toHaveCount(0);
        expect(await serious(page, 'main')).toEqual([]);
    });

    test('concept map: fits its frame on a laptop, opens as a list on a phone, and the side panel says where to start', async ({ page }, testInfo) => {
        await page.goto('/#/');
        const { course } = await showcaseCourse(page);
        await page.goto(`/#/knowledge-map?course=${course.id}`);
        if (isMobile(testInfo)) {
            await expect(page.getByRole('table', { name: 'Concepts with their mastery and prerequisites' })).toBeVisible();
            await expect(page.getByRole('tab', { name: /List/ })).toHaveAttribute('aria-selected', 'true');
        } else {
            const svg = page.locator('svg.cm-svg');
            await expect(svg).toBeVisible();
            const fit = await svg.evaluate(el => {
                const frame = el.parentElement;
                const boxes = [...el.querySelectorAll('.cm-node')].map(g => g.getBoundingClientRect());
                let overlaps = 0;
                for (let i = 0; i < boxes.length; i++) for (let j = i + 1; j < boxes.length; j++) {
                    const a = boxes[i], b = boxes[j];
                    if (a.x < b.x + b.width - 4 && b.x < a.x + a.width - 4 && a.y < b.y + b.height - 4 && b.y < a.y + a.height - 4) overlaps++;
                }
                return { sideways: frame.scrollWidth - frame.clientWidth, overlaps, nodes: boxes.length };
            });
            expect(fit.nodes).toBeGreaterThan(10);
            expect(fit.sideways).toBeLessThanOrEqual(1);
            expect(fit.overlaps).toBe(0);
        }
        const panel = page.getByRole('complementary', { name: 'Where you stand' });
        await expect(panel).toBeVisible();
        const start = panel.getByRole('region', { name: 'Start with these' });
        await start.getByRole('button').first().click();
        await expect(page.getByRole('button', { name: 'Close the concept' })).toBeVisible();
    });

    test('tutor: no model names for students, the answer language is a labelled choice', async ({ page }) => {
        await page.goto('/#/');
        const { course } = await showcaseCourse(page);
        await page.goto(`/#/courses/${course.id}`);
        if (!isMobile(test.info())) {
            // The answer language sits in the composer's "Answer settings" popover.
            await page.getByRole('region', { name: 'Course tutor' }).getByTestId('answer-settings').click();
            const language = page.getByRole('radiogroup', { name: 'Answer language' });
            await expect(language.getByRole('radio')).toHaveCount(3);
            await expect(language.getByRole('radio', { name: 'Auto' })).toHaveAttribute('aria-checked', /true|false/);
        }
        await expect(page.getByText(/gemini|gpt-|llama|claude/i)).toHaveCount(0);
    });

    test('a disabled primary button is a calm grey, not a half-transparent orange', async ({ page }) => {
        await page.goto('/#/');
        const { course } = await showcaseCourse(page);
        await page.goto(`/#/forecast/${course.id}`);
        const upload = page.getByRole('button', { name: 'Upload paper' });
        await expect(upload).toBeDisabled();
        const style = await upload.evaluate(el => { const cs = getComputedStyle(el); return { bg: cs.backgroundColor, opacity: cs.opacity }; });
        expect(style.opacity).toBe('1');
        expect(style.bg).not.toMatch(/249,\s*115,\s*22/);  // not the orange (#f97316) at any alpha
    });
});

test.describe('projector mode', () => {
    test.use({ storageState: STATE.showcase });

    test('a switch turns on high contrast and larger text, it lasts, and Alt+Shift+P turns it off', async ({ page }, testInfo) => {
        await page.goto('/#/');
        const { course } = await showcaseCourse(page);
        await page.goto(`/#/forecast/${course.id}`);
        await expect(page.getByRole('heading', { level: 1, name: 'What will cost you marks' })).toBeVisible();
        const html = page.locator('html');
        await expect(html).not.toHaveClass(/projector/);
        if (isMobile(testInfo)) {
            const sheet = await openMoreSheet(page);
            await sheet.getByRole('switch', { name: 'Projector mode' }).click();
            await expect(sheet.getByRole('switch', { name: 'Projector mode' })).toHaveAttribute('aria-checked', 'true');
            await page.keyboard.press('Escape');
        } else {
            await page.getByRole('button', { name: 'Account menu' }).click();
            await page.getByRole('menuitemcheckbox', { name: 'Projector mode' }).click();
        }
        await expect(html).toHaveClass(/projector/);
        await expect(html).toHaveClass(/light/);
        await expect.poll(() => page.evaluate(() => getComputedStyle(document.documentElement).fontSize)).toBe('18px');
        // The primary button is white on the deepest orange (#9a3412), not dark text on bright orange.
        const practise = page.getByRole('button', { name: 'Practise these' });
        if (await practise.count()) {
            expect(await practise.evaluate(el => getComputedStyle(el).backgroundColor)).not.toMatch(/249,\s*115,\s*22/);
        }
        expect(await serious(page)).toEqual([]);

        await page.reload();
        await expect(html).toHaveClass(/projector/);
        await page.keyboard.press('Alt+Shift+P');
        await expect(html).not.toHaveClass(/projector/);
        await expect.poll(() => page.evaluate(() => getComputedStyle(document.documentElement).fontSize)).toBe('16px');
    });

    test('?projector=1 in the address turns it on (for the presenting laptop)', async ({ page }) => {
        await page.goto('/?projector=1#/');
        await expect(page.locator('html')).toHaveClass(/projector/);
        await page.goto('/?projector=0#/');
        await expect(page.locator('html')).not.toHaveClass(/projector/);
    });
});
