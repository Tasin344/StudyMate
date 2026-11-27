// 10. Classmate study (docs/research/protocol.md, apps/research): staff set up a study in the console's
// Study tab and open it; a new student whose course is in scope sees the invitation, reads the consent
// form, joins, takes the pre-test and is randomised; the "Focus next" card follows the arm (repair:
// root-cause card with the repair button, control: the plain "review your weakest topic" suggestion);
// staff see the participant only as a pseudonym; the student withdraws (their data is deleted) and staff
// close the study.  Every run uses a fresh account and a unique course code, so no other journey's
// account ever sees the study or an arm switch.
import AxeBuilder from '@axe-core/playwright';
import { PASSWORD, USERS, api, expect, test, unique, uniqueSlug, uploadText } from './fixtures.js';

const NOTES = [
    'Light energy is the energy carried by sunlight. Chlorophyll is a green pigment that absorbs light energy in the chloroplast.',
    'The chloroplast is the organelle where photosynthesis happens.',
    'The light reactions are the first stage of photosynthesis. The light reactions require chlorophyll and light energy to split water and make ATP and NADPH.',
    'ATP is the energy currency of the cell.',
    'The Calvin cycle is the second stage of photosynthesis. The Calvin cycle uses ATP and NADPH from the light reactions to fix carbon dioxide into sugar.',
    'Carbon fixation is the step where carbon dioxide is attached to RuBP.',
    'Glucose is a sugar made by the Calvin cycle.',
].join('\n\n');

const WCAG = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa'];

async function expectAccessible(page) {
    const scan = await new AxeBuilder({ page }).withTags(WCAG).analyze();
    const blocking = scan.violations.filter(v => ['serious', 'critical'].includes(v.impact));
    expect(blocking.map(v => `${v.id}: ${v.nodes.map(n => `${n.target.join(' ')} ${n.html.slice(0, 160)} ${n.failureSummary}`).join(' | ')}`)).toEqual([]);
}

/** Centre an element before using it: on phones the fixed bottom nav covers the bottom of the viewport. */
async function centred(locator) {
    await locator.evaluate(el => el.scrollIntoView({ block: 'center' }));
    return locator;
}

/** The seeded staff account in its own context, signed in through the API (no stored session needed). */
async function staffPage(browser, testInfo) {
    const { baseURL, viewport, userAgent, deviceScaleFactor, isMobile, hasTouch, locale, reducedMotion } = testInfo.project.use;
    const context = await browser.newContext({ baseURL, viewport, userAgent, deviceScaleFactor, isMobile, hasTouch, locale, reducedMotion });
    const page = await context.newPage();
    const errors = [];
    page.on('pageerror', err => errors.push(`pageerror: ${err.message}`));
    page.on('console', msg => { if (msg.type() === 'error' && /^(CSP violation|ErrorBoundary:)/.test(msg.text())) errors.push(msg.text()); });
    await page.goto('/#/login');
    await api(page, 'POST', 'auth/login/', { username: USERS.staff, password: PASSWORD });
    return {
        page,
        async done() {
            await context.close();
            expect(errors, 'uncaught page errors (staff)').toEqual([]);
        },
    };
}

/** A fresh student with a course (unique code) whose concept map is built from short notes. */
async function studentWithCourse(page, testInfo) {
    const username = uniqueSlug('study', testInfo);
    const password = `Pw-${username}-9x!`;
    await page.goto('/#/login');
    await api(page, 'POST', 'auth/register/', {
        username, email: `${username}@e2e.studymate.test`, full_name: 'Sami Study',
        password, password_confirm: password, accept_terms: true,
    });
    await api(page, 'POST', 'auth/login/', { username, password });
    const code = `RS${Date.now().toString(36).slice(-5).toUpperCase()}${Math.floor(Math.random() * 90 + 10)}`;
    const course = await api(page, 'POST', 'courses/', { code, title: unique('Study course', testInfo) });
    await uploadText(page, course.id, 'Photosynthesis notes', NOTES);
    await api(page, 'POST', 'learner/rebuild/', { course: course.id, refresh: true });
    await expect.poll(async () => {
        const map = await api(page, 'GET', `learner/map/?course=${course.id}`);
        return (map.nodes || []).length;
    }, { timeout: 60_000 }).toBeGreaterThanOrEqual(4);
    return { username, code };
}

test.describe('classmate study', () => {
    test('staff run a study; a student consents, takes the pre-test, follows an arm and withdraws', async ({ page, browser }, testInfo) => {
        test.setTimeout(180_000);
        const student = await studentWithCourse(page, testInfo);
        const title = unique('Repair pilot', testInfo);

        // Staff: create the study in the Study tab, check the consent preview, open it.
        const staff = await staffPage(browser, testInfo);
        await staff.page.goto('/#/admin/study');
        await staff.page.reload();
        await staff.page.getByRole('heading', { level: 1, name: 'Study' }).waitFor();
        await staff.page.getByRole('button', { name: 'New study' }).first().click();
        const dialog = staff.page.getByRole('dialog');
        await dialog.getByLabel('Title').fill(title);
        await dialog.getByLabel('Course codes (comma separated)').fill(student.code);
        await dialog.getByRole('button', { name: 'Preview' }).first().click();
        await expect(dialog.getByText('What is this study?')).toBeVisible();
        await dialog.getByRole('button', { name: 'Save' }).click();
        await expect(dialog).toBeHidden();
        await staff.page.getByRole('button', { name: /Open for recruiting/ }).click();
        const detail = staff.page.getByRole('region', { name: new RegExp(title) });
        await expect(detail.getByText('Recruiting', { exact: true })).toBeVisible();
        await expectAccessible(staff.page);

        // Student: the dashboard invitation leads to the consent page.
        await page.goto('/#/');
        await page.reload();
        // The new account is unverified: put the reminder away (it covers content on phones; remembered per tab).
        await page.getByRole('button', { name: 'Dismiss email verification reminder' }).click();
        const invite = page.getByRole('region', { name: `Take part in a study: ${title}` });
        await expect(invite).toBeVisible();
        await invite.getByRole('link', { name: 'Read more' }).click();
        await expect(page.getByRole('heading', { name: 'Consent form' })).toBeVisible();
        await expect(page.getByText('Can I stop?')).toBeVisible();
        await expectAccessible(page);
        const join = page.getByRole('button', { name: /Join the study/ });
        await expect(join).toBeDisabled();
        await (await centred(page.getByLabel(/I have read the consent form/))).check();
        await (await centred(join)).click();

        // Pre-test: every question answered, then submitted; the student is randomised.
        await expect(page.getByRole('heading', { name: 'Pre-test' })).toBeVisible();
        const questions = page.locator('form fieldset');
        const count = await questions.count();
        expect(count).toBeGreaterThanOrEqual(8);
        const submit = page.getByRole('button', { name: /Submit answers/ });
        await expect(submit).toBeDisabled();
        for (let i = 0; i < count; i += 1) await (await centred(questions.nth(i).getByRole('radio').first())).check();
        await expect(page.getByText(`${count} of ${count} answered`)).toBeVisible();
        await expect(submit).toBeEnabled();
        await expect(submit).toHaveCSS('opacity', '1'); // the enabled style has faded in
        await expectAccessible(page);
        await (await centred(submit)).click();
        await expect(page.getByRole('heading', { name: 'You are in the study' })).toBeVisible();
        const me = await api(page, 'GET', 'research/me/');
        expect(['repair', 'control']).toContain(me.arm);

        // The "Focus next" card follows the arm; the other arm is checked by answering /me/ for it.
        const expectArm = async (arm) => {
            await page.goto('/#/');
            await page.reload();
            if (arm === 'control') {
                await expect(page.getByRole('heading', { name: /Review your weakest topic/ })).toBeVisible();
                await expect(page.getByRole('link', { name: /Start a 5-minute repair/ })).toHaveCount(0);
            } else {
                await expect(page.getByRole('link', { name: /Start a 5-minute repair/ }).first()).toBeVisible();
                await expect(page.getByRole('heading', { name: /Review your weakest topic/ })).toHaveCount(0);
            }
        };
        await expectArm(me.arm);
        const other = me.arm === 'repair' ? 'control' : 'repair';
        await page.route('**/api/research/me/', route => route.fulfill({ json: { arm: other, study: me.study, state: 'active' } }));
        await expectArm(other);
        await expectAccessible(page);
        await page.unroute('**/api/research/me/');

        // Staff: the participant appears as a pseudonym only.
        await staff.page.reload();
        await staff.page.getByRole('button', { name: new RegExp(title) }).click();
        const people = staff.page.getByRole('region', { name: 'Participants' });
        await expect(people.getByText(/^P-[0-9a-f]{10}$/)).toHaveCount(1);
        await expect(people.getByText(student.username)).toHaveCount(0);

        // Student: leave the study; the research data is deleted and the normal app returns.
        await page.goto(`/#/study/${me.study}`);
        await (await centred(page.getByRole('button', { name: /Leave the study/ }))).click();
        await page.getByRole('alertdialog').getByRole('button', { name: /Leave and delete my data/ }).click();
        await expect(page.getByRole('heading', { name: 'You left this study' })).toBeVisible();
        expect((await api(page, 'GET', 'research/me/')).arm).toBeNull();

        // Staff: the withdrawal is counted; close the study (no study is left recruiting).
        await staff.page.getByRole('button', { name: 'Refresh' }).click();
        await expect(people.getByText('Withdrawn', { exact: true })).toBeVisible();
        await staff.page.getByRole('button', { name: 'Close the study' }).click();
        await staff.page.getByRole('alertdialog').getByRole('button', { name: 'Close the study' }).click();
        await expect(staff.page.getByRole('region', { name: new RegExp(title) }).getByText('Closed', { exact: true })).toBeVisible();
        await staff.done();
    });
});
