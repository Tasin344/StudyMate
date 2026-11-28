// Read with the tutor: the AI tutor beside the reader (learning/ReaderTutor.jsx, apps/api/chat_reading.py).
// Desktop: a pane next to the page that follows the page, answers "Explain this page" and whose
// citations turn the reader's page; phones: a floating button and a bottom sheet (focus kept inside,
// Escape closes); both: "Ask the tutor" on a text selection. Runs on the local provider (e2e server).
import { STATE, api, createCourse, expect, isMobile, test, unique } from './fixtures.js';

test.use({ storageState: STATE.student });

const PAGES = [
    ['Mitochondria are the powerhouse of the cell.', 'They make ATP through cellular respiration on the inner membrane.',
        'The folds of the inner membrane are called cristae.', 'Mitochondria carry their own circular DNA.',
        'Cells that need a lot of energy, like muscle cells, have many mitochondria.'],
    ['Ribosomes translate messenger RNA into proteins.', 'Translation starts at the start codon AUG.',
        'Transfer RNA brings the amino acids to the ribosome.', 'Translation ends when the ribosome reaches a stop codon.',
        'Free ribosomes float in the cytoplasm of the cell.'],
    ['The Golgi apparatus packages proteins into vesicles.', 'Vesicles leave the Golgi from its trans face.',
        'The Golgi adds sugar groups to some proteins.', 'Vesicles carry the proteins to the cell membrane.',
        'Lysosomes are made by the Golgi apparatus as well.'],
];

/** A small PDF with a text layer: one page per array of lines (Helvetica, no dependencies). */
function makePdf(pages) {
    const objects = [];
    objects[1] = '<< /Type /Catalog /Pages 2 0 R >>';
    objects[2] = `<< /Type /Pages /Kids [${pages.map((_, i) => `${4 + i * 2} 0 R`).join(' ')}] /Count ${pages.length} >>`;
    objects[3] = '<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>';
    pages.forEach((lines, i) => {
        const text = lines.map(l => `(${l.replace(/[\\()]/g, m => `\\${m}`)}) Tj T*`).join(' ');
        const content = `BT /F1 14 Tf 72 720 Td 22 TL ${text} ET`;
        objects[4 + i * 2] = `<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 3 0 R >> >> /Contents ${5 + i * 2} 0 R >>`;
        objects[5 + i * 2] = `<< /Length ${Buffer.byteLength(content)} >>\nstream\n${content}\nendstream`;
    });
    let out = '%PDF-1.4\n';
    const offsets = [];
    for (let n = 1; n < objects.length; n += 1) {
        offsets[n] = Buffer.byteLength(out);
        out += `${n} 0 obj\n${objects[n]}\nendobj\n`;
    }
    const xref = Buffer.byteLength(out);
    out += `xref\n0 ${objects.length}\n0000000000 65535 f \n`;
    out += offsets.slice(1).map(o => `${String(o).padStart(10, '0')} 00000 n \n`).join('');
    out += `trailer\n<< /Size ${objects.length} /Root 1 0 R >>\nstartxref\n${xref}\n%%EOF\n`;
    return Buffer.from(out, 'latin1');
}

async function uploadPdf(page, courseId, title) {
    const ctx = page.context();
    const csrf = async () => ((await ctx.cookies()).find(c => c.name === 'csrftoken') || {}).value || '';
    if (!(await csrf())) await ctx.request.get('/');
    const res = await ctx.request.post('/api/documents/upload/', {
        multipart: { course: String(courseId), title, file: { name: 'organelles.pdf', mimeType: 'application/pdf', buffer: makePdf(PAGES) } },
        headers: { 'X-CSRFToken': await csrf(), Accept: 'application/json' },
    });
    expect(res.ok(), `upload: ${res.status()} ${(await res.text()).slice(0, 200)}`).toBeTruthy();
    const doc = await res.json();
    await expect.poll(async () => (await api(page, 'GET', `documents/${doc.id}/`)).status, { timeout: 60_000 }).toBe('ready');
    return doc;
}

const asked = page => page.waitForResponse(r => r.url().includes('/ask_stream/') && r.request().method() === 'POST', { timeout: 75_000 });

test.describe('Read with the tutor', () => {
    let course = null;
    let doc = null;

    test.beforeEach(async ({ page }, testInfo) => {
        await page.goto('/#/');
        course = await createCourse(page, testInfo, 'Reader tutor');
        doc = await uploadPdf(page, course.id, unique('Organelles', testInfo));
    });

    test.afterEach(async ({ page }) => {
        // The course takes its document and the document's chat with it.
        if (course) await api(page, 'DELETE', `courses/${course.id}/`).catch(() => {});
        course = null;
    });

    test('desktop: the tutor sits beside the page, follows it, and its citation turns the page', async ({ page }, testInfo) => {
        test.skip(isMobile(testInfo), 'the side-by-side layout is for wide screens');
        await page.goto(`/#/read/${doc.id}?page=2`);
        await expect(page.locator('canvas').first()).toBeVisible();
        const panel = page.getByRole('complementary', { name: 'Read with the tutor' });
        await expect(panel).toBeVisible();
        const context = panel.getByTestId('reader-tutor-context');
        await expect(context).toHaveText(`Reading ${doc.title} · page 2`);

        // Two panes, side by side, no sideways scrolling.
        const layout = await page.evaluate(() => {
            const bar = document.querySelector('[role=toolbar]').getBoundingClientRect();
            const aside = document.getElementById('reader-tutor-panel').getBoundingClientRect();
            return { barRight: bar.right, asideLeft: aside.left, asideWidth: aside.width, overflow: document.scrollingElement.scrollWidth - window.innerWidth };
        });
        expect(layout.asideLeft).toBeGreaterThan(layout.barRight);
        expect(layout.asideWidth).toBeGreaterThanOrEqual(360);
        expect(layout.asideWidth).toBeLessThanOrEqual(440);
        expect(layout.overflow).toBeLessThanOrEqual(0);

        // The panel follows the reader.
        await page.getByRole('button', { name: /Next page/i }).click();
        await expect(context).toHaveText(`Reading ${doc.title} · page 3`);
        await page.getByRole('button', { name: /Previous page/i }).click();
        await expect(context).toHaveText(`Reading ${doc.title} · page 2`);

        // "Explain this page" is asked about page 2 of this document and cites it.
        const response = asked(page);
        await panel.getByRole('button', { name: 'Explain this page' }).click();
        const body = JSON.parse((await response).request().postData());
        expect(body).toMatchObject({ question: 'Explain this page.', document: doc.id, page: 2, course: course.id });
        const cite = panel.getByRole('link', { name: `Open ${doc.title} at page 2` });
        await expect(cite).toBeVisible({ timeout: 75_000 });

        // Turn away, then the citation brings the page back - inside the reader, panel still open.
        await page.getByRole('button', { name: /Next page/i }).click();
        await expect(page.getByLabel('Page number')).toHaveValue('3');
        await cite.click();
        await expect(page.getByLabel('Page number')).toHaveValue('2');
        await expect(page).toHaveURL(new RegExp(`#/read/${doc.id}\\?page=2$`));
        await expect(panel).toBeVisible();

        // One chat per document, listed with the others.
        const chats = await api(page, 'GET', `chats/?document=${doc.id}`);
        const rows = Array.isArray(chats) ? chats : chats.results;
        expect(rows.map(r => r.title)).toEqual([`Reading: ${doc.title}`]);

        // Collapsed, and remembered after a reload.
        await page.getByTestId('reader-tutor-toggle').click();
        await expect(panel).toBeHidden();
        await page.reload();
        await expect(page.locator('canvas').first()).toBeVisible();
        await expect(page.getByTestId('reader-tutor-toggle')).toHaveAttribute('aria-expanded', 'false');
        await expect(panel).toBeHidden();
        await page.getByTestId('reader-tutor-toggle').click();
        await expect(panel).toBeVisible();
        // The earlier answer is still there: the same chat was reopened.
        await expect(panel.getByRole('link', { name: `Open ${doc.title} at page 2` })).toBeVisible();
    });

    test('phone: a floating button opens the tutor sheet; Escape closes it and a citation uncovers the page', async ({ page }, testInfo) => {
        test.skip(!isMobile(testInfo), 'the sheet is the phone layout');
        await page.goto(`/#/read/${doc.id}?page=2`);
        await expect(page.locator('canvas').first()).toBeVisible();
        const fab = page.getByRole('button', { name: 'Ask tutor' });
        await fab.click();
        const sheet = page.getByRole('dialog', { name: 'Read with the tutor' });
        await expect(sheet).toBeVisible();
        await expect(sheet.getByLabel('Your question')).toBeEnabled();

        const inSheet = () => page.evaluate(() => !!(document.activeElement && document.activeElement.closest('[role=dialog]')));
        await expect.poll(inSheet).toBe(true);
        for (let i = 0; i < 14; i += 1) await page.keyboard.press('Tab');
        expect(await inSheet()).toBe(true);
        const size = await page.evaluate(() => ({
            ratio: document.querySelector('[role=dialog]').getBoundingClientRect().height / window.innerHeight,
            overflow: document.scrollingElement.scrollWidth - window.innerWidth,
        }));
        expect(size.ratio).toBeGreaterThan(0.8);
        expect(size.ratio).toBeLessThan(0.9);
        expect(size.overflow).toBeLessThanOrEqual(0);
        await page.keyboard.press('Escape');
        await expect(sheet).toBeHidden();
        await expect(fab).toBeFocused();

        // The reader keeps working; the sheet follows it.
        await page.getByRole('button', { name: /Next page/i }).click();
        await expect(page.getByLabel('Page number')).toHaveValue('3');
        await fab.click();
        await expect(sheet.getByTestId('reader-tutor-context')).toHaveText(`Reading ${doc.title} · page 3`);
        const response = asked(page);
        await sheet.getByRole('button', { name: 'Explain this page' }).click();
        expect(JSON.parse((await response).request().postData())).toMatchObject({ document: doc.id, page: 3 });
        const cite = sheet.getByRole('link', { name: `Open ${doc.title} at page 3` });
        await expect(cite).toBeVisible({ timeout: 75_000 });

        await sheet.getByRole('button', { name: 'Close the tutor' }).click();
        await page.getByRole('button', { name: /Previous page/i }).click();
        await expect(page.getByLabel('Page number')).toHaveValue('2');
        await fab.click();
        await cite.click();
        await expect(sheet).toBeHidden();
        await expect(page.getByLabel('Page number')).toHaveValue('3');
        await expect(page).toHaveURL(new RegExp(`#/read/${doc.id}\\?page=3$`));
    });

    test('selected text can be asked about with one tap', async ({ page }) => {
        await page.goto(`/#/read/${doc.id}?page=1`);
        await expect(page.locator('canvas').first()).toBeVisible();
        await expect.poll(() => page.locator('.textLayer span').count(), { timeout: 20_000 }).toBeGreaterThan(0);
        const picked = await page.evaluate(() => {
            const span = [...document.querySelectorAll('.textLayer span')].find(s => s.textContent.includes('powerhouse'));
            const range = document.createRange();
            range.selectNodeContents(span);
            const selection = window.getSelection();
            selection.removeAllRanges();
            selection.addRange(range);
            return selection.toString().replace(/\s+/g, ' ').trim();
        });
        expect(picked).toContain('powerhouse');
        const chip = page.getByRole('button', { name: 'Ask the tutor' });
        await expect(chip).toBeVisible();
        // The chip sits near the selection and inside the screen.
        const box = await chip.boundingBox();
        const viewport = page.viewportSize();
        expect(box.x).toBeGreaterThanOrEqual(0);
        expect(box.x + box.width).toBeLessThanOrEqual(viewport.width);

        const response = asked(page);
        await chip.click();
        await expect(chip).toBeHidden();
        const body = JSON.parse((await response).request().postData());
        expect(body.question).toBe(`Explain this part of the page: "${picked}"`);
        expect(body).toMatchObject({ document: doc.id, page: 1 });
        await expect(page.getByText(`Explain this part of the page: "${picked}"`)).toBeVisible();
        await expect(page.locator('[data-testid=reader-tutor]:visible').getByRole('link', { name: new RegExp(`Open ${doc.title} at page 1`) }))
            .toBeVisible({ timeout: 75_000 });
    });
});
