// Playwright end-to-end + accessibility suite (docs/qa/README.md).
//
// The suite runs against a Django server that is already up, migrated and
// seeded (`manage.py seed_e2e`): CI starts it in the `e2e` job, locally see
// docs/qa/README.md.  It never starts or stops a server itself.
//
//   E2E_BASE_URL       server under test (CI: http://127.0.0.1:8000)
//   E2E_PASSWORD       password of the seeded e2e_* accounts (required)
//   PW_CHROMIUM_PATH   use a system Chromium instead of Playwright's download
import { defineConfig, devices } from '@playwright/test';

const baseURL = process.env.E2E_BASE_URL || 'http://127.0.0.1:8020';
const launchOptions = { executablePath: process.env.PW_CHROMIUM_PATH || undefined };

export default defineConfig({
    testDir: './e2e',
    outputDir: './test-results',
    timeout: 60_000,
    expect: { timeout: 15_000 },
    fullyParallel: true,
    forbidOnly: !!process.env.CI,
    retries: process.env.CI ? 1 : 0,
    workers: process.env.CI ? 2 : 4,
    reporter: process.env.CI
        ? [['list'], ['html', { open: 'never', outputFolder: 'playwright-report' }]]
        : [['list']],
    use: {
        baseURL,
        launchOptions,
        trace: 'retain-on-failure',
        screenshot: 'only-on-failure',
        // The same reduced-motion users get: page/stagger animations are off,
        // so nothing has to wait for them.
        reducedMotion: 'reduce',
        locale: 'en-US',
    },
    projects: [
        // Signs the seeded accounts in once and stores their sessions.
        { name: 'setup', testMatch: /global\.setup\.js/ },
        {
            name: 'desktop',
            dependencies: ['setup'],
            testIgnore: /global\.setup\.js|mobile\.spec\.js/,
            use: { ...devices['Desktop Chrome'], viewport: { width: 1366, height: 900 }, launchOptions },
        },
        {
            name: 'mobile',
            dependencies: ['setup'],
            testIgnore: /global\.setup\.js/,
            use: {
                browserName: 'chromium',
                userAgent: devices['Pixel 7'].userAgent,
                viewport: { width: 390, height: 844 },
                deviceScaleFactor: 3,
                isMobile: true,
                hasTouch: true,
                launchOptions,
            },
        },
    ],
});
