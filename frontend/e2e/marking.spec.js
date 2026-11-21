// Answer marking (apps/learner/marking.py): a past-paper question from the
// forecast, an answer, and the mark out of the question's marks with the
// scheme point by point. The e2e server runs the local provider: marking is
// the offline marker, and photo reading is mocked (it needs the online model).
import AxeBuilder from '@axe-core/playwright';
import { STATE, api, expect, listOf, test } from './fixtures.js';

const WCAG = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa'];
const ANSWER = 'Photolysis is the splitting of water using light energy. It releases oxygen, hydrogen ions and electrons. '
    + 'The electrons replace the electrons that photosystem II lost.';

async function showcase(page) {
    const course = listOf(await api(page, 'GET', 'courses/?page_size=100')).find(c => c.code === 'BIO 101');
    if (!course) throw new Error('Showcase course BIO 101 is missing: run `manage.py seed_e2e`.');
    return course;
}

/** Submit and return the saved answer (the desktop and phone runs share the account: track our own). */
async function submit(page) {
    const saved = page.waitForResponse(r => r.url().endsWith('/api/learner/answers/') && r.request().method() === 'POST',
        { timeout: 75_000 });  // the first search after a server start loads the index (~45 s)
    await page.getByTestId('marking-submit').click();
    const response = await saved;
    expect(response.status()).toBe(201);
    return response.json();
}

async function forget(page, ids) {
    for (const id of ids) await api(page, 'DELETE', `learner/answers/${id}/`).catch(() => {});
}

async function typeAnswer(page, text) {
    const box = page.getByRole('textbox', { name: 'Your answer' });
    await box.fill(text);
}

test.describe('answer marking', () => {
    test.use({ storageState: STATE.showcaseQuiz });

    test('a forecast question opens marking; a typed answer is marked out of its marks, point by point', async ({ page }) => {
        test.setTimeout(150_000);
        await page.goto('/#/');
        const course = await showcase(page);
        const mine = [];
        try {
            // From the forecast: the past questions behind the top concept link here.
            await page.goto(`/#/forecast/${course.id}`);
            const first = page.getByTestId('forecast-concept').first();
            await first.getByRole('button', { name: /Show .*past question/ }).click();
            const answerIt = first.getByRole('link', { name: 'Answer it and get marked' }).first();
            await expect(answerIt).toHaveAttribute('href', new RegExp(`#/mark/${course.id}\\?q=\\d+$`));
            await answerIt.click();
            await expect(page.getByRole('heading', { level: 1, name: 'Mark my answer' })).toBeVisible();
            const picked = page.getByRole('radiogroup', { name: 'Past papers' }).getByRole('radio', { checked: true });
            await expect(picked).toHaveCount(1);
            const marks = Number((await page.getByTestId('marking-submit').innerText()).match(/out of (\d+(?:\.\d+)?)/)[1]);
            expect(marks).toBeGreaterThan(0);

            // Offline, photos cannot be read: the page says so and the answer is typed.
            await page.getByRole('tab', { name: /Photo of my answer/ }).click();
            await expect(page.getByText(/Reading photos needs the online AI model/)).toBeVisible();
            await page.getByRole('tab', { name: /Type it/ }).click();
            await expect(page.getByTestId('marking-submit')).toBeDisabled();
            await typeAnswer(page, ANSWER);
            mine.push((await submit(page)).id);

            const result = page.getByTestId('marking-result');
            await expect(result).toBeVisible();
            await expect(result.getByRole('heading', { level: 2, name: new RegExp(`out of ${marks}`) })).toBeVisible();
            const points = result.locator('ol > li');
            expect(await points.count()).toBeGreaterThanOrEqual(2);
            // The points add up to the question's marks (shown "awarded/marks" on each).
            const shares = await points.evaluateAll(items => items.map(li => li.querySelector('span.tabular-nums').textContent));
            const total = shares.reduce((sum, s) => sum + Number(s.split('/')[1]), 0);
            expect(total).toBe(marks);
            await expect(result.getByRole('button', { name: 'Try this question again' })).toBeVisible();

            const scan = await new AxeBuilder({ page }).include('main').withTags(WCAG).analyze();
            expect(scan.violations.filter(v => ['serious', 'critical'].includes(v.impact)).map(v => v.id)).toEqual([]);

            // The history keeps it; it opens again after a reload.
            await page.reload();
            const history = page.getByRole('complementary').filter({ hasText: 'Marked answers' });
            await history.locator(`button[data-answer="${mine[0]}"]`).click();
            await expect(page.getByTestId('marking-result')).toBeVisible();
            await expect(page.getByTestId('marking-result').getByText(ANSWER, { exact: false })).toBeAttached();
        } finally {
            await forget(page, mine);
        }
    });

    test('an own question; a photographed answer is read, checked by the student, then marked', async ({ page }) => {
        test.setTimeout(150_000);
        await page.goto('/#/');
        const course = await showcase(page);
        const mine = [];
        // The e2e server has no online model: say photos can be read, and read them.
        await page.route('**/api/learner/answers/questions/**', async route => {
            const response = await route.fetch();
            const body = await response.json();
            await route.fulfill({ response, json: { ...body, photos: { available: true, max: 4, max_mb: 8 } } });
        });
        let uploaded = 0;
        await page.route('**/api/learner/answers/read/', async route => {
            uploaded = (route.request().postDataBuffer() || Buffer.alloc(0)).length;
            await route.fulfill({ json: { text: 'Photolysis is the spliting of water using light energy.\nIt releases oxygen.' } });
        });
        try {
            await page.goto(`/#/mark/${course.id}`);
            await page.getByRole('tab', { name: /My own question/ }).click();
            await page.getByLabel('Your question').fill('Explain photolysis of water.');
            await page.getByLabel('Marks').fill('6');
            await expect(page.getByTestId('marking-submit')).toHaveText(/Mark it out of 6/);

            await page.getByRole('tab', { name: /Photo of my answer/ }).click();
            const jpeg = Buffer.concat([Buffer.from([0xff, 0xd8, 0xff, 0xe0]), Buffer.alloc(200)]);
            await page.locator('#mk-photos').setInputFiles([{ name: 'page1.jpg', mimeType: 'image/jpeg', buffer: jpeg }]);
            await expect(page.getByRole('img', { name: 'Page 1' })).toBeVisible();
            await page.getByTestId('marking-read').click();
            await expect(page.getByRole('status').filter({ hasText: 'Check what was read' })).toBeVisible();
            expect(uploaded).toBeGreaterThan(200);
            const box = page.getByRole('textbox', { name: 'Your answer' });
            await expect(box).toHaveValue(/spliting of water/);
            await box.fill((await box.inputValue()).replace('spliting', 'splitting'));   // the student fixes a misread word
            const saved = await submit(page);
            mine.push(saved.id);
            expect(saved.source).toBe('photo');
            expect(saved.answer).toContain('splitting of water');
            const result = page.getByTestId('marking-result');
            await expect(result.getByRole('heading', { level: 2, name: /out of 6/ })).toBeVisible();
            await expect(result.getByText('Your question')).toBeVisible();
        } finally {
            await forget(page, mine);
        }
    });
});
