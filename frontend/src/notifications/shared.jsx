// Shared bits of the notifications UI: kind metadata, relative times, the
// switch control and the small API wrapper.
import React from 'react';
import { API } from '../lib/api';

// Full class strings (Tailwind cannot see built names).
export const KIND_META = {
    deadline: { icon: 'bi-alarm', label: 'Deadline', tone: 'bg-accent/15 text-accent' },
    review: { icon: 'bi-layers', label: 'Review', tone: 'bg-violet/15 text-violet' },
    weekly: { icon: 'bi-graph-up-arrow', label: 'Weekly', tone: 'bg-emerald/15 text-emerald' },
    support: { icon: 'bi-life-preserver', label: 'Support', tone: 'bg-white/10 text-ink' },
    system: { icon: 'bi-bell', label: 'StudyMate', tone: 'bg-white/10 text-ink' },
};
export const kindMeta = (kind) => KIND_META[kind] || KIND_META.system;

export function relTime(iso, now = Date.now()) {
    const then = new Date(iso).getTime();
    if (Number.isNaN(then)) return '';
    const s = Math.max(0, Math.round((now - then) / 1000));
    if (s < 45) return 'just now';
    const m = Math.round(s / 60);
    if (m < 60) return `${m} min ago`;
    const h = Math.round(m / 60);
    if (h < 24) return `${h} h ago`;
    const d = Math.round(h / 24);
    if (d === 1) return 'yesterday';
    if (d < 7) return `${d} days ago`;
    return new Date(iso).toLocaleDateString(undefined, { day: 'numeric', month: 'short' });
}

// Notifications only ever link to hash routes of the SPA.
export const safeRoute = (url) => (typeof url === 'string' && url.startsWith('#/') ? url : '#/notifications');

export const notificationsApi = {
    list: (params = '') => API.get('/notifications/' + params),
    unreadCount: () => API.get('/notifications/unread-count/'),
    markRead: (id) => API.post(`/notifications/${id}/read/`),
    markAllRead: () => API.post('/notifications/read-all/'),
    preferences: () => API.get('/notifications/preferences/'),
    savePreferences: (body) => API.patch('/notifications/preferences/', body),
    sendTest: () => API.post('/notifications/test/'),
};

// Other parts of the app (bell, page) refresh when this fires.
export const CHANGED_EVENT = 'studymate:notifications-changed';
export const announceChange = () => window.dispatchEvent(new Event(CHANGED_EVENT));

export function Switch({ id, checked, onChange, disabled, label, desc }) {
    return (
        <div className="flex items-start justify-between gap-4 py-3">
            <div className="min-w-0">
                <p id={`${id}-label`} className="text-sm font-medium">{label}</p>
                {desc && <p id={`${id}-desc`} className="text-xs text-ink-muted mt-0.5">{desc}</p>}
            </div>
            <button id={id} type="button" role="switch" aria-checked={checked} aria-labelledby={`${id}-label`}
                    aria-describedby={desc ? `${id}-desc` : undefined} disabled={disabled}
                    onClick={() => onChange(!checked)}
                    className={`relative shrink-0 w-11 h-6 rounded-full border transition focus-visible:ring-2 focus-visible:ring-accent/50 disabled:opacity-50 ${checked ? 'bg-accent border-accent' : 'bg-white/10 border-white/15'}`}>
                <span aria-hidden="true" className={`absolute top-0.5 left-0.5 w-[18px] h-[18px] rounded-full bg-white shadow transition-transform ${checked ? 'translate-x-5' : 'translate-x-0'}`} />
            </button>
        </div>
    );
}
