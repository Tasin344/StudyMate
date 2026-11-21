// Extension slot: Notifications.
// The app shell merges these exports (see ./index.js):
//   routes:      [{ path: 'segment', render: ({ seg, user, setUser }) => <Page/> }]  -> #/segment/...
//   nav:         [{ path: '#/segment', icon: 'bi-…', label: '…', group?: 'learn'|'practise'|'plan', hint?, order?, staffOnly?: bool }]
//                -> Study tools panel + More sheet (with a group) or the account menu (without); see components/navigation.js
//   headerItems: [Component]  rendered in the top bar (receives { user })
//   globals:     [Component]  rendered once inside the signed-in app (receives { user, setUser })
//   init():      optional, called once before the first render
import React from 'react';
import { NotificationBell } from '../notifications/Bell';
import { NotificationsPage } from '../notifications/NotificationsPage';
import { UnsubscribePage } from '../notifications/Unsubscribe';
import { t } from '../lib/i18n';

export const routes = [
    { path: 'notifications', render: ({ seg }) => <NotificationsPage seg={seg} /> },
    {
        path: 'unsubscribe',
        public: true,
        render: ({ seg, user }) => <UnsubscribePage key={seg.join('/')} token={seg.slice(1).join('/')} user={user} />,
    },
];
export const nav = [{ path: '#/notifications', icon: 'bi-bell', get label() { return t('common.notifications'); } }];
export const headerItems = [NotificationBell];
export const globals = [];

// lib/api.js sends every 401 to #/login, and a signed-out visitor's first
// request (the auth probe) answers 401.  An unsubscribe link from an email
// must stay put, so that one redirect right after loading is undone (the
// same guard the account pages use for their public links).
export function init() {
    const initial = window.location.hash;
    if (initial.replace(/^#\/?/, '').split(/[/?]/)[0] !== 'unsubscribe') return;
    const loadedAt = Date.now();
    const onChange = () => {
        window.removeEventListener('hashchange', onChange);
        if (window.location.hash === '#/login' && Date.now() - loadedAt < 15000) {
            window.history.replaceState(null, '', initial);
            window.dispatchEvent(new HashChangeEvent('hashchange'));
        }
    };
    window.addEventListener('hashchange', onChange);
}
