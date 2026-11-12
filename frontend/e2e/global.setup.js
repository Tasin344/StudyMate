// Signs the seeded accounts in through the API once and stores the sessions
// for the other projects (frontend/e2e/.auth/, gitignored).
import { test as setup, expect } from '@playwright/test';
import { PASSWORD, STATE, USERS } from './fixtures.js';

for (const [key, username] of Object.entries(USERS)) {
    setup(`sign in ${username}`, async ({ request }) => {
        expect(PASSWORD, 'set E2E_PASSWORD to the password used by `manage.py seed_e2e`').not.toBe('');
        await request.get('/');
        const { cookies } = await request.storageState();
        const csrf = (cookies.find(c => c.name === 'csrftoken') || {}).value || '';
        const res = await request.post('/api/auth/login/', {
            data: { username, password: PASSWORD },
            headers: { 'X-CSRFToken': csrf },
        });
        expect(res.status(), `sign in as ${username}: ${await res.text()}`).toBe(200);
        await request.storageState({ path: STATE[key] });
    });
}
