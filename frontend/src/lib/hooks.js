import React, { useState, useEffect, useRef } from 'react';
import { API } from './api';

// ─── Hooks ─────────────────────────────────────────────────────────────────────
export function useAuth() {
    const [user, setUser] = useState(null);
    const [loading, setLoading] = useState(true);
    // Set while the profile check keeps failing for a reason other than "signed out".
    const [connectionError, setConnectionError] = useState(false);
    const [attempt, setAttempt] = useState(0);
    useEffect(() => {
        let mounted = true;
        let timer;
        API.get('/auth/profile/')
            .then(u => {
                if (!mounted) return;
                if (u) setUser(u); // null means 401: signed out
                setConnectionError(false);
                setLoading(false);
            })
            .catch(() => {
                // Rate limited, a server error or no network: that is not "signed out",
                // so keep the loading screen and try again with backoff.
                if (!mounted) return;
                setConnectionError(true);
                timer = setTimeout(() => setAttempt(a => a + 1), Math.min(30000, 2000 * 2 ** Math.min(attempt, 4)));
            });
        return () => { mounted = false; clearTimeout(timer); };
    }, [attempt]); // eslint-disable-line react-hooks/exhaustive-deps
    const retryConnection = () => setAttempt(a => a + 1);
    const login = async (username, password) => {
        const res = await API.post('/auth/login/', { username, password });
        if (res) { API.setToken(res.token); setUser(res.user); }
        return res;
    };
    const logout = async () => {
        try { await API.post('/auth/logout/'); }
        finally { API.clearToken(); setUser(null); window.location.hash = '#/login'; }
    };
    const register = async (data) => {
        const res = await API.post('/auth/register/', data);
        if (res) { API.setToken(res.token); setUser(res.user); }
        return res;
    };
    return { user, loading, connectionError, retryConnection, login, register, logout, setUser };
}

export function useHashRoute() {
    const [route, setRoute] = useState(window.location.hash || '#/');
    useEffect(() => {
        const handler = () => setRoute(window.location.hash || '#/');
        window.addEventListener('hashchange', handler);
        return () => window.removeEventListener('hashchange', handler);
    }, []);
    const navigate = (r) => { window.location.hash = r; };
    return { route, navigate };
}

// ─── PWA Install ───────────────────────────────────────────────────────────────
export let deferredInstallPrompt = null;

// Offer installing only to someone who keeps coming back (used on 3 different days), and
// after "Dismiss" not again for 30 days. The account menu keeps an "Install app" entry.
const VISIT_DAYS = 'sm_visit_days';
const INSTALL_DISMISSED = 'sm_install_dismissed';
const NUDGE_AFTER_DAYS = 3;
const QUIET_MS = 30 * 24 * 60 * 60 * 1000;

function readJSON(key, fallback) {
    try { return JSON.parse(window.localStorage.getItem(key)) || fallback; } catch { return fallback; }
}

/** Records today as a day the app was used; true when the install banner may show. */
export function installNudgeDue() {
    try {
        const today = new Date().toISOString().slice(0, 10);
        const days = readJSON(VISIT_DAYS, []);
        if (!days.includes(today)) { days.push(today); window.localStorage.setItem(VISIT_DAYS, JSON.stringify(days.slice(-10))); }
        const dismissed = Number(window.localStorage.getItem(INSTALL_DISMISSED)) || 0;
        return days.length >= NUDGE_AFTER_DAYS && Date.now() - dismissed > QUIET_MS;
    } catch { return false; }
}

export function rememberInstallDismissed() {
    try { window.localStorage.setItem(INSTALL_DISMISSED, String(Date.now())); } catch { /* private mode */ }
}

export function usePWAInstall() {
    const [installable, setInstallable] = useState(() => !!window.__deferredInstallPrompt);
    useEffect(() => {
        const handleBeforeInstall = (e) => {
            e.preventDefault();
            deferredInstallPrompt = e;
            window.__deferredInstallPrompt = e;
            setInstallable(true);
        };
        const handleInstalled = () => {
            deferredInstallPrompt = null;
            window.__deferredInstallPrompt = null;
            setInstallable(false);
        };
        window.addEventListener('beforeinstallprompt', handleBeforeInstall);
        window.addEventListener('appinstalled', handleInstalled);
        if ('serviceWorker' in navigator) {
            navigator.serviceWorker.register('/sw.js').catch(() => {});
        }
        return () => {
            window.removeEventListener('beforeinstallprompt', handleBeforeInstall);
            window.removeEventListener('appinstalled', handleInstalled);
        };
    }, []);
    return { installable, setInstallable };
}

export async function install() {
    const e = (typeof deferredInstallPrompt !== 'undefined' ? deferredInstallPrompt : null) || window.__deferredInstallPrompt;
    if (!e) return false;
    if (typeof deferredInstallPrompt !== 'undefined') deferredInstallPrompt = null;
    window.__deferredInstallPrompt = null;
    e.prompt();
    const result = await e.userChoice;
    return result.outcome === 'accepted';
}

window.install = install;

export function useMediaQuery(query) {
    const get = () => !!(window.matchMedia && window.matchMedia(query).matches);
    const [matches, setMatches] = useState(get);
    useEffect(() => {
        if (!window.matchMedia) return undefined;
        const mq = window.matchMedia(query);
        const onChange = () => setMatches(mq.matches);
        onChange();
        if (mq.addEventListener) mq.addEventListener('change', onChange); else mq.addListener(onChange);
        return () => { if (mq.removeEventListener) mq.removeEventListener('change', onChange); else mq.removeListener(onChange); };
    }, [query]);
    return matches;
}

// Polls documents that are still being processed until they settle.
export function useDocPolling(docs, setDocs) {
    const polls = useRef(0);
    useEffect(() => {
        const pending = docs.filter(d => d.status === 'pending' || d.status === 'processing');
        if (!pending.length || polls.current > 60) return undefined;
        const t = setTimeout(async () => {
            polls.current += 1;
            const updates = await Promise.all(pending.map(d => API.get(`/documents/${d.id}/status/`).catch(() => null)));
            setDocs(prev => prev.map(d => {
                const u = updates.find(x => x && String(x.id) === String(d.id));
                return u ? { ...d, ...u } : d;
            }));
        }, 2500);
        return () => clearTimeout(t);
    }, [docs]);
}
