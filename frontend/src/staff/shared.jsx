// Shared bits of the staff console and the support page.
import React from 'react';
import { btn, plural } from '../components/ui';

import { t } from '../lib/i18n';
export const TICKET_CATEGORIES = [
    { id: 'bug', label: 'Bug', icon: 'bi-bug' },
    { id: 'feedback', label: 'Feedback', icon: 'bi-chat-heart' },
    { id: 'content', label: 'Content', icon: 'bi-journal-text' },
    { id: 'account', label: 'Account', icon: 'bi-person-gear' },
    { id: 'other', label: 'Other', icon: 'bi-question-circle' },
];

export const TICKET_STATUSES = [
    { id: 'open', label: 'Open' },
    { id: 'in_progress', label: 'In progress' },
    { id: 'resolved', label: 'Resolved' },
    { id: 'closed', label: 'Closed' },
];

const STATUS_CHIP = {
    open: 'bg-accent/10 text-accent border-accent/30',
    in_progress: 'bg-white/10 text-ink border-white/20',
    resolved: 'bg-emerald/10 text-emerald border-emerald/30',
    closed: 'bg-white/5 text-ink-muted border-white/10',
};
const STATUS_ICON = { open: 'bi-envelope-open', in_progress: 'bi-hourglass-split', resolved: 'bi-check2-circle', closed: 'bi-archive' };

export function TicketStatusChip({ status, label }) {
    return (
        <span className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-full border text-[11px] font-medium whitespace-nowrap ${STATUS_CHIP[status] || STATUS_CHIP.closed}`}>
            <i className={`bi ${STATUS_ICON[status] || 'bi-dot'}`} aria-hidden="true" />{label || status}
        </span>
    );
}

export const categoryOf = (id) => TICKET_CATEGORIES.find(c => c.id === id) || TICKET_CATEGORIES[4];

export const fmtMoney = (n) => {
    const v = Number(n) || 0;
    if (v === 0) return '$0';
    return '$' + v.toFixed(v < 1 ? 4 : 2);
};

export const fmtNum = (n) => (Number(n) || 0).toLocaleString();

export function timeAgo(iso) {
    if (!iso) return 'never';
    const then = new Date(iso);
    if (Number.isNaN(then.getTime())) return 'never';
    const s = Math.max(0, (Date.now() - then.getTime()) / 1000);
    if (s < 60) return 'just now';
    if (s < 3600) return `${Math.floor(s / 60)}m ago`;
    if (s < 86400) return `${Math.floor(s / 3600)}h ago`;
    if (s < 86400 * 30) return `${Math.floor(s / 86400)}d ago`;
    return then.toLocaleDateString(undefined, { month: 'short', day: 'numeric', year: 'numeric' });
}

export const fmtDateTime = (iso) => (iso ? new Date(iso).toLocaleString(undefined, { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' }) : '—');

// The most recent sign of life of an account (event, login or active day).
export function lastActive(u) {
    const stamps = [u.last_event_at, u.last_login, u.last_active_date].filter(Boolean).map(x => new Date(x).getTime()).filter(x => !Number.isNaN(x));
    return stamps.length ? new Date(Math.max(...stamps)).toISOString() : null;
}

export function Pager({ page, count, pageSize = 20, onPage, noun = 'result', nouns }) {
    const total = plural(count || 0, noun, nouns);
    const pages = Math.max(1, Math.ceil((count || 0) / pageSize));
    if (pages <= 1) return <p className="text-xs text-ink-muted mt-4">{total}</p>;
    return (
        <nav aria-label="Pagination" className="flex items-center justify-between gap-3 mt-4">
            <p className="text-xs text-ink-muted">{total} · page {page} of {pages}</p>
            <div className="flex gap-2">
                <button className={btn('subtle', 'sm')} disabled={page <= 1} onClick={() => onPage(page - 1)} aria-label="Previous page"><i className="bi bi-chevron-left" /></button>
                <button className={btn('subtle', 'sm')} disabled={page >= pages} onClick={() => onPage(page + 1)} aria-label="Next page"><i className="bi bi-chevron-right" /></button>
            </div>
        </nav>
    );
}

export function ErrorNote({ error, onRetry }) {
    if (!error) return null;
    return (
        <div role="alert" className="glass rounded-2xl p-4 flex items-center justify-between gap-3 border border-rose/30">
            <p className="text-sm text-rose flex items-center gap-2"><i className="bi bi-exclamation-triangle" />{error}</p>
            {onRetry && <button className={btn('ghost', 'sm')} onClick={onRetry}>{t('common.tryAgain')}</button>}
        </div>
    );
}

export function useDebounced(value, delay = 300) {
    const [v, setV] = React.useState(value);
    React.useEffect(() => {
        const t = setTimeout(() => setV(value), delay);
        return () => clearTimeout(t);
    }, [value, delay]);
    return v;
}
