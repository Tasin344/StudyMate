import { t } from '../lib/i18n';
// Extension slot: Infrastructure (monitoring).
// The app shell merges these exports (see ./index.js):
//   routes:      [{ path: 'segment', render: ({ seg, user, setUser }) => <Page/> }]  -> #/segment/...
//   nav:         [{ path: '#/segment', icon: 'bi-…', label: '…', group?: 'learn'|'practise'|'plan', hint?, order?, staffOnly?: bool }]
//                -> Study tools panel + More sheet (with a group) or the account menu (without); see components/navigation.js
//   headerItems: [Component]  rendered in the top bar (receives { user })
//   globals:     [Component]  rendered once inside the signed-in app (receives { user, setUser })
//   init():      optional, called once before the first render

export const routes = [];
export const nav = [];
export const headerItems = [];
export const globals = [];

// Browser error tracking.  /api/config/ (public, cached) says whether a
// frontend DSN is configured; only then is the Sentry SDK downloaded, as a
// separate chunk, so a deployment without Sentry pays nothing for it.  The
// server adds the DSN's ingest origin to the CSP connect-src.
export async function startErrorTracking({
    fetchConfig = () => fetch('/api/config/', { credentials: 'same-origin', headers: { Accept: 'application/json' } }),
    loadSdk = () => import('@sentry/browser'),
} = {}) {
    const res = await fetchConfig();
    if (!res.ok) return false;
    const cfg = await res.json();
    if (!cfg || !cfg.sentry_dsn) return false;
    const Sentry = await loadSdk();
    Sentry.init({
        dsn: cfg.sentry_dsn,
        environment: cfg.environment || undefined,
        release: cfg.release || undefined,
        sendDefaultPii: false,
        tracesSampleRate: 0,
    });
    window.__studymateSentry = { release: cfg.release, environment: cfg.environment };
    return true;
}

export function init() {
    if (typeof window === 'undefined' || typeof fetch !== 'function') return;
    // Monitoring must never break the app: failures are only logged.
    startErrorTracking().catch((err) => console.warn(t('nav.errorTrackingIsUnavailable'), err));
}
