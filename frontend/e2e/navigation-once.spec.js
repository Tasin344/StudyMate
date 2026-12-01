// One navigation, one page: moving between pages loads the destination's data once and runs its
// one-time actions once. Found while capturing the user manual: App and the Shell each kept their own
// copy of the address, updated by separate hashchange listeners and rendered separately, so every page
// mounted, was thrown away by the Shell's container key and mounted again - every list fetched twice,
// and the repair page (which creates its quiz when it opens) made two identical quizzes.
import { STATE, api, expect, listOf, showcaseCourse, test } from './fixtures.js';

/** Count the requests matching ``match`` that the page sends while ``action`` runs and the page settles. */
async function countRequests(page, match, action) {
    const seen = [];
    const listener = req => { if (match(req)) seen.push(`${req.method()} ${req.url()}`); };
    page.on('request', listener);
    await action();
    await page.waitForLoadState('networkidle');
    await page.waitForTimeout(800);
    page.off('request', listener);
    return seen;
}

test.describe('navigation loads a page once', () => {
    test.use({ storageState: STATE.student });

    test('opening Planner and Quizzes from the dashboard fetches each list once', async ({ page }) => {
        await page.goto('/#/');
        await expect(page.getByRole('heading', { level: 1 })).toBeVisible();
        await page.waitForLoadState('networkidle');

        const planner = await countRequests(page, req => /\/api\/(deadlines|assignments|notes|tasks)\/\?/.test(req.url()),
            () => page.evaluate(() => { window.location.hash = '#/planner'; }));
        await expect(page.getByRole('heading', { level: 1, name: 'Your plan' })).toBeVisible();
        const perList = {};
        planner.forEach(r => { const key = r.match(/\/api\/(\w+)\//)[1]; perList[key] = (perList[key] || 0) + 1; });
        expect(perList).toEqual({ deadlines: 1, assignments: 1, notes: 1, tasks: 1 });

        const quizzes = await countRequests(page, req => req.url().includes('/api/quizzes/?page_size=100'),
            () => page.evaluate(() => { window.location.hash = '#/quizzes'; }));
        await expect(page.getByRole('heading', { level: 1, name: 'Test yourself' })).toBeVisible();
        expect(quizzes).toHaveLength(1);
    });
});

test.describe('one-time actions run once', () => {
    test.use({ storageState: async ({ isMobile: phone }, use) => use(phone ? STATE.showcaseQuizMobile : STATE.showcaseQuiz) });

    test('opening a 5-minute repair creates one repair quiz', async ({ page }) => {
        await page.goto('/#/');
        await expect(page.getByRole('heading', { level: 1 })).toBeVisible();
        const { course } = await showcaseCourse(page);
        const map = await api(page, 'GET', `learner/map/?course=${course.id}`);
        const concept = (map.concepts || map.nodes).find(c => c.name === 'Light-dependent reactions');
        const repairs = async () => listOf(await api(page, 'GET', `quizzes/?course=${course.id}&page_size=100`))
            .filter(q => q.title.endsWith('Repair: Light-dependent reactions')).length;
        const before = await repairs();

        const posts = await countRequests(page, req => req.method() === 'POST' && req.url().includes('/api/learner/repair/'),
            () => page.evaluate(id => { window.location.hash = `#/repair/${id}`; }, concept.id));
        await expect(page.getByRole('heading', { level: 1, name: 'Repair: Light-dependent reactions' })).toBeVisible();
        expect(posts).toHaveLength(1);
        expect(await repairs()).toBe(before + 1);
    });
});
