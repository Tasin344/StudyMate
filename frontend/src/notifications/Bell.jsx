// Header bell: unread badge (polled every 60 s while the tab is visible and
// on focus) and a dropdown panel with the latest notifications.
import React, { useCallback, useEffect, useRef, useState } from 'react';
import { listOf } from '../lib/api';
import { CHANGED_EVENT, announceChange, kindMeta, notificationsApi, relTime, safeRoute } from './shared';
import { fmtNum, locale, t } from '../lib/i18n';

const POLL_MS = 60000;
const TZ_SYNC_KEY = 'studymate-notifications-tz';

// Keep the server's timezone in step with this device (once per session),
// unless the user picked one by hand.
async function syncTimezone() {
    try {
        if (window.sessionStorage.getItem(TZ_SYNC_KEY)) return;
        const tz = Intl.DateTimeFormat().resolvedOptions().timeZone;
        if (!tz) return;
        const prefs = await notificationsApi.preferences();
        if (prefs && prefs.timezone_auto && prefs.timezone !== tz) await notificationsApi.savePreferences({ timezone: tz });
        window.sessionStorage.setItem(TZ_SYNC_KEY, '1');
    } catch (e) { /* retried on the next page load */ }
}

export function NotificationItem({ n, onOpen, compact = false }) {
    const meta = kindMeta(n.kind);
    return (
        <button type="button" onClick={() => onOpen(n)}
                className={`w-full text-left flex items-start gap-3 rounded-xl transition hover:bg-white/5 focus-visible:bg-white/5 ${compact ? 'px-3 py-2.5' : 'p-3'}`}>
            <span className={`w-9 h-9 shrink-0 rounded-xl flex items-center justify-center ${meta.tone}`} aria-hidden="true">
                <i className={`bi ${meta.icon}`} />
            </span>
            <span className="min-w-0 flex-1">
                <span className={`block text-sm leading-snug ${n.read ? 'text-ink-muted' : 'font-semibold text-ink'}`}>
                    {!n.read && <span className="sr-only">{t('bell.unread')} </span>}{n.title}
                </span>
                {n.body && <span className="block text-xs text-ink-muted mt-0.5 line-clamp-2">{n.body}</span>}
                <span className="block text-[11px] text-ink-muted mt-1">
                    <time dateTime={n.created_at} title={new Date(n.created_at).toLocaleString(locale())}>{relTime(n.created_at)}</time>
                </span>
            </span>
            {!n.read && <span className="mt-1.5 w-2 h-2 shrink-0 rounded-full bg-accent" aria-hidden="true" />}
        </button>
    );
}

export function NotificationBell() {
    const [count, setCount] = useState(0);
    const [open, setOpen] = useState(false);
    const [items, setItems] = useState(null);
    const [error, setError] = useState(false);
    const wrapRef = useRef(null);
    const buttonRef = useRef(null);

    const refreshCount = useCallback(async () => {
        try {
            const data = await notificationsApi.unreadCount();
            if (data) setCount(data.count || 0);
        } catch (e) { /* keep the last known count */ }
    }, []);

    const loadItems = useCallback(async () => {
        setError(false);
        try {
            setItems(listOf(await notificationsApi.list('?page_size=8')));
        } catch (e) {
            setError(true);
            setItems([]);
        }
    }, []);

    useEffect(() => {
        let timer = null;
        const stop = () => { if (timer) clearInterval(timer); timer = null; };
        const start = () => { stop(); timer = setInterval(refreshCount, POLL_MS); };
        const onVisibility = () => {
            if (document.visibilityState === 'visible') { refreshCount(); start(); } else stop();
        };
        refreshCount();
        if (document.visibilityState === 'visible') start();
        syncTimezone();
        document.addEventListener('visibilitychange', onVisibility);
        window.addEventListener('focus', refreshCount);
        window.addEventListener(CHANGED_EVENT, refreshCount);
        return () => {
            stop();
            document.removeEventListener('visibilitychange', onVisibility);
            window.removeEventListener('focus', refreshCount);
            window.removeEventListener(CHANGED_EVENT, refreshCount);
        };
    }, [refreshCount]);

    useEffect(() => {
        if (!open) return undefined;
        loadItems();
        const onDown = (e) => { if (wrapRef.current && !wrapRef.current.contains(e.target)) setOpen(false); };
        const onKey = (e) => {
            if (e.key === 'Escape') { setOpen(false); if (buttonRef.current) buttonRef.current.focus(); }
        };
        const onRoute = () => setOpen(false);
        document.addEventListener('mousedown', onDown);
        document.addEventListener('keydown', onKey);
        window.addEventListener('hashchange', onRoute);
        return () => {
            document.removeEventListener('mousedown', onDown);
            document.removeEventListener('keydown', onKey);
            window.removeEventListener('hashchange', onRoute);
        };
    }, [open, loadItems]);

    const openItem = async (n) => {
        setOpen(false);
        if (!n.read) {
            setCount((c) => Math.max(0, c - 1));
            notificationsApi.markRead(n.id).then(announceChange).catch(() => {});
        }
        window.location.hash = safeRoute(n.url);
    };

    const markAll = async () => {
        try {
            await notificationsApi.markAllRead();
            setCount(0);
            setItems((list) => (list || []).map((n) => ({ ...n, read: true })));
            announceChange();
        } catch (e) { /* the button stays available */ }
    };

    const badge = count > 9 ? `${fmtNum(9)}+` : fmtNum(count);
    return (
        <div className="relative" ref={wrapRef}>
            <button ref={buttonRef} type="button" onClick={() => setOpen((o) => !o)} aria-haspopup="dialog" aria-expanded={open}
                    aria-label={count ? t('bell.notificationsCountUnread', { count }) : t('common.notifications')}
                    className="relative w-9 h-9 rounded-lg flex items-center justify-center text-ink-muted hover:text-ink hover:bg-white/5 transition">
                <i className={`bi ${count ? 'bi-bell-fill text-ink' : 'bi-bell'}`} />
            </button>
            {/* Outside the button: "9+" is not part of its name ("Notifications, 12 unread").
                A darker rose than the brand one: white 10px text needs 4.5:1 (the brand rose gives 3.7). */}
            {count > 0 && (
                <span aria-hidden="true" className="pop-in pointer-events-none absolute -top-0.5 -right-0.5 min-w-[18px] h-[18px] px-1 rounded-full bg-[#be123c] text-white text-[10px] font-bold leading-[18px] text-center">{badge}</span>
            )}
            {open && (
                <div role="dialog" aria-label={t('common.notifications')}
                     className="zoom-in origin-top-right fixed left-3 right-3 top-16 sm:absolute sm:left-auto sm:right-0 sm:top-full sm:mt-2 sm:w-96 menu-surface rounded-2xl shadow-2xl z-[60] overflow-hidden">
                    <div className="flex items-center justify-between gap-3 px-4 py-3 border-b border-white/5">
                        <p className="font-display text-lg font-semibold">{t('common.notifications')}</p>
                        {count > 0 && (
                            <button type="button" onClick={markAll} className="text-xs font-medium text-accent hover:underline underline-offset-2">{t('bell.markAllRead')}</button>
                        )}
                    </div>
                    <div className="max-h-[60vh] overflow-y-auto p-1.5">
                        {items === null && (
                            <div className="space-y-2 p-2" aria-label={t('common.loading')}>
                                {[0, 1, 2].map((i) => <div key={i} className="h-12 rounded-xl bg-white/5 animate-pulse" />)}
                            </div>
                        )}
                        {items && items.length === 0 && (
                            <div className="text-center px-4 py-10">
                                <i className={`bi ${error ? 'bi-wifi-off' : 'bi-check2-circle'} text-2xl text-ink-muted`} aria-hidden="true" />
                                <p className="text-sm font-medium mt-2">{error ? t('bell.couldNotLoadNotifications') : t('bell.youReAllCaughtUp')}</p>
                                <p className="text-xs text-ink-muted mt-1">{error ? t('bell.checkYourConnectionAndTry') : t('bell.remindersAndNudgesWillShow')}</p>
                            </div>
                        )}
                        {items && items.map((n) => <NotificationItem key={n.id} n={n} onOpen={openItem} compact />)}
                    </div>
                    <div className="flex items-center justify-between gap-2 px-4 py-2.5 border-t border-white/5 text-sm">
                        <a href="#/notifications" onClick={() => setOpen(false)} className="font-medium text-accent hover:underline underline-offset-2">{t('bell.viewAll')}</a>
                        <a href="#/notifications/preferences" onClick={() => setOpen(false)} className="inline-flex items-center gap-1.5 text-ink-muted hover:text-ink">
                            <i className="bi bi-sliders" aria-hidden="true" />{t('common.preferences')}
                        </a>
                    </div>
                </div>
            )}
        </div>
    );
}
