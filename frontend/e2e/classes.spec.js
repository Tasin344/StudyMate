// Class mode (apps/courses/access.py): one student uploads, shares a code; a
// classmate joins, studies the material with their own private progress, and
// cannot change it; the owner sees who joined; leaving or stopping ends access.
import AxeBuilder from '@axe-core/playwright';
import { api, expect, generateQuiz, test, unique, uniqueSlug, uploadText } from './fixtures.js';

const NOTES = [
    'The light reactions are the first stage of photosynthesis. They need chlorophyll and light energy to split water and make ATP and NADPH.',
    'The Calvin cycle is the second stage of photosynthesis. It uses ATP and NADPH to fix carbon dioxide into sugar.',
    'Chlorophyll is the green pigment in the chloroplast that absorbs light energy.',
].join('\n\n');

async function signUp(page, testInfo, prefix, fullName) {
    const username = uniqueSlug(prefix, testInfo);
    const password = `Pw-${username}-9x!`;
    await page.goto('/#/login');
    await api(page, 'POST', 'auth/register/', {
        username, email: `${username}@e2e.studymate.test`, full_name: fullName,
        password, password_confirm: password, accept_terms: true,
    });
    await api(page, 'POST', 'auth/login/', { username, password });
    return username;
}

async function openApp(page, hash) {
    await page.goto(`/${hash}`);
    await page.reload(); // signed in through the API: boot the app again
    // A new account sees the email reminder pinned to the bottom (it covers dialog buttons on a phone).
    await page.getByRole('button', { name: 'Dismiss email verification reminder' }).click();
}

async function axe(page, selector) {
    const scan = await new AxeBuilder({ page }).include(selector)
        .withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa']).analyze();
    return scan.violations.filter(v => ['serious', 'critical'].includes(v.impact)).map(v => v.id);
}

test.describe('class mode', () => {
    test('share a course, a classmate joins and studies it, leaves; the owner stops sharing', async ({ browser }, testInfo) => {
        test.setTimeout(150_000);
        const ownerCtx = await browser.newContext({ ...testInfo.project.use });
        const mateCtx = await browser.newContext({ ...testInfo.project.use });
        const owner = await ownerCtx.newPage();
        const mate = await mateCtx.newPage();
        try {
            // -- the owner uploads once and shares --------------------------------------
            await signUp(owner, testInfo, 'cr', 'Tania Owner');
            const code = `CL${Date.now().toString(36).slice(-5).toUpperCase()}${Math.floor(Math.random() * 90 + 10)}`;
            const course = await api(owner, 'POST', 'courses/', { code, title: unique('Biology', testInfo) });
            await uploadText(owner, course.id, 'Photosynthesis notes', NOTES);
            await openApp(owner, `#/courses/${course.id}`);
            await owner.getByTestId('course-more').click();
            await owner.getByTestId('course-class').click();
            const share = owner.getByRole('dialog');
            await expect(share).toContainText('Only you can add or remove material.');
            await share.getByTestId('class-share').click();
            const joinCode = (await share.getByTestId('class-code').innerText()).trim();
            expect(joinCode).toMatch(/^[A-Z2-9]{8}$/);
            await expect(share).toContainText('Nobody has joined yet.');
            expect(await axe(owner, '[role="dialog"]')).toEqual([]);
            await share.getByRole('button', { name: /close/i }).first().click();

            // -- a classmate joins with the code (typed in lower case) ----------------------
            await signUp(mate, testInfo, 'cm', 'Rafi Mate');
            await openApp(mate, '#/courses');
            await mate.getByTestId('join-class').click();
            const join = mate.getByRole('dialog', { name: 'Join a class' });
            await join.getByLabel('Class code').fill(joinCode.toLowerCase());
            expect(await axe(mate, '[role="dialog"]')).toEqual([]);
            await join.getByRole('button', { name: 'Join', exact: true }).click();
            await expect(mate).toHaveURL(new RegExp(`#/courses/${course.id}$`));

            // They read the material, cannot change it, and see whose it is.
            const bar = mate.getByTestId('class-member-bar');
            await expect(bar).toContainText('Shared by Tania Owner. Your progress is private.');
            await expect(mate.getByText('Photosynthesis notes').first()).toBeVisible();
            await expect(mate.getByRole('button', { name: /Remove Photosynthesis notes/ })).toHaveCount(0);
            await expect(mate.getByRole('button', { name: 'Add material' })).toHaveCount(0);
            await expect(mate.getByTestId('course-class')).toHaveCount(0);
            await expect(mate.getByTestId('course-more')).toHaveCount(0);  // no course options for a member
            expect(await axe(mate, '[data-testid="class-member-bar"]')).toEqual([]);

            // Their own quiz in the shared course stays theirs.
            const quiz = await generateQuiz(mate, course.id, 3);
            expect(quiz.course).toBe(course.id);
            const ownersQuizzes = await api(owner, 'GET', `quizzes/?course=${course.id}`);
            expect((ownersQuizzes.results || ownersQuizzes).map(q => q.id)).not.toContain(quiz.id);

            // -- the owner sees who joined (never their progress) -------------------------
            await owner.reload();
            await expect(owner.getByText('Shared · 1 classmate')).toBeVisible();
            await owner.getByTestId('course-more').click();
            await owner.getByTestId('course-class').click();
            await expect(owner.getByRole('dialog')).toContainText('1 classmate joined');
            await expect(owner.getByRole('dialog')).toContainText('Rafi Mate');
            await owner.getByRole('dialog').getByRole('button', { name: /close/i }).first().click();

            // -- the classmate leaves: the course is gone for them --------------------------
            await bar.getByRole('button', { name: 'Leave class' }).click();
            await mate.getByRole('alertdialog').getByRole('button', { name: 'Leave class' }).click();
            await expect(mate).toHaveURL(/#\/courses$/);
            const after = await mate.request.get(`/api/courses/${course.id}/`);
            expect(after.status()).toBe(404);

            // -- stopping sharing ends the code ------------------------------------------------
            await owner.getByTestId('course-more').click();
            await owner.getByTestId('course-class').click();
            await owner.getByRole('dialog').getByRole('button', { name: 'Stop sharing' }).click();
            await owner.getByRole('alertdialog', { name: /Stop sharing this course/ }).getByRole('button', { name: 'Stop sharing' }).click();
            await expect(owner.getByTestId('class-share')).toBeVisible();
            const retry = await mate.evaluate(async (c) => {
                const token = (document.cookie.match(/csrftoken=([^;]+)/) || [])[1] || '';
                const res = await fetch('/api/classes/join/', { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-CSRFToken': token }, body: JSON.stringify({ code: c }) });
                return res.status;
            }, joinCode);
            expect(retry).toBe(404);
        } finally {
            await ownerCtx.close();
            await mateCtx.close();
        }
    });

    test('the owner edits the course and, deleting it, is told the classmates lose access', async ({ page }, testInfo) => {
        test.setTimeout(90_000);
        await signUp(page, testInfo, 'ed', 'Tania Owner');
        const code = `ED${Date.now().toString(36).slice(-5).toUpperCase()}${Math.floor(Math.random() * 90 + 10)}`;
        const course = await api(page, 'POST', 'courses/', { code, title: unique('Chemistry', testInfo) });
        const { join_code: joinCode } = await api(page, 'POST', `courses/${course.id}/sharing/`);
        // A classmate joins through the API (the first test covers the screens).
        const mateCtx = await page.context().browser().newContext({ ...testInfo.project.use });
        const mate = await mateCtx.newPage();
        try {
            await signUp(mate, testInfo, 'em', 'Rafi Mate');
            await api(mate, 'POST', 'classes/join/', { code: joinCode });
        } finally {
            await mateCtx.close();
        }

        await openApp(page, `#/courses/${course.id}`);
        await page.getByTestId('course-more').click();
        await page.getByTestId('course-edit').click();
        const form = page.getByRole('dialog', { name: `Edit ${code}` });
        await form.getByLabel('Title').fill('Organic chemistry');
        await form.getByLabel('Instructor').fill('Dr. Rahman');
        expect(await axe(page, '[role="dialog"]')).toEqual([]);
        await form.getByRole('button', { name: 'Save changes' }).click();
        await expect(page.getByRole('heading', { level: 1, name: 'Organic chemistry' })).toBeVisible();
        await expect(page.getByText('Dr. Rahman')).toBeVisible();

        await page.getByTestId('course-more').click();
        await page.getByTestId('course-edit').click();
        await expect(page.getByRole('dialog')).toContainText('1 classmate loses access');
        await page.getByTestId('course-delete').click();
        const confirm = page.getByRole('alertdialog', { name: `Delete ${code}?` });
        await expect(confirm).toContainText('1 classmate loses access, and their work on it is deleted too.');
        await confirm.getByRole('button', { name: 'Delete course' }).click();
        await expect(page).toHaveURL(/#\/courses$/);
        await expect(page.getByText(code, { exact: true })).toHaveCount(0);
        expect((await page.request.get(`/api/courses/${course.id}/`)).status()).toBe(404);
    });
});
