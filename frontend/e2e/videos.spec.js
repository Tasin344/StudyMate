// 12. YouTube video suggestions (docs/superpowers/specs/2026-11-19-youtube-suggestions-design.md).
// The e2e server has no YouTube key (as in CI), so the real backend answers with the
// "Search on YouTube" fallback; the ranked cards are checked with a page.route fixture
// for GET /api/learner/videos/ (and the transcript import) - never the network.
//   * the tutor: "youtube videos on photosynthesis" gets a reply with the search-link
//     card (live and after a reload, from the stored message);
//   * "Videos on this" under a tutor answer: cards with thumbnail, channel, length,
//     why it matches, Watch (new tab) and Add to course (progress + result); axe;
//   * a weak concept's "Watch a video" on the knowledge map (desktop + 390 px).
import AxeBuilder from '@axe-core/playwright';
import { STATE, api, expect, listOf, seededCourse, test, unique } from './fixtures.js';

const PNG = Buffer.from(
    'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==', 'base64',
);

const fixture = (topic = 'Calvin cycle') => ({
    query: `${topic} biology`,
    topic,
    language: 'en',
    source: 'youtube',
    search_url: `https://www.youtube.com/results?search_query=${encodeURIComponent(`${topic} biology`)}`,
    videos: [
        {
            id: 'aaaaaaaaaaa', title: 'The Calvin cycle, step by step', channel: 'Amoeba Sisters',
            duration_seconds: 512, views: 1250000, thumbnail: 'https://i.ytimg.com/vi/aaaaaaaaaaa/mqdefault.jpg',
            url: 'https://www.youtube.com/watch?v=aaaaaaaaaaa', match: 88, why: ['stroma', 'carbon', 'glucose'],
            quote: 'The Calvin cycle takes place in the stroma and fixes carbon dioxide into glucose.',
            from: { document: 'Photosynthesis notes', page: '1' },
        },
        {
            id: 'bbbbbbbbbbb', title: 'ক্যালভিন চক্র - বাংলা ক্লাস', channel: 'Bangla Biology',
            duration_seconds: 3723, views: 900, thumbnail: 'https://i.ytimg.com/vi/bbbbbbbbbbb/mqdefault.jpg',
            url: 'https://www.youtube.com/watch?v=bbbbbbbbbbb', match: 40, why: [], from: null,
        },
    ],
});

/** Thumbnails are served locally (the CSP must allow i.ytimg.com images; no network in tests). */
async function stubThumbnails(page) {
    await page.route('https://i.ytimg.com/**', route => route.fulfill({ status: 200, contentType: 'image/png', body: PNG }));
}

async function openChat(page, testInfo, courseId) {
    const chat = await api(page, 'POST', 'chats/', { course: courseId, title: unique('Videos chat', testInfo) });
    await page.goto('/#/chat');
    await expect(page.getByRole('heading', { level: 1, name: 'Ask anything' })).toBeVisible();
    // The newest chat is opened on wide screens; pick ours explicitly.
    await page.getByRole('button', { name: chat.title }).first().click();
    const conversation = page.getByRole('region', { name: 'Conversation' });
    // Parallel tests create chats with the same prefix: reopen THIS one by its unique title.
    conversation.chatTitle = chat.title;
    return conversation;
}

async function ask(conversation, question) {
    await conversation.getByLabel('Your question').fill(question);
    await conversation.getByRole('button', { name: 'Send question' }).click();
}

test.describe('tutor video suggestions', () => {
    test.use({ storageState: STATE.student });
    test.skip(({ isMobile }) => isMobile, 'the chat journeys run on desktop; the map test covers 390 px');

    test('asking for videos gets a reply with a Search on YouTube card, also after a reload', async ({ page }, testInfo) => {
        await page.goto('/#/');
        const { course } = await seededCourse(page);
        const conversation = await openChat(page, testInfo, course.id);
        await ask(conversation, 'suggest youtube videos on photosynthesis');

        await expect(conversation.getByText('here is a YouTube search for “photosynthesis”')).toBeVisible({ timeout: 30_000 });
        const card = conversation.getByTestId('video-search-link');
        await expect(card).toBeVisible();
        const link = card.getByRole('link', { name: 'Search on YouTube' });
        await expect(link).toHaveAttribute('href', /^https:\/\/www\.youtube\.com\/results\?search_query=photosynthesis/);
        await expect(link).toHaveAttribute('target', '_blank');
        await expect(link).toHaveAttribute('rel', /noopener/);
        // No model was asked: no citations, no "Videos on this" under the video reply itself.
        await expect(conversation.getByTestId('videos-on-this')).toHaveCount(0);

        const title = conversation.chatTitle;
        await page.reload();
        await page.getByRole('button', { name: title }).first().click();
        await expect(page.getByRole('region', { name: 'Conversation' }).getByTestId('video-search-link')).toBeVisible();
    });

    test('"Videos on this" under an answer shows ranked cards; Watch opens YouTube, Add to course imports the transcript', async ({ page }, testInfo) => {
        await stubThumbnails(page);
        let asked = null;
        await page.route('**/api/learner/videos/**', async (route) => {
            asked = new URL(route.request().url());
            await route.fulfill({ json: fixture() });
        });
        let imported = null;
        await page.route('**/api/documents/youtube/', async (route) => {
            imported = route.request().postDataJSON();
            await new Promise(r => setTimeout(r, 300)); // the progress state is visible meanwhile
            await route.fulfill({ status: 201, json: { id: '00000000-0000-0000-0000-000000000001', title: imported.title, status: 'pending' } });
        });

        await page.goto('/#/');
        const { course } = await seededCourse(page);
        const conversation = await openChat(page, testInfo, course.id);
        await ask(conversation, 'What happens in the Calvin cycle?');
        await expect(conversation.locator('a[href^="#/read/"]').first()).toBeVisible({ timeout: 30_000 });

        const toggle = conversation.getByTestId('videos-on-this');
        await expect(toggle).toHaveText(/Videos on this/);
        await toggle.click();
        await expect(toggle).toHaveAttribute('aria-expanded', 'true');
        const cards = conversation.getByTestId('video-card');
        await expect(cards).toHaveCount(2);
        expect(asked.searchParams.get('course')).toBe(String(course.id));
        expect(asked.searchParams.get('q')).toBe('What happens in the Calvin cycle?');

        const first = cards.first();
        await expect(first.getByText('The Calvin cycle, step by step')).toBeVisible();
        await expect(first.getByText(/Amoeba Sisters · 1\.3M views/)).toBeVisible();
        await expect(first.getByText('8:32')).toBeVisible();
        await expect(first.getByText('Matches your notes')).toBeVisible();
        await expect(first.getByRole('listitem').filter({ hasText: 'stroma' })).toBeVisible();
        // The student's own sentence about the topic, quoted.
        await expect(first.getByTestId('video-quote')).toContainText('The Calvin cycle takes place in the stroma');
        await expect(first.getByText('from Photosynthesis notes, p. 1')).toBeVisible();
        const thumb = first.getByRole('img', { name: 'Thumbnail of “The Calvin cycle, step by step”' });
        await expect(thumb).toHaveAttribute('loading', 'lazy');
        await expect(cards.nth(1).getByText('1:02:03')).toBeVisible();

        const watch = first.getByRole('link', { name: /Watch “The Calvin cycle, step by step” on YouTube/ });
        await expect(watch).toHaveAttribute('href', 'https://www.youtube.com/watch?v=aaaaaaaaaaa');
        await expect(watch).toHaveAttribute('target', '_blank');
        await expect(watch).toHaveAttribute('rel', /noopener/);

        await first.getByRole('button', { name: /Add to course: the transcript of “The Calvin cycle, step by step”/ }).click();
        await expect(first.getByRole('button', { name: /Add to course: the transcript/ })).toContainText('Adding');
        await expect(first.getByTestId('video-added')).toContainText('Added to your course');
        expect(imported).toEqual({ course: String(course.id), url: 'https://www.youtube.com/watch?v=aaaaaaaaaaa', title: 'The Calvin cycle, step by step' });

        const results = await new AxeBuilder({ page }).include('[aria-label="Conversation"]').analyze();
        const serious = results.violations.filter(v => ['serious', 'critical'].includes(v.impact));
        expect(serious.map(v => `${v.id}: ${v.nodes.map(n => n.target.join(' ')).join(', ')}`)).toEqual([]);
    });

    test('a failed import says so in plain words', async ({ page }, testInfo) => {
        await stubThumbnails(page);
        await page.route('**/api/learner/videos/**', route => route.fulfill({ json: fixture() }));
        await page.route('**/api/documents/youtube/', route => route.fulfill({
            status: 400, json: { error: { code: 'youtube_unreachable', message: "YouTube couldn't be reached just now. Please try again in a moment." } },
        }));
        await page.goto('/#/');
        const { course } = await seededCourse(page);
        const conversation = await openChat(page, testInfo, course.id);
        await ask(conversation, 'What happens in the Calvin cycle?');
        await expect(conversation.locator('a[href^="#/read/"]').first()).toBeVisible({ timeout: 30_000 });
        await conversation.getByTestId('videos-on-this').click();
        await conversation.getByTestId('video-card').first().getByRole('button', { name: /Add to course: the transcript/ }).click();
        // Out of reach is not "no captions": the student is told to try again, and can.
        await expect(conversation.getByRole('alert')).toContainText("Couldn't reach YouTube just now - try again in a moment.");
        await expect(conversation.getByTestId('video-card').first().getByRole('button', { name: /Add to course: the transcript/ })).toBeEnabled();
    });
});

test.describe('weak concept: Watch a video', () => {
    test.use({ storageState: STATE.showcase });

    async function openConcept(page) {
        await page.goto('/#/');
        const course = listOf(await api(page, 'GET', 'courses/?page_size=100')).find(c => c.code === 'BIO 101');
        if (!course) throw new Error('Showcase course BIO 101 is missing: run `manage.py seed_e2e`.');
        const map = await api(page, 'GET', `learner/map/?course=${course.id}`);
        const concept = map.nodes.find(n => n.name === 'Light-dependent reactions') || map.nodes[0];
        await page.goto(`/#/knowledge-map?course=${course.id}&concept=${concept.id}`);
        await page.reload();
        await expect(page.locator('#concept-panel-h')).toBeVisible();
        return { course, concept };
    }

    test('the concept panel offers videos (the real API without a key: a Search on YouTube link)', async ({ page }) => {
        const { concept } = await openConcept(page);
        const button = page.getByTestId('watch-a-video');
        await expect(button).toHaveText(/Watch a video/);
        await button.click();
        const card = page.getByTestId('video-search-link');
        await expect(card).toBeVisible({ timeout: 30_000 });
        await expect(card.getByRole('link', { name: 'Search on YouTube' }))
            .toHaveAttribute('href', new RegExp(`search_query=${encodeURIComponent(concept.name.split(' ')[0])}`));
        const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
        expect(overflow).toBeLessThanOrEqual(0);
    });

    test('with suggestions the concept panel shows the cards', async ({ page }) => {
        await stubThumbnails(page);
        let asked = null;
        await page.route('**/api/learner/videos/**', async (route) => {
            asked = new URL(route.request().url());
            await route.fulfill({ json: fixture('Light-dependent reactions') });
        });
        const { concept } = await openConcept(page);
        await page.getByTestId('watch-a-video').click();
        await expect(page.getByTestId('video-card')).toHaveCount(2);
        expect(asked.searchParams.get('concept')).toBe(String(concept.id));
        const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
        expect(overflow).toBeLessThanOrEqual(0);
        const results = await new AxeBuilder({ page }).include('[data-testid="video-cards"]').analyze();
        const serious = results.violations.filter(v => ['serious', 'critical'].includes(v.impact));
        expect(serious.map(v => `${v.id}: ${v.nodes.map(n => n.target.join(' ')).join(', ')}`)).toEqual([]);
    });
});
