// 6. Account: the notification bell, Help & feedback with a staff reply,
// the data export and the staff-only console.
import { readFile } from 'node:fs/promises';
import { STATE, api, desktopOnly, expect, pageAs, test, unique } from './fixtures.js';

test.use({ storageState: STATE.student });

test.describe('account', () => {
    desktopOnly();
    // In order, one worker: the announcement below reaches every student, and the bell test
    // before it counts unread notifications.
    test.describe.configure({ mode: 'default' });

    test('the bell lists a new notification and "Mark all read" clears the badge', async ({ browser }, testInfo) => {
        // The friend account: no other journey sends it notifications.
        const friend = await pageAs(browser, 'friend', testInfo);
        const { page } = friend;
        await page.goto('/#/');
        await api(page, 'POST', 'notifications/test/');
        await page.reload();

        const bell = page.getByRole('banner').getByRole('button', { name: /^Notifications, \d+ unread$/ });
        await expect(bell).toBeVisible();
        await bell.click();
        const panel = page.getByRole('dialog', { name: 'Notifications' });
        await expect(panel.getByText('Test notification').first()).toBeVisible();
        await panel.getByRole('button', { name: 'Mark all read' }).click();
        await expect(panel.getByRole('button', { name: 'Mark all read' })).toHaveCount(0);
        await page.keyboard.press('Escape');
        await expect(panel).toHaveCount(0);
        await expect(page.getByRole('banner').getByRole('button', { name: 'Notifications', exact: true })).toBeFocused();

        await page.reload();
        await expect(page.getByRole('banner').getByRole('button', { name: 'Notifications', exact: true })).toBeVisible();
        expect((await api(page, 'GET', 'notifications/unread-count/')).count).toBe(0);
        await friend.done();
    });

    test('a support message gets a staff reply that the student sees', async ({ page, browser }, testInfo) => {
        const subject = unique('Export question', testInfo);
        await page.goto('/#/support');
        await expect(page.getByRole('heading', { level: 1, name: 'How can we help?' })).toBeVisible();
        const form = page.getByRole('form', { name: 'Send us a message' });
        await form.getByLabel('Subject').fill(subject);
        await form.getByLabel('Message').fill('How do I download everything I uploaded? I need it for my portfolio.');
        await form.getByRole('button', { name: 'Send' }).click();
        await expect(page.getByText('Thanks! Your message reached the StudyMate team.')).toBeVisible();
        const mine = page.getByRole('region', { name: 'Your messages' }).locator('article').filter({ hasText: subject });
        await expect(mine).toBeVisible();

        const staff = await pageAs(browser, 'staff', testInfo);
        await staff.page.goto('/#/admin/support');
        await expect(staff.page.getByRole('navigation', { name: 'Admin console' }).getByRole('link', { name: /Support/ })).toHaveAttribute('aria-current', 'page');
        await staff.page.getByLabel('Search tickets').fill(subject);
        await staff.page.getByRole('button', { name: `Open ticket ${subject}` }).click();
        const ticket = staff.page.getByRole('dialog', { name: subject });
        await ticket.getByLabel('Reply to the user').fill('Settings, Your data, Export my data gives you a ZIP with every file.');
        await ticket.getByRole('button', { name: 'Send reply' }).click();
        await staff.page.getByRole('alertdialog', { name: 'Send this reply?' }).getByRole('button', { name: 'Send reply' }).click();
        await expect(staff.page.getByText(/^Reply saved/)).toBeVisible();
        await expect(ticket).toHaveCount(0);
        await staff.done();

        await page.reload();
        await expect(mine.getByText(/^Reply from the StudyMate team/)).toBeVisible();
        await expect(mine.getByText('Settings, Your data, Export my data gives you a ZIP with every file.')).toBeVisible();
    });

    test('the data export downloads a ZIP archive', async ({ browser }, testInfo) => {
        // The staff account owns almost nothing, so its export stays small and fast.
        const staff = await pageAs(browser, 'staff', testInfo);
        const { page } = staff;
        await page.goto('/#/settings');
        const downloading = page.waitForEvent('download');
        await page.getByRole('button', { name: 'Export my data' }).click();
        const download = await downloading;
        expect(download.suggestedFilename()).toMatch(/\.zip$/);
        const bytes = await readFile(await download.path());
        expect(bytes.subarray(0, 2).toString()).toBe('PK');
        await staff.done();
    });

    test('staff send an announcement and a student finds it under the bell', async ({ page, browser }, testInfo) => {
        const title = unique('Exam timetable', testInfo);
        const staff = await pageAs(browser, 'staff', testInfo);
        await staff.page.goto('/#/admin/announcements');
        await expect(staff.page.getByRole('heading', { level: 1, name: 'Announcements' })).toBeVisible();
        await staff.page.getByLabel('Title').fill(title);
        await staff.page.getByLabel('Message (optional)').fill('Finals start on 5 January. Check the planner.');
        // The audience chips sit inside the form: choosing one must not send it.
        await staff.page.getByRole('button', { name: 'Everyone (incl. staff)' }).click();
        await expect(staff.page.getByRole('alertdialog')).toHaveCount(0);
        await staff.page.getByRole('button', { name: 'All students' }).click();
        await staff.page.getByLabel('Opens').selectOption('#/planner');
        await staff.page.getByRole('button', { name: 'Send announcement' }).click();
        await staff.page.getByRole('alertdialog', { name: 'Send this announcement?' }).getByRole('button', { name: 'Send' }).click();
        await expect(staff.page.getByText(/^Sent to \d+ students?\.$/)).toBeVisible();
        await expect(staff.page.getByTestId('announcement-list').getByText(title)).toBeVisible();
        await expect(staff.page.getByLabel('Title')).toHaveValue('');
        await staff.done();

        await page.goto('/#/');
        await page.getByRole('banner').getByRole('button', { name: /^Notifications/ }).click();
        const panel = page.getByRole('dialog', { name: 'Notifications' });
        await expect(panel.getByText(title)).toBeVisible();
    });

    test('staff set a student\'s daily AI limits; deleting needs the username typed', async ({ browser }, testInfo) => {
        const staff = await pageAs(browser, 'staff', testInfo);
        const { page } = staff;
        await page.goto('/#/admin/users');
        await page.getByLabel('Search users').fill('e2e_friend');
        await page.getByRole('button', { name: 'View e2e_friend' }).click();
        const dialog = page.getByRole('dialog');
        await expect(dialog.getByRole('heading', { name: 'Daily AI limits' })).toBeVisible();
        await expect(dialog.getByTestId('quota-today')).toContainText('questions');

        await dialog.getByLabel('Questions a day').fill('999');
        await dialog.getByLabel('Reason (optional)').fill('e2e check');
        await dialog.getByRole('button', { name: 'Save' }).click();
        await expect(page.getByText(/^Daily limits of e2e_friend: 999 questions/)).toBeVisible();
        await expect(dialog.getByTestId('quota-today')).toContainText('/ 999 questions');
        // Back to the site default.
        await dialog.getByLabel('Questions a day').fill('');
        await dialog.getByLabel('Reason (optional)').fill('');
        await dialog.getByRole('button', { name: 'Save' }).click();
        await expect(page.getByText(/^Daily limits of e2e_friend: the site default/)).toBeVisible();
        await expect(dialog.getByLabel('Questions a day')).toHaveValue('');

        // e2e_staff is not a superuser: no staff changes, and nothing is deleted without the name.
        await expect(dialog.getByRole('button', { name: 'Make staff' })).toHaveCount(0);
        const del = dialog.getByRole('button', { name: 'Delete account' });
        await expect(del).toBeDisabled();
        await dialog.getByLabel(/^Type e2e_friend to confirm/).fill('e2e_frien');
        await expect(del).toBeDisabled();
        await staff.done();
    });

    test('staff land on the admin console, and its sections are their menu', async ({ browser }, testInfo) => {
        const staff = await pageAs(browser, 'staff', testInfo);
        const { page } = staff;
        await page.goto('/#/');
        await expect(page).toHaveURL(/#\/admin$/);
        await expect(page.getByRole('heading', { level: 1, name: 'Overview' })).toBeVisible();
        const nav = page.getByRole('navigation', { name: 'Admin console' });
        await expect(nav.getByRole('link', { name: /Overview/ })).toHaveAttribute('aria-current', 'page');
        // None of the study app's destinations.
        for (const name of [/^Dashboard$/, /^Courses$/, /^Tutor$/, /^Planner$/]) await expect(page.getByRole('link', { name })).toHaveCount(0);
        await expect(page.getByRole('button', { name: 'Study tools' })).toHaveCount(0);

        await nav.getByRole('link', { name: /Users/ }).click();
        await expect(page).toHaveURL(/#\/admin\/users$/);
        await expect(page.getByRole('heading', { level: 1, name: 'Users' })).toBeVisible();
        await expect(nav.getByRole('link', { name: /Users/ })).toHaveAttribute('aria-current', 'page');
        await expect(nav.getByRole('link', { name: /Overview/ })).not.toHaveAttribute('aria-current', 'page');
        // The logo goes back to the console, not to a student dashboard.
        await page.getByRole('banner').getByRole('link', { name: /StudyMate/ }).click();
        await expect(page).toHaveURL(/#\/admin$/);
        // The account menu names the role and keeps the account pages, without "Help & feedback".
        await page.getByRole('button', { name: 'Account menu' }).click();
        await expect(page.getByRole('menu').getByText('Staff account')).toBeVisible();
        await expect(page.getByRole('menuitem', { name: /Help & feedback/ })).toHaveCount(0);
        await staff.done();
    });

    test('the staff console is not available to students', async ({ page }) => {
        await page.goto('/#/admin');
        await expect(page.getByRole('heading', { name: 'Page not found' })).toBeVisible();
        await page.getByRole('button', { name: 'Account menu' }).click();
        await expect(page.getByRole('menuitem', { name: 'Help & feedback' })).toBeVisible();
        await expect(page.getByRole('menuitem', { name: 'Admin console' })).toHaveCount(0);
        const res = await page.request.get('/api/staff/overview/');
        expect(res.status()).toBe(403);
    });
});
