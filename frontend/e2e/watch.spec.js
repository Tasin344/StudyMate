// 13. Watch plan (docs/superpowers/specs/2026-11-20-watch-plan-design.md): a few videos for
// what costs the student marks, the minute that explains each concept, a check after.
//   * the real backend on the showcase course (e2e_showcase): the course page's "Watch plan"
//     button, building the plan (no YouTube key on the e2e server: every item carries a
//     "Search on YouTube" link), and the check opening its quiz (not submitted: that
//     account's mastery is asserted by contribution.spec.js);
//   * the cards with a page.route fixture: reasons, "Find the part about X" -> "Watch 2:14-6:40"
//     and a link that starts there, "Another video", a checked item's score and mastery
//     before -> now, "Browse all topics" sorted by match / views / date; axe; 390 px.
import AxeBuilder from '@axe-core/playwright';
import { STATE, expect, showcaseCourse, test } from './fixtures.js';

const PNG = Buffer.from(
    'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==', 'base64',
);
const COURSE = '4f0c2d1e-9a8b-4c7d-8e6f-5a4b3c2d1e0f';
const TITLE = "Videos for what's costing you marks";

const video = (id, title, extra = {}) => ({
    id, title, channel: 'Crypto Classroom', duration_seconds: 540, views: 1000, published_at: '2024-01-01T00:00:00Z',
    thumbnail: `https://i.ytimg.com/vi/${id}/mqdefault.jpg`, url: `https://www.youtube.com/watch?v=${id}`,
    match: 81, why: ['nonce', 'miner'], quote: 'Miners search for a nonce so that the block hash is below the target.',
    from: { document: 'Blockchain slides', page: '7' }, ...extra,
});
const POW = video('aaaaaaaaaaa', 'Proof of Work, explained');
const POW_2 = video('bbbbbbbbbbb', 'Proof of Work in 6 minutes');
const item = (id, topic, extra = {}) => ({
    id, concept: id, topic, position: id, reason: { kind: 'start' }, video: null, alternatives: 0,
    search_url: `https://www.youtube.com/results?search_query=${encodeURIComponent(topic)}`, watch_url: '',
    moment: null, status: 'todo', check: null, check_quiz: null, mastery_before: 0.3, mastery_now: 0.3, ...extra,
});
const PLAN = {
    course: { id: COURSE, code: 'CSE 483', title: 'Blockchain' },
    plan: {
        id: 1, course: COURSE, language: 'auto', updated_at: '2026-11-20T12:00:00Z',
        progress: { done: 1, total: 3, minutes: 18 },
        items: [
            item(11, 'Proof of work', { reason: { kind: 'missed', missed: 3, marks: 8 }, video: POW, alternatives: 1, watch_url: POW.url, mastery_before: 0.35, mastery_now: 0.35 }),
            item(12, 'Hash functions', { reason: { kind: 'exam', marks: 6.5 } }),
            item(13, 'Digital signatures', {
                reason: { kind: 'weak', mastery: 0.3 }, video: video('ccccccccccc', 'Digital signatures'), watch_url: 'https://www.youtube.com/watch?v=ccccccccccc',
                status: 'checked', check: { correct: 2, total: 3, percentage: 66.7 }, mastery_before: 0.3, mastery_now: 0.62,
            }),
        ],
    },
    topics: [
        { id: 11, name: 'Proof of work', in_plan: true, mastery: 0.35 },
        { id: 17, name: 'Merkle trees', in_plan: false, mastery: null },
    ],
};
const MERKLE = {
    query: 'Merkle trees Blockchain', topic: 'Merkle trees', language: 'en', source: 'youtube',
    search_url: 'https://www.youtube.com/results?search_query=Merkle+trees',
    videos: [
        video('ddddddddddd', 'Merkle trees - best match', { views: 500, published_at: '2023-05-01T00:00:00Z' }),
        video('eeeeeeeeeee', 'Merkle trees - most viewed', { views: 900000, published_at: '2021-01-01T00:00:00Z', match: 60 }),
        video('fffffffffff', 'Merkle trees - newest', { views: 20, published_at: '2026-10-01T00:00:00Z', match: 55 }),
    ],
};

async function fakePlan(page) {
    await page.route('https://i.ytimg.com/**', route => route.fulfill({ status: 200, contentType: 'image/png', body: PNG }));
    await page.route(url => url.pathname === '/api/learner/watch-plan/', route => route.fulfill({ json: PLAN }));
    await page.route(url => url.pathname === '/api/learner/watch-plan/items/11/moment/', route => route.fulfill({
        json: { item: { ...PLAN.plan.items[0], moment: { found: true, start: 134, end: 400, quote: 'so what is proof of work? miners search for a nonce' }, watch_url: `${POW.url}&t=134s` } },
    }));
    await page.route(url => url.pathname === '/api/learner/watch-plan/items/11/swap/', route => route.fulfill({
        json: { item: { ...PLAN.plan.items[0], video: POW_2, watch_url: POW_2.url } },
    }));
    await page.route(url => url.pathname === '/api/learner/videos/', route => route.fulfill({ json: MERKLE }));
}

test.describe('watch plan with the real backend', () => {
    test.use({ storageState: STATE.showcase });
    test.skip(({ isMobile }) => isMobile, 'the journey runs on desktop; the cards are checked at 390 px below');

    test('the course page opens it; building gives items with a reason; the check opens its quiz', async ({ page }) => {
        await page.goto('/#/');
        const { course } = await showcaseCourse(page);
        await page.goto(`/#/courses/${course.id}`);
        await page.getByTestId('course-watch').click();
        await expect(page).toHaveURL(new RegExp(`#/watch/${course.id}$`));
        await expect(page.getByRole('heading', { level: 1, name: TITLE })).toBeVisible();

        // "Build my watch plan" the first time, "Refresh plan" after that.
        await page.getByTestId('watch-build').click();
        const items = page.getByTestId('watch-item');
        await expect(items.first()).toBeVisible({ timeout: 30_000 });
        const count = await items.count();
        expect(count).toBeGreaterThan(0);
        expect(count).toBeLessThanOrEqual(4);
        await expect(page.getByTestId('watch-progress')).toContainText(`of ${count} done`);
        await expect(items.first().getByTestId('watch-reason')).toHaveText(/Missed \d+ questions?|marks in past papers|Mastery \d+%|Start here/);
        // No YouTube key on the e2e server: a Search on YouTube link, never an error.
        await expect(items.first().getByTestId('video-search-link')).toBeVisible();
        await expect(page.getByTestId('watch-topic').first()).toBeVisible();

        await items.first().getByTestId('watch-check').click();
        await expect(page.getByRole('heading', { name: /Repair:/ })).toBeVisible({ timeout: 30_000 });
        await page.getByRole('button', { name: 'Back to the watch plan' }).first().click();
        await expect(page.getByRole('heading', { level: 1, name: TITLE })).toBeVisible();
        await expect(items.first().getByText('Watched', { exact: true }).first()).toBeAttached();
    });
});

test.describe('watch plan cards', () => {
    test.use({ storageState: STATE.student });

    test('reasons, the minute that explains it, another video, a checked item and sorted topics', async ({ page }, testInfo) => {
        await fakePlan(page);
        await page.goto(`/#/watch/${COURSE}`);
        await expect(page.getByRole('heading', { level: 1, name: TITLE })).toBeVisible();
        const items = page.getByTestId('watch-item');
        await expect(items).toHaveCount(3);
        await expect(page.getByTestId('watch-progress')).toHaveText('1 of 3 done · about 18 min of video');

        const pow = items.nth(0);
        await expect(pow.getByTestId('watch-reason')).toHaveText('Missed 3 questions · ≈8 marks in past papers');
        await expect(items.nth(1).getByTestId('watch-reason')).toHaveText('≈6.5 marks in past papers');
        await expect(items.nth(1).getByTestId('video-search-link')).toBeVisible();
        await expect(items.nth(2).getByTestId('watch-reason')).toHaveText('Mastery 30%');

        // The minute that explains it, and Watch starts there.
        await pow.getByRole('button', { name: 'Find the part about Proof of work' }).click();
        await expect(pow.getByTestId('watch-moment')).toContainText('Watch 2:14–6:40');
        await expect(pow.getByTestId('watch-moment')).toContainText('so what is proof of work?');
        const play = pow.getByTestId('watch-play');
        await expect(play).toHaveText('Watch from 2:14');
        await expect(play).toHaveAttribute('href', 'https://www.youtube.com/watch?v=aaaaaaaaaaa&t=134s');
        await expect(play).toHaveAttribute('target', '_blank');

        // A checked item: the score and mastery before -> now.
        await expect(items.nth(2).getByTestId('watch-check-result')).toHaveText(/2\/3 correct\s*Mastery 30% → 62%/);
        await expect(items.nth(2).getByTestId('watch-check')).toHaveText('Check again');

        // Browse all topics: one search when a topic is opened, sorted on the page.
        const merkle = page.getByTestId('watch-topic').filter({ hasText: 'Merkle trees' });
        await merkle.getByRole('button', { name: /Merkle trees/ }).click();
        const titles = merkle.getByTestId('video-card').locator('p.font-semibold');
        await expect(titles).toHaveText(['Merkle trees - best match', 'Merkle trees - most viewed', 'Merkle trees - newest']);
        await merkle.getByRole('button', { name: 'Most viewed', exact: true }).click();
        await expect(titles.first()).toHaveText('Merkle trees - most viewed');
        await expect(merkle.getByRole('button', { name: 'Most viewed', exact: true })).toHaveAttribute('aria-pressed', 'true');
        await merkle.getByRole('button', { name: 'Newest', exact: true }).click();
        await expect(titles.first()).toHaveText('Merkle trees - newest');

        const results = await new AxeBuilder({ page }).include('main').analyze();
        const serious = results.violations.filter(v => ['serious', 'critical'].includes(v.impact));
        expect(serious.map(v => `${v.id}: ${v.nodes.map(n => n.target).join(', ')}`)).toEqual([]);
        if (testInfo.project.name === 'mobile') {
            const overflow = await page.evaluate(() => document.scrollingElement.scrollWidth - window.innerWidth);
            expect(overflow).toBeLessThanOrEqual(1);
        }

        // Another video: the next alternative replaces the card.
        await pow.getByTestId('watch-swap').click();
        await expect(pow.getByText('Proof of Work in 6 minutes')).toBeVisible();
    });
});
