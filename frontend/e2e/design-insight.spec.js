// Design pass 2 (2026-11-28), insight surfaces, locked in: the concept map never shows the prior's
// percentage on an untested concept and its labels never overlap; the leaderboard's own row never
// covers the podium and a small board is a plain list; the planner never prints the calendar link;
// the landing page speaks in student words (the technical numbers live on #/how-we-measured); the
// Study tools panel stays short.  Dark and light theme, laptop and phone.
import AxeBuilder from '@axe-core/playwright';
import { STATE, api, expect, isMobile, showcaseCourse, test, useTheme, settled } from './fixtures.js';

const WCAG = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa'];
async function serious(page, selector) {
    let builder = new AxeBuilder({ page }).withTags(WCAG);
    if (selector) builder = builder.include(selector);
    await settled(page);
    const scan = await builder.analyze();
    return scan.violations.filter(v => ['serious', 'critical'].includes(v.impact))
        .map(v => `${v.id}: ${v.nodes.length} (${v.nodes.slice(0, 3).map(n => `${n.target.join(' ')} ${(n.any[0] && n.any[0].message || '').replace('Element has insufficient color contrast of ', '').slice(0, 120)}`).join(' | ')})`);
}
const escapeRe = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');

// ─── leaderboard fixtures ──────────────────────────────────────────────────────
const NAMES = ['Nadia', 'Rafi', 'Sumaiya', 'Ayesha', 'Rifat', 'Osman', 'Nusrat', 'Imran', 'Lamia', 'Sharmin', 'Tanvir', 'Mitu'];
const RULES = { quiz_correct: 10, card: 1, card_daily_cap: 200, viva_max: 50 };
const row = (rank, name, points, extra = {}) => ({ rank, name, points, correct_answers: Math.floor(points / 10), quizzes: 2, cards: points % 10, vivas: 0, is_me: false, ...extra });
function board(count, meRank) {
    const entries = NAMES.slice(0, count).map((name, i) => row(i + 1, name, 900 - i * 40));
    const me = meRank
        ? { ...row(meRank, 'Me', 120, { is_me: true }), hidden: false }
        : { rank: null, name: 'Me', points: 0, correct_answers: 0, quizzes: 0, cards: 0, vivas: 0, is_me: true, hidden: false };
    return { scope: 'overall', period: 'week', since: null, course: null, entries, me, participants: meRank ? 80 : count, courses: [], rules: RULES };
}
async function fakeBoard(page, count, meRank) {
    await page.route(/\/api\/leaderboard\/(\?|$)/, route => route.fulfill({ json: board(count, meRank) }));
}

/** Scroll the whole page in steps; at each step, how far the viewer's row overlaps the podium (px). */
const podiumOverlaps = (page) => page.evaluate(() => {
    const out = [];
    const max = document.scrollingElement.scrollHeight - innerHeight;
    for (let y = 0; y <= max + 1; y += Math.max(40, Math.floor(max / 12) || 40)) {
        window.scrollTo(0, y);
        const pod = document.querySelector('.lb-podium'), me = document.querySelector('[data-testid=leaderboard-me-pinned]');
        if (!pod || !me) { out.push(0); continue; }
        const a = pod.getBoundingClientRect(), b = me.getBoundingClientRect();
        out.push(Math.max(0, Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top)));
    }
    window.scrollTo(0, 0);
    return out;
});

for (const theme of ['dark', 'light']) {
    test.describe(`insight surfaces, ${theme} theme`, () => {
        test.beforeEach(async ({ page }) => { await useTheme(page, theme); });

        test.describe('signed in as the showcase student', () => {
            test.use({ storageState: STATE.showcase });

            test('concept map: untested concepts show "?" and "Not tested yet", never a percentage; no label overlaps', async ({ page }, testInfo) => {
                await page.goto('/#/');
                const { course } = await showcaseCourse(page);
                const map = await api(page, 'GET', `learner/map/?course=${course.id}`);
                const untested = map.nodes.filter(n => n.band === 'unknown');
                for (const n of map.nodes) expect(typeof n.evidence, 'the API says how much evidence there is').toBe('number');
                await page.goto(`/#/knowledge-map?course=${course.id}`);

                if (isMobile(testInfo)) {
                    // Phones open on the list: an untested row has the badge and no percentage.
                    const table = page.getByRole('table', { name: 'Concepts with their mastery and prerequisites' });
                    await expect(table).toBeVisible();
                    for (const n of untested.slice(0, 4)) {
                        const cell = table.getByRole('row', { name: new RegExp(`^${escapeRe(n.name)}`) }).locator('td').first();
                        await expect(cell).toHaveText('Not tested yet');
                    }
                    await page.getByRole('tab', { name: /Map/ }).click();
                }
                const svg = page.locator('svg.cm-svg');
                await expect(svg).toBeVisible();
                // Every measurement in one evaluate: the same render.
                const m = await svg.evaluate(el => {
                    const frame = el.parentElement;
                    const nodes = [...el.querySelectorAll('g.cm-node')];
                    const names = nodes.map(g => g.querySelector('.cm-name').getBoundingClientRect());
                    const discs = nodes.map(g => g.querySelector('.cm-disc').getBoundingClientRect());
                    const ov = (a, b) => a.left < b.right - 1 && b.left < a.right - 1 && a.top < b.bottom - 1 && b.top < a.bottom - 1;
                    let labels = 0, labelDisc = 0;
                    for (let i = 0; i < nodes.length; i++) for (let j = 0; j < nodes.length; j++) {
                        if (i < j && ov(names[i], names[j])) labels++;
                        if (i !== j && ov(names[i], discs[j])) labelDisc++;
                    }
                    const untestedNodes = nodes.filter(g => g.dataset.untested);
                    const buttons = [...document.querySelectorAll('button[aria-label="Zoom in"], button[aria-label="Zoom out"], button[aria-label="Reset the view"]')].map(b => b.getBoundingClientRect());
                    let covered = 0;
                    for (const b of buttons) for (const g of nodes) { const r = g.getBoundingClientRect(); if (b.left < r.right && r.left < b.right && b.top < r.bottom && r.top < b.bottom) covered++; }
                    return {
                        nodes: nodes.length, untested: untestedNodes.length, labels, labelDisc, covered,
                        pctOnUntested: untestedNodes.filter(g => /%/.test(g.textContent) || /\d+\s*%/.test(g.querySelector('[role]').getAttribute('aria-label'))).length,
                        sideways: frame.scrollWidth - frame.clientWidth,
                    };
                });
                expect(m.nodes).toBe(map.nodes.length);
                expect(m.untested).toBe(untested.length);
                expect(m.pctOnUntested, 'no percentage on an untested concept').toBe(0);
                expect(m.labels, 'concept names overlapping each other').toBe(0);
                expect(m.labelDisc, 'a concept name over another concept').toBe(0);
                expect(m.covered, 'zoom buttons over a concept').toBe(0);
                expect(m.sideways).toBeLessThanOrEqual(1);
                if (untested.length) {
                    await expect(page.getByRole('button', { name: `Not tested yet: ${untested[0].name}` })).toBeVisible();
                }

                // "Start with these": an untested concept says so instead of showing a percentage.
                const start = page.getByRole('complementary', { name: 'Where you stand' }).getByRole('region', { name: 'Start with these' });
                await expect(start).toBeVisible();
                for (const item of await start.getByRole('listitem').all()) {
                    const text = await item.innerText();
                    if (text.includes('Not tested yet')) expect(text).not.toMatch(/\d\s*%/);
                }
                expect(await serious(page, 'main')).toEqual([]);
            });

            test('leaderboard: the own row never covers the podium; a small board is a list with an invitation', async ({ page }) => {
                // A full board, the viewer 57th: the row floats at the window's bottom while scrolling, never over the podium.
                await fakeBoard(page, 12, 57);
                await page.goto('/#/leaderboard');
                await expect(page.getByTestId('podium-spot')).toHaveCount(3);
                await expect(page.getByTestId('leaderboard-me-pinned')).toHaveAttribute('data-floating', 'true');
                expect(Math.max(...await podiumOverlaps(page))).toBe(0);

                // Three people, the viewer not ranked: the row sits in the flow below the podium.
                await page.unroute(/\/api\/leaderboard\/(\?|$)/);
                await fakeBoard(page, 3, null);
                await page.reload();
                await expect(page.getByTestId('podium-spot')).toHaveCount(3);
                const pinned = page.getByTestId('leaderboard-me-pinned');
                await expect(pinned).toHaveAttribute('data-floating', 'false');
                expect(Math.max(...await podiumOverlaps(page))).toBe(0);
                const gap = await page.evaluate(() => document.querySelector('[data-testid=leaderboard-me-pinned]').getBoundingClientRect().top
                    - document.querySelector('.lb-podium').getBoundingClientRect().bottom);
                expect(gap).toBeGreaterThanOrEqual(8);
                await expect(page.getByTestId('leaderboard-my-rank')).toHaveText('Not ranked yet');
                await expect(page.getByTestId('leaderboard-earn')).toHaveAttribute('href', '#/quizzes');

                // Two people: no half-empty podium - a ranked list and an invitation line.
                await page.unroute(/\/api\/leaderboard\/(\?|$)/);
                await fakeBoard(page, 2, null);
                await page.reload();
                await expect(page.getByTestId('leaderboard-board')).toBeVisible();
                await expect(page.getByTestId('podium-spot')).toHaveCount(0);
                await expect(page.getByTestId('leaderboard-list').getByRole('listitem')).toHaveCount(2);
                await expect(page.getByTestId('leaderboard-sparse')).toContainText('Only 2 students on this board so far');
                const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
                expect(overflow).toBeLessThanOrEqual(0);
                expect(await serious(page, 'main')).toEqual([]);
            });
        });

        test.describe('signed in as a student', () => {
            test.use({ storageState: STATE.student });

            test('planner: the calendar link is never printed; the focus timer and calendar cards are compact', async ({ page }) => {
                await page.goto('/#/planner');
                await expect(page.getByRole('heading', { level: 1, name: 'Your plan' })).toBeVisible();
                const { url } = await api(page, 'GET', 'calendar/feed/');
                const card = page.getByRole('region', { name: 'Sync with your calendar' });
                await expect(card.getByRole('button', { name: 'Connect a calendar' })).toBeVisible();
                const shown = () => page.evaluate(u => document.body.innerText.includes(u)
                    || [...document.querySelectorAll('input, textarea')].some(i => i.value.includes(u)), url);
                expect(await shown(), 'raw calendar URL on the page').toBe(false);
                expect(await serious(page, 'main')).toEqual([]);
                const heights = await page.evaluate(() => ['section[aria-labelledby=focus-h]', '[data-testid=calendar-sync]']
                    .map(s => Math.round(document.querySelector(s).getBoundingClientRect().height)));
                for (const h of heights) expect(h).toBeLessThanOrEqual(300);
                await card.getByRole('button', { name: 'Connect a calendar' }).click();
                const dialog = page.getByRole('dialog', { name: 'Sync with your calendar' });
                await expect(dialog.getByRole('button', { name: 'Copy calendar link' })).toBeVisible();
                expect(await shown(), 'raw calendar URL in the dialog').toBe(false);
                // Scan once the dialog's entrance animation is over (a half-faded colour is not the real one).
                await page.waitForFunction(() => document.getAnimations().every(a => a.playState !== 'running' || a.effect.getTiming().iterations === Infinity));
                expect(await serious(page, '[role=dialog]')).toEqual([]);
                await dialog.getByRole('button', { name: 'Close' }).click();
                // One primary action in the header; the rest in the options menu.
                await expect(page.locator('main header .btn-solid')).toHaveCount(1);
                await expect(page.getByTestId('planner-more')).toHaveAttribute('aria-haspopup', 'menu');
            });
        });

        test.describe('signed out', () => {
            test.use({ storageState: { cookies: [], origins: [] } });

            test('landing: student words (no F1 / NDCG / MRR), three product previews, and a working "How we measured"', async ({ page }) => {
                await page.goto('/');
                await expect(page.getByRole('heading', { name: 'Measured, not promised' })).toBeVisible();
                await expect(page.getByTestId('landing-previews').getByRole('listitem')).toHaveCount(3);
                const text = await page.locator('body').innerText();
                expect(text).not.toMatch(/NDCG|MRR|\bF1\b|hit@/);
                const proof = page.getByTestId('landing-proof');
                await expect(proof).toContainText('98.5%');
                await expect(proof).toContainText('182 test sentences');
                const stages = await page.evaluate(() => [...document.querySelectorAll('.lp-stage')].map(e => e.scrollHeight - e.clientHeight));
                for (const s of stages) expect(s, 'a preview cut off').toBeLessThanOrEqual(1);
                expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0);
                expect(await serious(page)).toEqual([]);

                await page.getByRole('link', { name: 'How we measured' }).click();
                await expect(page).toHaveURL(/#\/how-we-measured$/);
                await expect(page.getByRole('heading', { level: 1, name: 'How we measured' })).toBeVisible();
                await expect(page.getByTestId('how-we-measured')).toContainText('NDCG@5 0.733');
                await expect(page.getByTestId('how-we-measured')).toContainText('182 labelled sentences');
                expect(await serious(page)).toEqual([]);
                // A fresh load of the deep link is not bounced to the sign-in page.
                await page.reload();
                await expect(page.getByRole('heading', { level: 1, name: 'How we measured' })).toBeVisible();
            });
        });
    });
}

test.describe('menu size', () => {
    test.use({ storageState: STATE.student });
    test.skip(({ isMobile: phone }) => phone, 'desktop header');

    test('the Study tools panel lists at most 12 pages; course tools light up their parent page', async ({ page }) => {
        await page.goto('/#/');
        const header = page.getByRole('navigation', { name: 'Primary' }).first();
        await header.getByRole('button', { name: 'Study tools' }).click();
        const count = await page.locator('#study-tools').getByRole('link').count();
        expect(count).toBeLessThanOrEqual(12);
        await page.keyboard.press('Escape');
        await page.goto('/#/exam-prep');
        await expect(page.getByRole('heading', { level: 1 })).toBeVisible();
        await expect(header.getByRole('link', { name: 'Planner' })).toHaveAttribute('aria-current', 'true');
    });
});
