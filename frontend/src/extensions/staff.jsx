// Extension slot: Staff console (admin) + Help & feedback.
// The app shell merges these exports (see ./index.js):
//   routes:      [{ path: 'segment', render: ({ seg, user, setUser }) => <Page/> }]  -> #/segment/...
//   nav:         [{ path: '#/segment', icon: 'bi-…', label: '…', group?: 'learn'|'practise'|'plan', hint?, order?, staffOnly?: bool, studentOnly?: bool }]
//                -> Study tools panel + More sheet (with a group) or the account menu (without); see components/navigation.js
//   headerItems: [Component]  rendered in the top bar (receives { user })
//   globals:     [Component]  rendered once inside the signed-in app (receives { user, setUser })
//   init():      optional, called once before the first render
import React, { Suspense, lazy } from 'react';
import { LoadingSkeleton } from '../components/ui';
import { SupportPage, rememberRoute } from '../staff/SupportPage';
import { t } from '../lib/i18n';

// Students never download the console code: it is a separate chunk.
const AdminConsolePage = lazy(() => import('../staff/AdminConsole').then(m => ({ default: m.AdminConsolePage })));

export const routes = [
    { path: 'support', render: () => <SupportPage /> },
    {
        path: 'admin',
        staffOnly: true,
        render: ({ seg, user }) => (
            <Suspense fallback={<LoadingSkeleton />}><AdminConsolePage seg={seg} user={user} /></Suspense>
        ),
    },
];

export const nav = [
    // Staff answer support messages in the console rather than sending them.
    { path: '#/support', icon: 'bi-life-preserver', get label() { return t('common.helpFeedback'); }, studentOnly: true },
];

export const headerItems = [];
export const globals = [];

export function init() {
    // Remember where the user was, so a support ticket can say which page it is about.
    rememberRoute(window.location.hash);
    window.addEventListener('hashchange', (e) => {
        const old = (e.oldURL || '').split('#')[1];
        if (old) rememberRoute('#' + old);
    });
}
