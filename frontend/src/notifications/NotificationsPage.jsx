// #/notifications - the inbox, and #/notifications/preferences.
import React, { useCallback, useEffect, useState } from 'react';
import { EYEBROW, EmptyState, FilterChips, H1, ICON_BTN, Tabs, btn, ui } from '../components/ui';
import { API, listOf } from '../lib/api';
import { NotificationItem } from './Bell';
import { NotificationPreferences } from './Preferences';
import { CHANGED_EVENT, announceChange, notificationsApi, safeRoute } from './shared';
import { t } from '../lib/i18n';

const FILTERS = [
    { id: 'all', get label() { return t('common.all'); }, query: '' },
    { id: 'unread', get label() { return t('notificationsPage.unread'); }, query: '&unread=true' },
    { id: 'deadline', get label() { return t('common.deadlines'); }, query: '&kind=deadline' },
    { id: 'review', get label() { return t('common.review'); }, query: '&kind=review' },
    { id: 'weekly', get label() { return t('common.weekly'); }, query: '&kind=weekly' },
];

function Inbox() {
    const [filter, setFilter] = useState('all');
    const [items, setItems] = useState(null);
    const [next, setNext] = useState(null);
    const [loadingMore, setLoadingMore] = useState(false);
    const [error, setError] = useState('');

    const load = useCallback(async () => {
        setError('');
        try {
            const f = FILTERS.find((x) => x.id === filter) || FILTERS[0];
            const data = await notificationsApi.list(`?page_size=20${f.query}`);
            setItems(listOf(data));
            setNext(data && data.next ? data.next : null);
        } catch (e) {
            setError(e.message || t('notificationsPage.couldNotLoadNotifications'));
            setItems([]);
        }
    }, [filter]);

    useEffect(() => { setItems(null); load(); }, [load]);
    useEffect(() => {
        window.addEventListener(CHANGED_EVENT, load);
        return () => window.removeEventListener(CHANGED_EVENT, load);
    }, [load]);

    const loadMore = async () => {
        if (!next) return;
        setLoadingMore(true);
        try {
            // ``next`` is absolute; keep only the part below /api.
            const url = new URL(next, window.location.origin);
            const data = await API.get(url.pathname.replace(/^\/api(\/v1)?/, '') + url.search);
            setItems((list) => list.concat(listOf(data)));
            setNext(data && data.next ? data.next : null);
        } catch (e) {
            ui.toast(e.message || t('notificationsPage.couldNotLoadMore'), 'error');
        } finally {
            setLoadingMore(false);
        }
    };

    const markRead = async (n) => {
        setItems((list) => list.map((x) => (x.id === n.id ? { ...x, read: true } : x)));
        try { await notificationsApi.markRead(n.id); announceChange(); } catch (e) { load(); }
    };

    const open = (n) => {
        if (!n.read) markRead(n);
        window.location.hash = safeRoute(n.url);
    };

    const markAll = async () => {
        try {
            const res = await notificationsApi.markAllRead();
            setItems((list) => list.map((x) => ({ ...x, read: true })));
            announceChange();
            ui.toast(res && res.updated ? t('notificationsPage.markedAsRead', { count: res.updated }) : t('notificationsPage.everythingIsAlreadyRead'), 'success');
        } catch (e) {
            ui.toast(e.message || t('notificationsPage.couldNotMarkAsRead'), 'error');
        }
    };


    return (
        <div className="space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-3">
                <FilterChips options={FILTERS} value={filter} onChange={setFilter} />
                <button type="button" onClick={markAll} className={btn('ghost', 'sm')} disabled={!items || items.length === 0}>
                    <i className="bi bi-check2-all" aria-hidden="true" />{t('notificationsPage.markAllAsRead')}
                </button>
            </div>
            {error && <p role="alert" className="text-sm text-rose">{error}</p>}
            {items === null && <div className="space-y-2" aria-label={t('common.loading')}>{[0, 1, 2, 3].map((i) => <div key={i} className="h-20 rounded-2xl bg-white/5 animate-pulse" />)}</div>}
            {items && items.length === 0 && !error && (
                <EmptyState icon="bi-bell" title={filter === 'all' ? t('notificationsPage.noNotificationsYet') : t('notificationsPage.nothingHere')}
                            desc={filter === 'all' ? t('notificationsPage.deadlineRemindersReviewNudgesAnd') : t('notificationsPage.tryAnotherFilter')}
                            action={filter === 'all' ? <a href="#/notifications/preferences" className={btn('ghost')}><i className="bi bi-sliders" aria-hidden="true" />{t('notificationsPage.notificationPreferences')}</a> : null} />
            )}
            {items && items.length > 0 && (
                <ul className="glass rounded-3xl p-2 stagger divide-y divide-white/5">
                    {items.map((n, i) => (
                        <li key={n.id} style={{ '--i': i }} className="group flex items-center gap-1">
                            <div className="flex-1 min-w-0"><NotificationItem n={n} onOpen={open} /></div>
                            {!n.read && (
                                <button type="button" onClick={() => markRead(n)} aria-label={t('notificationsPage.markTitleAsRead', { title: n.title })} title={t('notificationsPage.markAsRead')}
                                        className={`${ICON_BTN} hover-reveal mr-2`}>
                                    <i className="bi bi-check2" aria-hidden="true" />
                                </button>
                            )}
                        </li>
                    ))}
                </ul>
            )}
            {next && (
                <div className="text-center">
                    <button type="button" onClick={loadMore} disabled={loadingMore} className={btn('ghost', 'sm')}>
                        {loadingMore && <span className="spinner" aria-hidden="true" />}{t('notificationsPage.loadMore')}
                    </button>
                </div>
            )}
        </div>
    );
}

export function NotificationsPage({ seg }) {
    const tab = seg && seg[1] === 'preferences' ? 'preferences' : 'inbox';
    const setTab = (id) => { window.location.hash = id === 'preferences' ? '#/notifications/preferences' : '#/notifications'; };
    return (
        <div className="page-enter max-w-3xl space-y-6">
            <header>
                <p className={EYEBROW}>{t('common.notifications')}</p>
                <h1 className={H1}>{t('notificationsPage.stayOnTrack')}</h1>
                <p className="text-ink-muted mt-2">{t('notificationsPage.deadlineRemindersReviewNudgesAnd2')}</p>
            </header>
            <Tabs label={t('common.notifications')} value={tab} onChange={setTab}
                  tabs={[{ id: 'inbox', icon: 'bi-inbox', label: t('notificationsPage.inbox') }, { id: 'preferences', icon: 'bi-sliders', label: t('common.preferences') }]} />
            <div role="tabpanel" aria-label={tab === 'inbox' ? t('notificationsPage.inbox') : t('common.preferences')}>
                {tab === 'inbox' ? <Inbox /> : <NotificationPreferences />}
            </div>
        </div>
    );
}
