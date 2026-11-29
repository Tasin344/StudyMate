// Extension slot: Account lifecycle, privacy, onboarding.
// The app shell merges these exports (see ./index.js):
//   routes:      [{ path: 'segment', render: ({ seg, user, setUser, login }) => <Page/>, public?: true }]  -> #/segment/...
//   nav:         [{ path: '#/segment', icon: 'bi-…', label: '…', group?: 'learn'|'practise'|'plan', hint?, order?, staffOnly?: bool }]
//                -> Study tools panel + More sheet (with a group) or the account menu (without); see components/navigation.js
//   headerItems: [Component]  rendered in the top bar (receives { user })
//   globals:     [Component]  rendered once inside the signed-in app (receives { user, setUser })
//   init():      optional, called once before the first render
import React from 'react';
import { PrivacyPage, TermsPage } from '../account/Legal';
import { HowWeMeasuredPage } from '../pages/HowWeMeasured';
import { ForgotPasswordPage, ResetPasswordPage } from '../account/PasswordReset';
import { SettingsPage } from '../account/Settings';
import { VerifyEmailBanner, VerifyEmailPage } from '../account/VerifyEmail';
import { t } from '../lib/i18n';

export const routes = [
    { path: 'forgot', public: true, render: ({ user }) => <ForgotPasswordPage user={user} /> },
    { path: 'reset', public: true, render: ({ seg, user, setUser, login }) => <ResetPasswordPage key={seg.join('/')} seg={seg} user={user} setUser={setUser} login={login} /> },
    { path: 'verify', public: true, render: ({ seg, user, setUser }) => <VerifyEmailPage key={seg.join('/')} seg={seg} user={user} setUser={setUser} /> },
    { path: 'privacy', public: true, render: ({ user }) => <PrivacyPage user={user} /> },
    { path: 'terms', public: true, render: ({ user }) => <TermsPage user={user} /> },
    // The technical numbers behind the landing page's "Measured, not promised" (linked from it).
    { path: 'how-we-measured', public: true, render: ({ user }) => <HowWeMeasuredPage user={user} /> },
    { path: 'settings', render: ({ user, setUser }) => <SettingsPage user={user} setUser={setUser} /> },
];
export const nav = [{ path: '#/settings', icon: 'bi-gear', get label() { return t('common.settings'); } }];
export const headerItems = [];
export const globals = [VerifyEmailBanner];

// ``register`` is a core signed-out screen (App.jsx), linked from outside the app too.
// '' = the bare address: the landing page for a signed-out visitor.
const PUBLIC_PATHS = routes.filter(r => r.public).map(r => r.path).concat('register', '');

// lib/api.js answers every 401 by sending the app to #/login, and the first
// thing the app does for a signed-out visitor is an auth probe that answers
// 401.  Without this, a deep link to a public page - above all the reset and
// verification links in emails - would bounce to the sign-in page.  The
// guard only undoes that one redirect, right after the page has loaded.
export function init() {
    const initial = window.location.hash;
    const first = initial.replace(/^#\/?/, '').split(/[/?]/)[0];
    if (!PUBLIC_PATHS.includes(first)) return;
    const loadedAt = Date.now();
    const onChange = () => {
        window.removeEventListener('hashchange', onChange);
        if (window.location.hash === '#/login' && Date.now() - loadedAt < 15000) {
            window.history.replaceState(null, '', initial || '#/');
            window.dispatchEvent(new HashChangeEvent('hashchange'));
        }
    };
    window.addEventListener('hashchange', onChange);
}
