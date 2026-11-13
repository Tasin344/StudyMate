// 3. Flashcard review: flip and rate a whole deck, and rate a card while
// offline - the rating waits on the device and syncs when the connection
// comes back.
import { STATE, api, desktopOnly, expect, freshDeck, test } from './fixtures.js';

test.use({ storageState: STATE.student });

const cardsOf = async (page, deckId) => api(page, 'GET', `decks/${deckId}/cards/`);

/** Open #/review and start the session of one deck. */
async function startDeck(page, deck) {
    await page.goto('/#/review');
    await expect(page.getByRole('heading', { level: 1, name: 'Flashcard review' })).toBeVisible();
    const tile = page.locator('div.glass').filter({ has: page.getByRole('heading', { name: deck.title, exact: true }) });
    await expect(tile.getByText(`${deck.card_count} due`)).toBeVisible();
    await tile.getByRole('button', { name: 'Review', exact: true }).click();
    await expect(page.getByText(`1 / ${deck.card_count}`)).toBeVisible();
}

test.describe('flashcard review', () => {
    desktopOnly();

    test('flips and rates every card of a deck', async ({ page }, testInfo) => {
        await page.goto('/#/');
        const { deck } = await freshDeck(page, testInfo, 3);
        expect(deck.card_count).toBeGreaterThan(1);
        await startDeck(page, deck);

        // First card with the mouse: flip, then rate "Good".
        const ratings = page.getByRole('group', { name: 'How well did you remember?' });
        await expect(ratings).toHaveCount(0);
        await page.getByRole('button', { name: 'Show answer' }).click();
        await expect(ratings).toBeVisible();
        await ratings.getByRole('button', { name: /^Good/ }).click();
        await expect(page.getByText(`2 / ${deck.card_count}`)).toBeVisible();

        // The rest with the keyboard: Space flips, 1-4 rate.
        for (let i = 2; i <= deck.card_count; i++) {
            await expect(page.getByText(`${i} / ${deck.card_count}`)).toBeVisible();
            await page.keyboard.press('Space');
            await expect(ratings).toBeVisible();
            await page.keyboard.press(i % 2 ? '3' : '4'); // Good / Easy
        }

        await expect(page.getByRole('heading', { level: 1, name: 'Session complete' })).toBeVisible();
        await expect(page.getByText(`You reviewed ${deck.card_count} cards`)).toBeVisible();

        // Every card was recalled, so each is scheduled ahead and none is due.
        expect((await cardsOf(page, deck.id)).every(c => c.repetitions === 1)).toBe(true);
        const decks = await api(page, 'GET', 'decks/');
        expect(decks.find(d => d.id === deck.id).due_count).toBe(0);
    });

    test('a rating made offline is queued and synced when back online', async ({ page, context }, testInfo) => {
        await page.goto('/#/');
        const { deck } = await freshDeck(page, testInfo, 2);
        await startDeck(page, deck);

        await context.setOffline(true);
        await page.getByRole('button', { name: 'Show answer' }).click();
        await page.getByRole('group', { name: 'How well did you remember?' }).getByRole('button', { name: /^Good/ }).click();
        const chip = page.getByRole('status').filter({ hasText: 'Offline · 1 to sync' });
        await expect(chip).toBeVisible();
        // Nothing reached the server yet.
        expect((await cardsOf(page, deck.id)).every(c => c.repetitions === 0)).toBe(true);

        await context.setOffline(false);
        await expect(page.getByText('Synced 1 offline review.')).toBeVisible();
        await expect(page.getByRole('status').filter({ hasText: /to sync|waiting to sync/ })).toHaveCount(0);
        await expect.poll(async () => (await cardsOf(page, deck.id)).filter(c => c.repetitions === 1).length).toBe(1);
    });
});
