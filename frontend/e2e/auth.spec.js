// 1. Accounts: register, sign out, sign back in, password reset, public legal
// pages and the language switch on the sign-in screen.
import fs from 'node:fs';
import { desktopOnly, expect, isMobile, signOut, test, uniqueSlug } from './fixtures.js';

const BN = JSON.parse(fs.readFileSync(new URL('../src/locales/bn.json', import.meta.url), 'utf8'));
const NEUTRAL_RESET = /If an account matches what you entered/;

test.describe('register and sign in', () => {
    test('a new account registers, signs out and signs back in', async ({ page }, testInfo) => {
        const username = uniqueSlug('reg', testInfo);
        const password = `Pw-${username}-9x!`;
        await page.goto('/#/register');
        await expect(page.getByRole('heading', { level: 1, name: 'Create account' })).toBeVisible();

        await page.getByLabel('Username', { exact: true }).fill(username);
        await page.getByLabel('Full name').fill('Journey Tester');
        await page.getByLabel('Email').fill(`${username}@e2e.studymate.test`);
        await page.getByLabel('Password', { exact: true }).fill('12345');
        await page.getByLabel('Confirm password').fill('12345');

        // The terms checkbox is required: the button stays disabled until it is ticked.
        const create = page.getByRole('button', { name: 'Create account' });
        await expect(create).toBeDisabled();
        await page.getByLabel(/I accept the Terms of Service/).check();
        await expect(create).toBeEnabled();

        // A weak password is rejected with the validator's message.
        await create.click();
        await expect(page.getByText(/too short/i)).toBeVisible();
        await expect(page).toHaveURL(/#\/register$/);

        await page.getByLabel('Password', { exact: true }).fill(password);
        await page.getByLabel('Confirm password').fill(password);
        await create.click();
        // Registered and signed in: the app leaves #/register for the dashboard.
        await expect(page).toHaveURL(/#\/$/);
        await expect(page.getByRole('heading', { level: 1 }).first()).toBeVisible();
        await expect(page.getByText('Page not found')).toHaveCount(0);

        await signOut(page, testInfo);
        await expect(page.getByRole('heading', { level: 1, name: 'Welcome back' })).toBeVisible();

        // A wrong password is refused, the right one signs in.
        await page.getByLabel('Username or email').fill(username);
        await page.getByLabel('Password', { exact: true }).fill(`${password}-wrong`);
        await page.getByRole('button', { name: 'Sign in' }).click();
        await expect(page.getByText(/invalid|incorrect/i).first()).toBeVisible();
        await page.getByLabel('Password', { exact: true }).fill(password);
        await page.getByRole('button', { name: 'Sign in' }).click();
        await expect(page.getByRole('heading', { level: 1, name: 'Welcome back' })).toHaveCount(0);
        await expect(page.getByRole('heading', { level: 1 }).first()).toBeVisible();
        await expect(page.getByText('Page not found')).toHaveCount(0);
        if (isMobile(testInfo)) {
            await expect(page.locator('nav.bottom-nav')).toBeVisible();
        } else {
            await expect(page.getByRole('button', { name: 'Account menu' })).toBeVisible();
        }
    });
});

test.describe('signed-out pages', () => {
    desktopOnly();

    test('forgot password answers an unknown address with the same neutral message', async ({ page }) => {
        const messages = [];
        await page.goto('/#/forgot');
        await expect(page.getByRole('heading', { level: 1, name: 'Forgot your password?' })).toBeVisible();
        for (const address of ['e2e_friend@e2e.studymate.test', `nobody-${Date.now()}@nowhere.test`]) {
            if (messages.length) await page.getByRole('button', { name: 'Try again' }).click();
            await page.getByLabel('Username or email').fill(address);
            await page.getByRole('button', { name: 'Email me a reset link' }).click();
            const status = page.getByRole('status').filter({ hasText: NEUTRAL_RESET });
            await expect(status).toBeVisible();
            messages.push(await status.innerText());
        }
        expect(messages[1]).toBe(messages[0]);
    });

    for (const [hash, title] of [['#/privacy', /Privacy/], ['#/terms', /Terms/]]) {
        test(`${hash} is public`, async ({ page }) => {
            await page.goto(`/${hash}`);
            await expect(page.getByRole('heading', { level: 1, name: title })).toBeVisible();
            await expect(page).toHaveURL(new RegExp(`${hash}$`));
            await expect(page.getByRole('button', { name: 'Sign in' })).toHaveCount(0);
        });
    }

    test('the sign-in screen switches to Bangla and back', async ({ page }) => {
        await page.goto('/#/login');
        await expect(page.getByRole('heading', { level: 1, name: 'Welcome back' })).toBeVisible();
        await page.getByRole('button', { name: 'বাংলা' }).click();
        await expect(page.locator('html')).toHaveAttribute('lang', 'bn');
        await expect(page.getByRole('heading', { level: 1, name: BN.auth.welcomeBack })).toBeVisible();
        await expect(page.getByRole('button', { name: BN.common.signIn, exact: true })).toBeVisible();

        await page.getByRole('button', { name: 'English' }).click();
        await expect(page.locator('html')).toHaveAttribute('lang', 'en');
        await expect(page.getByRole('heading', { level: 1, name: 'Welcome back' })).toBeVisible();
    });
});
