// Leaderboard (#/leaderboard): overall and per course, this week / month / all time.
// The layout journeys answer GET /api/leaderboard/ from a fixture (the seeded
// accounts have too little activity for a podium, a long list and a viewer outside
// the top 50); the privacy journey uses the real API and the Settings switch.
import { STATE, api, desktopOnly, expect, test } from './fixtures.js';

const LEADERBOARD = /\/api\/leaderboard\/(\?|$)/;
const COURSES = [
    { key: 'CSE2201', code: 'CSE 2201', title: 'Data Structures' },
    { key: 'MAT2105', code: 'MAT 2105', title: 'Linear Algebra' },
];
const RULES = { quiz_correct: 10, card: 1, card_daily_cap: 200, viva_max: 50 };
const NAMES = ['Nadia', 'Rafi', 'Sumaiya', 'Ayesha', 'Rifat', 'Osman', 'Nusrat', 'Imran', 'Lamia', 'Sharmin', 'Tanvir', 'Mitu'];

const entry = (rank, name, points, extra = {}) => ({
    rank, name, points, correct_answers: Math.floor(points / 10), quizzes: 2, cards: points % 10, vivas: 0, is_me: false, ...extra,
});

/** A board like the server's: 12 students on it, the viewer 57th of 80 (off the list). */
function boardFor(url, { empty = false } = {}) {
    const q = new URL(url).searchParams;
    const scope = q.get('scope') || 'overall';
    const period = q.get('period') || 'week';
    const course = scope === 'course' ? (COURSES.find(c => c.key === q.get('course')) || COURSES[0]) : null;
    const entries = empty ? [] : NAMES.map((name, i) => entry(i + 1, name, 900 - i * 40));
    const me = empty
        ? { rank: null, name: 'Me', points: 0, correct_answers: 0, quizzes: 0, cards: 0, vivas: 0, is_me: true, hidden: false }
        : { ...entry(57, 'Me', 120, { is_me: true }), hidden: false };
    return {
        scope, period, since: null, course, entries, me, participants: empty ? 0 : 80, courses: COURSES, rules: RULES,
    };
}

/** Answer the leaderboard API from the fixture and record every request URL. */
async function fakeBoard(page, options) {
    const seen = [];
    await page.route(LEADERBOARD, route => {
        seen.push(route.request().url());
        return route.fulfill({ json: boardFor(route.request().url(), options) });
    });
    return seen;
}

test.use({ storageState: STATE.student });

test.describe('leaderboard', () => {
    test('podium, ranked list, show all and the viewer pinned when off the list', async ({ page }) => {
        const seen = await fakeBoard(page);
        await page.goto('/#/leaderboard');
        await expect(page.getByRole('heading', { level: 1, name: 'Leaderboard' })).toBeVisible();

        const board = page.getByTestId('leaderboard-board');
        await expect(board.getByTestId('podium-spot')).toHaveCount(3);
        await expect(board.getByTestId('podium-spot').first()).toContainText('Nadia');
        const list = page.getByTestId('leaderboard-list');
        await expect(list.getByRole('listitem')).toHaveCount(8);
        await page.getByRole('button', { name: /Show all 12/ }).click();
        await expect(list.getByRole('listitem')).toHaveCount(9);
        await page.getByRole('button', { name: /Show fewer/ }).click();
        await expect(list.getByRole('listitem')).toHaveCount(8);

        const pinned = page.getByTestId('leaderboard-me-pinned');
        await expect(pinned).toBeVisible();
        await expect(pinned).toContainText('57');
        await expect(pinned).toContainText('You');
        await expect(page.getByTestId('leaderboard-my-rank')).toHaveText('#57');
        expect(new URL(seen[0]).searchParams.get('period')).toBe('week');

        const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
        expect(overflow, 'no sideways scroll').toBeLessThanOrEqual(0);

        await page.getByTestId('leaderboard-how').locator('summary').click();
        await expect(page.getByText(/10 points per correct answer/)).toBeVisible();
    });

    test('course board with a course picker, period switch and a linkable hash', async ({ page }) => {
        const seen = await fakeBoard(page);
        await page.goto('/#/leaderboard');
        await expect(page.getByTestId('leaderboard-board')).toBeVisible();

        const scope = page.getByRole('radiogroup', { name: 'Leaderboard' });
        await Promise.all([
            page.waitForRequest(r => LEADERBOARD.test(r.url()) && r.url().includes('scope=course')),
            scope.getByRole('radio', { name: /Course/ }).click(),
        ]);
        await expect(scope.getByRole('radio', { name: /Course/ })).toHaveAttribute('aria-checked', 'true');
        await expect(page.getByTestId('leaderboard-board')).toContainText('CSE 2201 · Data Structures');
        await expect(page).toHaveURL(/#\/leaderboard\?scope=course&course=CSE2201$/);

        const picker = page.getByTestId('leaderboard-courses');
        await expect(picker.getByRole('radio')).toHaveCount(2);
        await Promise.all([
            page.waitForRequest(r => LEADERBOARD.test(r.url()) && r.url().includes('course=MAT2105')),
            picker.getByRole('radio', { name: 'MAT 2105' }).click(),
        ]);
        await expect(page.getByTestId('leaderboard-board')).toContainText('MAT 2105 · Linear Algebra');

        await Promise.all([
            page.waitForRequest(r => LEADERBOARD.test(r.url()) && r.url().includes('period=all')),
            page.getByRole('radiogroup', { name: 'Period' }).getByRole('radio', { name: 'All time' }).click(),
        ]);
        await expect(page).toHaveURL(/scope=course&course=MAT2105&period=all$/);

        // The hash is the board: a link to another board is followed while the page is open.
        await page.goto('/#/leaderboard?period=month');
        await expect(page.getByRole('radiogroup', { name: 'Period' }).getByRole('radio', { name: 'This month' }))
            .toHaveAttribute('aria-checked', 'true');
        await expect(scope.getByRole('radio', { name: /Overall/ })).toHaveAttribute('aria-checked', 'true');
        await expect(page.getByTestId('leaderboard-courses')).toHaveCount(0);
        const last = new URL(seen[seen.length - 1]).searchParams;
        expect([last.get('scope'), last.get('period')]).toEqual(['overall', 'month']);
    });

    test('an empty board invites the student to earn points', async ({ page }) => {
        await fakeBoard(page, { empty: true });
        await page.goto('/#/leaderboard');
        const empty = page.getByTestId('leaderboard-empty');
        await expect(empty).toContainText('No points yet this week');
        await expect(empty.getByRole('link', { name: /Take a quiz/ })).toHaveAttribute('href', '#/quizzes');
        await expect(page.getByTestId('leaderboard-my-rank')).toHaveText('Not ranked yet');
        await expect(page.getByTestId('leaderboard-board')).toHaveCount(0);
    });
});

test.describe('leaderboard privacy', () => {
    // One shared account: the phone project would flip the same switch at the same time.
    desktopOnly();
    test.use({ storageState: STATE.friend });

    test('the real API answers the documented shape and the Settings switch hides the student', async ({ page }) => {
        await page.goto('/#/');
        const data = await api(page, 'GET', 'leaderboard/?scope=overall&period=all');
        for (const key of ['scope', 'period', 'course', 'entries', 'me', 'participants', 'courses', 'rules']) {
            expect(data, `payload has ${key}`).toHaveProperty(key);
        }
        expect([data.scope, data.period, data.course]).toEqual(['overall', 'all', null]);
        expect(data.me.is_me).toBe(true);
        for (const e of data.entries) expect(Object.keys(e)).not.toContain('user_id');
        const bad = await page.context().request.get('/api/leaderboard/?period=year');
        expect(bad.status()).toBe(400);

        try {
            await page.goto('/#/settings');
            const toggle = page.getByRole('switch', { name: 'Show me on leaderboards' });
            await expect(toggle).toHaveAttribute('aria-checked', 'true');
            await toggle.click();
            await expect(toggle).toHaveAttribute('aria-checked', 'false');
            await expect(page.getByText('You are hidden from leaderboards.')).toBeVisible();
            expect((await api(page, 'GET', 'leaderboard/')).me.hidden).toBe(true);

            await page.goto('/#/leaderboard');
            await expect(page.getByTestId('leaderboard-hidden-note')).toBeVisible();
            await expect(page.getByTestId('leaderboard-hidden-note').getByRole('link', { name: 'Settings' }))
                .toHaveAttribute('href', '#/settings');
        } finally {
            await api(page, 'PATCH', 'auth/profile/', { show_on_leaderboards: true });
        }
        expect((await api(page, 'GET', 'leaderboard/')).me.hidden).toBe(false);
    });
});
