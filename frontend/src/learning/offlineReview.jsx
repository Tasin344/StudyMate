// Offline flashcard review.
// While online, the review page keeps each deck's due cards on this device. Offline,
// ratings are queued (each with its own client_review_id) and replayed through
// POST /api/decks/sync-reviews/ when the connection returns; the server applies
// every id at most once, so a retried sync never double-counts a review.
import React, { useEffect, useState } from 'react';
import { API } from '../lib/api';
import { t } from '../lib/i18n';

const PREFIX = 'sm.learning.review.v1';
const MAX_AGE_MS = 7 * 24 * 60 * 60 * 1000; // cached due cards older than this are dropped
const MAX_QUEUE = 1000;
const SYNC_BATCH = 100;

let userId = null;
let syncing = null;
const listeners = new Set();

/** Scope the device cache to the signed-in user (set by <OfflineReviewSync>). */
export function setOfflineUser(id) { userId = id ? String(id) : null; }

const keyFor = (name) => (userId ? `${PREFIX}.${name}.${userId}` : null);

function read(name, fallback) {
    const key = keyFor(name);
    if (!key) return fallback;
    try { const raw = window.localStorage.getItem(key); return raw ? JSON.parse(raw) : fallback; }
    catch { return fallback; }
}

function write(name, value) {
    const key = keyFor(name);
    if (!key) return;
    try { window.localStorage.setItem(key, JSON.stringify(value)); }
    catch { /* storage full or disabled: offline review just has less to work with */ }
}

function notify() { listeners.forEach((fn) => { try { fn(); } catch { /* listener errors stay local */ } }); }

/** True when a failed request means "no connection" rather than an error response. */
export function isNetworkError(e) {
    return (typeof navigator !== 'undefined' && navigator.onLine === false) || e instanceof TypeError;
}

export function newReviewId() {
    if (window.crypto && typeof window.crypto.randomUUID === 'function') return window.crypto.randomUUID();
    return `r-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 12)}`;
}

// ── due-card cache ──────────────────────────────────────────────────────────
export function cacheDecks(decks) { write('decks', { savedAt: Date.now(), decks }); }

export function cacheDueCards(deckId, cards) {
    const all = read('cards', {});
    all[deckId] = { savedAt: Date.now(), cards };
    write('cards', all);
}

function freshCards() {
    const all = read('cards', {});
    const now = Date.now();
    const queued = new Set(queuedReviews().map((r) => r.card));
    const out = {};
    Object.entries(all).forEach(([deckId, entry]) => {
        if (entry && now - entry.savedAt < MAX_AGE_MS) out[deckId] = (entry.cards || []).filter((c) => !queued.has(c.id));
    });
    return out;
}

/** The cached decks, with due counts from the cards still waiting on this device. */
export function cachedDecks() {
    const saved = read('decks', null);
    if (!saved || Date.now() - saved.savedAt > MAX_AGE_MS) return null;
    const cards = freshCards();
    return (saved.decks || []).map((d) => ({ ...d, due_count: (cards[d.id] || []).length }));
}

export function cachedDueCards(deckId) { return freshCards()[deckId] || []; }

/** Drop a reviewed card from the cache so it is not shown again offline. */
export function forgetCard(deckId, cardId) {
    const all = read('cards', {});
    if (!all[deckId]) return;
    all[deckId] = { ...all[deckId], cards: (all[deckId].cards || []).filter((c) => c.id !== cardId) };
    write('cards', all);
}

// ── review queue ────────────────────────────────────────────────────────────
export function queuedReviews() { return read('queue', []); }

export function enqueueReview({ clientReviewId, deck, card, quality, reviewedAt }) {
    const queue = queuedReviews();
    if (queue.length >= MAX_QUEUE) return false;
    queue.push({ client_review_id: clientReviewId, deck, card, quality, reviewed_at: reviewedAt });
    write('queue', queue);
    notify();
    return true;
}

/** Send the queued reviews; entries the server answered for leave the queue. */
export function syncReviews() {
    if (syncing) return syncing;
    if (!userId || !queuedReviews().length) return Promise.resolve({ applied: 0, duplicates: 0, dropped: 0 });
    syncing = (async () => {
        const totals = { applied: 0, duplicates: 0, dropped: 0 };
        try {
            for (let guard = 0; guard < 50; guard++) {
                const batch = queuedReviews().slice(0, SYNC_BATCH);
                if (!batch.length) break;
                const res = await API.post('/decks/sync-reviews/', {
                    reviews: batch.map(({ client_review_id, card, quality, reviewed_at }) => ({ client_review_id, card, quality, reviewed_at })),
                });
                if (!res) break; // signed out
                const answered = new Set((res.results || []).map((r) => r.client_review_id));
                (res.results || []).forEach((r) => { if (r.status === 'not_found' || r.status === 'invalid') totals.dropped += 1; });
                totals.applied += res.applied || 0;
                totals.duplicates += res.duplicates || 0;
                write('queue', queuedReviews().filter((r) => !answered.has(r.client_review_id)));
                notify();
                if (!answered.size) break;
            }
            return totals;
        } finally { syncing = null; notify(); }
    })();
    notify();
    return syncing;
}

export const isSyncing = () => !!syncing;

export function subscribe(fn) {
    listeners.add(fn);
    return () => listeners.delete(fn);
}

// ── hooks / components ──────────────────────────────────────────────────────
export function useOnline() {
    const [online, setOnline] = useState(() => navigator.onLine !== false);
    useEffect(() => {
        const up = () => setOnline(true);
        const down = () => setOnline(false);
        window.addEventListener('online', up);
        window.addEventListener('offline', down);
        return () => { window.removeEventListener('online', up); window.removeEventListener('offline', down); };
    }, []);
    return online;
}

export function useReviewQueue() {
    const snapshot = () => ({ queued: queuedReviews().length, syncing: isSyncing() });
    const [state, setState] = useState(snapshot);
    useEffect(() => {
        const update = () => setState(snapshot());
        update();
        const onStorage = (e) => { if (e.key && e.key.startsWith(PREFIX)) update(); };
        window.addEventListener('storage', onStorage);
        const off = subscribe(update);
        return () => { off(); window.removeEventListener('storage', onStorage); };
    }, []);
    return state;
}

/** Shown on the review page: offline state and reviews waiting to sync. */
export function OfflineChip() {
    const online = useOnline();
    const { queued, syncing: busy } = useReviewQueue();
    if (online && !queued) return null;
    const label = !online
        ? (queued ? t('offlineReview.offlineToSync', { count: queued }) : t('offlineReview.offline'))
        : busy ? t('offlineReview.syncingQueued', { queued }) : t('offlineReview.waitingToSync', { count: queued });
    return (
        <span role="status" className={`inline-flex items-center gap-1.5 rounded-full border px-3 py-1 text-xs font-medium whitespace-nowrap fade-in ${online ? 'border-violet/30 bg-violet/10 text-violet' : 'border-accent/30 bg-accent/10 text-accent'}`}>
            <i className={`bi ${online ? 'bi-arrow-repeat' : 'bi-wifi-off'}`} aria-hidden="true" />{label}
        </span>
    );
}

/** Mounted once in the signed-in app: scopes the cache and syncs when back online. */
export function OfflineReviewSync({ user, notifySynced }) {
    setOfflineUser(user && user.id);
    useEffect(() => {
        if (!user) return undefined;
        let alive = true;
        const run = () => {
            if (navigator.onLine === false) return;
            syncReviews().then((t) => { if (alive && t.applied && notifySynced) notifySynced(t.applied); }).catch(() => { /* retried on the next online event */ });
        };
        run();
        window.addEventListener('online', run);
        return () => { alive = false; window.removeEventListener('online', run); };
    }, [user && user.id]);
    return null;
}
