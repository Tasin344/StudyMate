// 4. Planner: personal tasks on the board (keyboard moves persist), an
// exam-prep plan built from a deadline, and the calendar subscription feed.
import { STATE, api, desktopOnly, expect, isMobile, seededCourse, test, unique } from './fixtures.js';

test.use({ storageState: STATE.student });

/** YYYY-MM-DD, ``days`` from today (local time). */
const isoDay = (days) => {
    const d = new Date();
    d.setDate(d.getDate() + days);
    const p = n => String(n).padStart(2, '0');
    return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`;
};

const column = (page, name) => page.getByRole('region', { name: 'Task board' })
    .locator('div.board-col').filter({ has: page.getByRole('heading', { level: 2, name: new RegExp(name) }) });

test('a personal task gets a due date, moves to Done with the keyboard and stays there', async ({ page }, testInfo) => {
    const title = unique('Revise enzymes', testInfo);
    await page.goto('/#/planner');
    await expect(page.getByRole('heading', { level: 1, name: 'Your plan' })).toBeVisible();

    const add = page.getByRole('textbox', { name: 'Add a personal task' });
    await add.fill(title);
    await add.press('Enter');
    const card = page.getByRole('article', { name: `${title}, personal task` });
    await expect(column(page, 'To do').getByRole('article', { name: `${title}, personal task` })).toBeVisible();

    // Give it a due date in the edit dialog.
    await card.getByRole('button', { name: `Edit task ${title}` }).click();
    const dialog = page.getByRole('dialog', { name: 'Edit task' });
    await dialog.getByLabel('Due date').fill(isoDay(3));
    await dialog.getByRole('button', { name: 'Save' }).click();
    await expect(dialog).toHaveCount(0);
    await expect(page.getByText('Task updated.')).toBeVisible();
    await expect(card.getByText(/in 3 days|3 days/i)).toBeVisible();

    // Alt+ArrowRight twice: To do -> In progress -> Done; focus follows the card.
    await card.focus();
    await page.keyboard.press('Alt+ArrowRight');
    await expect(column(page, 'In progress').getByRole('article', { name: `${title}, personal task` })).toBeFocused();
    await page.keyboard.press('Alt+ArrowRight');
    const done = column(page, 'Done').getByRole('article', { name: `${title}, personal task` });
    await expect(done).toBeFocused();

    // Newest first: the list is paged (100 at most), and other runs' tasks must not hide this one.
    const ownTask = async () => {
        const tasks = await api(page, 'GET', 'tasks/?ordering=-created_at&page_size=50');
        return (Array.isArray(tasks) ? tasks : tasks.results).find(t => t.title === title);
    };
    await expect.poll(async () => { const task = await ownTask(); return task && task.status; }).toBe('done');
    const { id } = await ownTask();

    await page.reload();
    // Phones show one column at a time: the board opens on To do.
    if (isMobile(testInfo)) {
        await expect(page.getByRole('tab', { name: /To do/ })).toHaveAttribute('aria-selected', 'true');
        await page.getByRole('tab', { name: /Done/ }).click();
    }
    await expect(column(page, 'Done').getByRole('article', { name: `${title}, personal task` })).toBeVisible();
    await expect(column(page, 'To do').getByRole('article', { name: `${title}, personal task` })).toHaveCount(0);
    await api(page, 'DELETE', `tasks/${id}/`);  // leave the shared account as it was
});

test('every planner panel has the same surface, padding and header; the board and the lists start level', async ({ page }, testInfo) => {
    await page.goto('/#/planner');
    await expect(page.getByRole('heading', { level: 1, name: 'Your plan' })).toBeVisible();
    await expect(page.getByRole('heading', { level: 2, name: /^Sync with your calendar/ })).toBeVisible();
    await expect(page.getByRole('heading', { level: 2, name: /^Today's study/ })).toBeVisible();
    const panels = await page.locator('main .board-col, main section.glass').evaluateAll(nodes => nodes.map(n => {
        const cs = getComputedStyle(n);
        const h2 = n.querySelector('h2');
        const hs = h2 ? getComputedStyle(h2) : null;
        return { name: h2 ? h2.textContent : '', padding: cs.padding, radius: cs.borderRadius, background: cs.backgroundColor,
                 font: hs ? `${hs.fontFamily.split(',')[0]} ${hs.fontSize} ${hs.fontWeight}` : '' };
    }));
    // Board columns (3) - or, with nothing on the board, one empty state instead - then Deadlines,
    // Today's study, Notes, Focus timer, Calendar sync.
    const empty = await page.getByTestId('planner-empty').count();
    expect(panels.length).toBe(empty ? 5 : 8);
    for (const key of ['padding', 'radius', 'background']) {
        expect(new Set(panels.map(p => p[key])).size, `${key}: ${JSON.stringify(panels.map(p => [p.name, p[key]]))}`).toBe(1);
    }
    // Column headings are visually hidden on phones (the tabs name them); the others match everywhere.
    const fonts = panels.filter((p, i) => !isMobile(testInfo) || empty || i >= 3).map(p => p.font);
    expect(new Set(fonts).size, JSON.stringify(fonts)).toBe(1);
    if (!isMobile(testInfo)) {
        const top = async (locator) => (await locator.boundingBox()).y;
        const board = await top(page.locator('main .board-col, main [data-testid="planner-empty"]').first());
        const deadlines = await top(page.locator('section[aria-labelledby="deadlines-h"]'));
        expect(Math.abs(board - deadlines)).toBeLessThanOrEqual(1);
    } else if (!empty) {
        // One column at a time, chosen with tabs that carry the counts.
        const tabs = page.getByRole('tablist', { name: 'Task board' }).getByRole('tab');
        await expect(tabs).toHaveCount(3);
        await expect(page.locator('main .board-col:visible')).toHaveCount(1);
        await tabs.nth(1).click();
        await expect(tabs.nth(1)).toHaveAttribute('aria-selected', 'true');
        await expect(page.locator('main .board-col:visible h2')).toHaveText(/In progress/);
    }
});

test.describe('exam prep and calendar sync', () => {
    desktopOnly();

    test('builds a study plan from an exam deadline and ticks a session', async ({ page }, testInfo) => {
        await page.goto('/#/');
        const { course } = await seededCourse(page);
        const examTitle = unique('Biology midterm', testInfo);
        const deadline = await api(page, 'POST', 'deadlines/', {
            title: examTitle, kind: 'exam', course: course.id, due_at: `${isoDay(6)}T09:00:00Z`,
        });

        await page.goto('/#/exam-prep');
        await expect(page.getByRole('heading', { level: 1, name: 'Study plans' })).toBeVisible();
        await page.getByRole('button', { name: /New plan|Plan for an exam/ }).first().click();
        const dialog = page.getByRole('dialog', { name: 'Plan for an exam' });
        await expect(dialog.getByRole('radio', { name: 'From my deadlines' })).toHaveAttribute('aria-checked', 'true');
        await dialog.getByLabel('Exam', { exact: true }).selectOption(String(deadline.id));
        await dialog.getByRole('button', { name: 'Create plan' }).click();

        await expect(page.getByText('Study plan ready.')).toBeVisible();
        await expect(page.getByRole('heading', { level: 1, name: examTitle })).toBeVisible();
        const schedule = page.getByRole('region', { name: 'Schedule' });
        const first = schedule.getByRole('checkbox').first();
        await expect(first).not.toBeChecked();
        await first.check();
        await expect(first).toBeChecked();
        await expect(page.getByText(/· 1\/\d+ sessions/)).toBeVisible();

        await page.reload();
        await expect(page.getByRole('region', { name: 'Schedule' }).getByRole('checkbox').first()).toBeChecked();
    });

    test('the calendar sync card opens the steps and links to an iCalendar feed (the link is never shown raw)', async ({ page }) => {
        await page.goto('/#/planner');
        const card = page.getByRole('region', { name: 'Sync with your calendar' });
        await expect(card.getByRole('button', { name: 'Connect a calendar' })).toBeVisible();
        const { url } = await api(page, 'GET', 'calendar/feed/');
        expect(url).toMatch(/^https?:\/\/.+/);
        await expect(page.locator('main')).not.toContainText(url);
        const res = await page.request.get(url);
        expect(res.status()).toBe(200);
        expect(res.headers()['content-type']).toContain('text/calendar');
        expect(await res.text()).toContain('BEGIN:VCALENDAR');
        await card.getByRole('button', { name: 'Connect a calendar' }).click();
        const dialog = page.getByRole('dialog', { name: 'Sync with your calendar' });
        await expect(dialog.getByRole('link', { name: 'Open in calendar app' })).toHaveAttribute('href', /^webcal:\/\//);
        await expect(dialog.getByRole('button', { name: 'Copy calendar link' })).toBeVisible();
        await expect(dialog.getByRole('list')).toContainText(/Google|calendar/i);
        await expect(dialog).not.toContainText(url);
        await dialog.getByRole('button', { name: 'Close' }).click();
        await expect(dialog).toHaveCount(0);
    });
});
