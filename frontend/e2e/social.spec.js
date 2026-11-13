// 5. Social: a deck shared by link and imported by a friend, and a study
// group the friend joins with its invite code (both see the leaderboard).
import { STATE, api, createCourse, desktopOnly, expect, freshDeck, listOf, pageAs, test, unique } from './fixtures.js';

test.use({ storageState: STATE.student });

test.describe('sharing and groups', () => {
    desktopOnly();

    test('a shared deck is imported by a friend into their course', async ({ page, browser }, testInfo) => {
        await page.goto('/#/');
        const { deck } = await freshDeck(page, testInfo, 2);

        await page.goto('/#/review');
        const tile = page.locator('div.glass').filter({ has: page.getByRole('heading', { name: deck.title, exact: true }) });
        await tile.getByRole('button', { name: `Share deck ${deck.title}` }).click();
        const dialog = page.getByRole('dialog', { name: 'Share deck' });
        const link = dialog.getByLabel('Share link');
        await expect(link).toHaveValue(/\/#\/shared\/[\w-]+$/);
        const url = new URL(await link.inputValue());
        await dialog.getByRole('button', { name: 'Done' }).click();

        const friend = await pageAs(browser, 'friend', testInfo);
        await friend.page.goto('/#/');
        const course = await createCourse(friend.page, testInfo, 'Friend course');
        await friend.page.goto(`/${url.hash}`);
        await expect(friend.page.getByRole('heading', { level: 1, name: deck.title })).toBeVisible();
        await expect(friend.page.getByText(/^Stella shared this/)).toBeVisible();
        await friend.page.getByLabel('Import into course').selectOption(String(course.id));
        await friend.page.getByRole('button', { name: 'Import', exact: true }).click();
        await expect(friend.page.getByText(`Imported into ${course.code}`, { exact: true })).toBeVisible();
        await expect(friend.page.getByRole('link', { name: 'Review cards' })).toHaveAttribute('href', '#/review');

        const imported = listOf(await api(friend.page, 'GET', 'decks/')).filter(d => d.course === course.id);
        expect(imported).toHaveLength(1);
        expect(imported[0].card_count).toBe(deck.card_count);
        await friend.done();
    });

    test('a friend joins a study group by invite code and both see the leaderboard', async ({ page, browser }, testInfo) => {
        const name = unique('Exam crew', testInfo);
        await page.goto('/#/groups');
        await expect(page.getByRole('heading', { level: 1, name: 'Study together' })).toBeVisible();
        await page.getByLabel('New group').fill(name);
        await page.getByRole('button', { name: 'Create group' }).click();
        await expect(page.getByRole('heading', { level: 1, name })).toBeVisible();
        const code = await page.getByRole('textbox', { name: 'Invite code' }).inputValue();
        expect(code).toMatch(/^[A-Z0-9]{6,}$/);

        const friend = await pageAs(browser, 'friend', testInfo);
        await friend.page.goto('/#/groups');
        await friend.page.getByLabel('Join with an invite code').fill(code);
        await friend.page.getByRole('button', { name: 'Join group' }).click();
        await expect(friend.page.getByRole('heading', { level: 1, name })).toBeVisible();
        await expect(friend.page.getByText('2 members')).toBeVisible();
        const friendBoard = friend.page.getByRole('region', { name: 'This week' });
        await expect(friendBoard.getByText('Stella', { exact: true })).toBeVisible();
        await expect(friendBoard.getByText('Frida you')).toBeVisible();
        await friend.done();

        await page.reload();
        await expect(page.getByText('2 members · you are the owner')).toBeVisible();
        const board = page.getByRole('region', { name: 'This week' });
        await expect(board.getByText('Frida', { exact: true })).toBeVisible();
        await expect(board.getByText('Stella you')).toBeVisible();
        await expect(page.getByRole('region', { name: 'Members' }).getByRole('listitem')).toHaveCount(2);

        // The owner deletes the group (keeps the accounts under the per-user group limit).
        await page.getByRole('button', { name: 'Delete group' }).click();
        await page.getByRole('alertdialog', { name: `Delete ${name}?` }).getByRole('button', { name: 'Delete group' }).click();
        await expect(page.getByText('Group deleted.')).toBeVisible();
        await expect(page).toHaveURL(/#\/groups$/);
        await expect(page.getByRole('link', { name: new RegExp(name) })).toHaveCount(0);
    });
});
