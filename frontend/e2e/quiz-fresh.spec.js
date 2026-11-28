// Fresh quizzes: the course's quiz bar makes a quiz of the chosen size, and one tap on
// "New questions" on the result screen makes another one with no repeated question.
import { STATE, api, createCourse, expect, test } from './fixtures.js';

test.use({ storageState: STATE.student });

const FACTS = [
    'The cell membrane is a phospholipid bilayer that controls what enters and leaves the cell.',
    'Osmosis is the diffusion of water across a partially permeable membrane.',
    'Active transport uses energy from ATP to move substances against a concentration gradient.',
    'The nucleus stores the genetic material of the cell as chromosomes made of DNA.',
    'Ribosomes translate messenger RNA into chains of amino acids.',
    'The Golgi apparatus modifies, sorts and packages proteins into vesicles.',
    'Lysosomes contain digestive enzymes that break down worn-out organelles.',
    'Mitochondria release energy from glucose by aerobic respiration and make ATP.',
    'Chloroplasts absorb light energy with chlorophyll and make glucose by photosynthesis.',
    'Stomata on the underside of leaves let carbon dioxide in and water vapour out.',
    'Glycolysis splits glucose into two molecules of pyruvate in the cytoplasm.',
    'Enzymes are biological catalysts that speed up reactions without being used up.',
    'High temperatures denature an enzyme by changing the shape of its active site.',
    'Mitosis produces two genetically identical daughter cells for growth and repair.',
    'Meiosis produces four genetically different gametes with half the number of chromosomes.',
    'Bacteria often carry small rings of DNA called plasmids.',
    'Fungal cell walls are made of chitin.',
    'Viruses are not cells and can only reproduce inside a host cell.',
];

async function upload(page, courseId) {
    const ctx = page.context();
    if (!(await ctx.cookies()).some(c => c.name === 'csrftoken')) await ctx.request.get('/');
    const token = (await ctx.cookies()).find(c => c.name === 'csrftoken').value;
    const res = await ctx.request.post('/api/documents/upload/', {
        multipart: {
            course: String(courseId), title: 'Cell notes',
            file: { name: 'cells.txt', mimeType: 'text/plain', buffer: Buffer.from(FACTS.join('\n\n')) },
        },
        headers: { 'X-CSRFToken': token, Accept: 'application/json' },
    });
    expect(res.ok()).toBeTruthy();
    const doc = await res.json();
    await expect.poll(async () => (await api(page, 'GET', `documents/${doc.id}/`)).status, { timeout: 30_000 }).toBe('ready');
}

const isQuizPost = r => r.url().includes('/api/generate/quiz/') && r.request().method() === 'POST';

test('a fresh quiz of the chosen size, then new questions with one tap', async ({ page }, testInfo) => {
    await page.goto('/');
    const course = await createCourse(page, testInfo, 'Fresh quiz');
    try {
        await upload(page, course.id);
        await page.goto(`/#/courses/${course.id}`);
        await page.reload();
        await page.getByRole('tab', { name: /Quizzes/ }).click();

        const bar = page.getByTestId('fresh-quiz');
        await expect(bar).toBeVisible();
        await bar.getByTestId('quiz-count-10').click();
        await expect(bar.getByTestId('quiz-count-10')).toHaveAttribute('aria-pressed', 'true');
        await expect(page.getByTestId('course-quiz')).toContainText('10 new questions from your material');

        const firstPost = page.waitForResponse(isQuizPost);
        await bar.getByTestId('fresh-quiz-generate').click();
        const first = await (await firstPost).json();
        expect(first.generation_settings.count).toBe(10);
        expect(first.questions.length).toBeGreaterThan(0);
        await expect(page.getByRole('button', { name: /Submit answers/ })).toBeVisible();

        await page.locator('label:has(input[type=radio])').first().click();
        await page.getByRole('button', { name: /Submit answers/ }).click();
        await page.getByRole('alertdialog').getByRole('button', { name: /Submit anyway/ }).click();
        const again = page.getByTestId('new-questions');
        await expect(again).toBeVisible();
        await expect(page.getByText('never repeats a question you')).toBeVisible();

        const secondPost = page.waitForResponse(isQuizPost);
        await again.click();
        const answer = await secondPost;
        expect(answer.status()).toBe(201);
        const second = await answer.json();
        expect(second.id).not.toBe(first.id);
        expect(second.generation_settings.count).toBe(10);
        await expect(page.getByRole('button', { name: /Submit answers/ })).toBeVisible();

        const asked = new Set(first.questions.map(q => q.text));
        for (const q of second.questions) expect(asked.has(q.text), q.text).toBe(false);

        const wide = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
        expect(wide).toBeLessThanOrEqual(0);
    } finally {
        await api(page, 'DELETE', `courses/${course.id}/`).catch(() => {});
    }
});
