// 4. Planner: personal tasks on the board (keyboard moves persist), an
// exam-prep plan built from a deadline, and the calendar subscription feed.
import { STATE, api, desktopOnly, expect, seededCourse, test, unique } from './fixtures.js';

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

    await expect.poll(async () => {
        const tasks = await api(page, 'GET', 'tasks/?page_size=500');
        const task = (Array.isArray(tasks) ? tasks : tasks.results).find(t => t.title === title);
        return task && task.status;
    }).toBe('done');

    await page.reload();
    await expect(column(page, 'Done').getByRole('article', { name: `${title}, personal task` })).toBeVisible();
    await expect(column(page, 'To do').getByRole('article', { name: `${title}, personal task` })).toHaveCount(0);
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

    test('the calendar sync card links to an iCalendar feed', async ({ page }) => {
        await page.goto('/#/planner');
        const card = page.getByRole('region', { name: 'Calendar sync' });
        const url = card.getByLabel('Calendar subscription link');
        await expect(url).toHaveValue(/^https?:\/\/.+/);
        const res = await page.request.get(await url.inputValue());
        expect(res.status()).toBe(200);
        expect(res.headers()['content-type']).toContain('text/calendar');
        expect(await res.text()).toContain('BEGIN:VCALENDAR');
        await expect(card.getByRole('link', { name: 'Open in calendar app' })).toHaveAttribute('href', /^webcal:\/\//);
    });
});
