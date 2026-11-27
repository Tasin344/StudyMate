// Staff console - Audit tab: every change made through the staff API.
import React, { useCallback, useEffect, useState } from 'react';
import { EmptyState, FilterChips, LoadingSkeleton } from '../components/ui';
import { API } from '../lib/api';
import { ErrorNote, Pager, fmtDateTime } from './shared';

const PAGE_SIZE = 25;
const FILTERS = [
    { id: '', label: 'All' },
    { id: 'user.deactivate', label: 'Deactivations' },
    { id: 'user.reactivate', label: 'Reactivations' },
    { id: 'user.resend_verification', label: 'Verification emails' },
    { id: 'user.reset_quota', label: 'Quota resets' },
    { id: 'user.set_limits', label: 'AI limits' },
    { id: 'user.make_staff', label: 'Made staff' },
    { id: 'user.remove_staff', label: 'Removed staff' },
    { id: 'user.delete_account', label: 'Deleted accounts' },
    { id: 'announcement.send', label: 'Announcements' },
    { id: 'document.reprocess', label: 'Reprocessing' },
    { id: 'ticket.update', label: 'Tickets' },
];
const ACTION_ICON = {
    'user.deactivate': 'bi-person-slash text-rose',
    'user.reactivate': 'bi-person-check text-emerald',
    'user.resend_verification': 'bi-envelope-check text-accent',
    'user.reset_quota': 'bi-arrow-counterclockwise text-violet',
    'user.set_limits': 'bi-sliders text-violet',
    'user.make_staff': 'bi-shield-plus text-accent',
    'user.remove_staff': 'bi-person-dash text-ink-muted',
    'user.delete_account': 'bi-trash3 text-rose',
    'announcement.send': 'bi-megaphone text-accent',
    'document.reprocess': 'bi-arrow-repeat text-accent',
    'ticket.update': 'bi-life-preserver text-accent',
};

// Nested values (a limit change's before/after) read as "questions a day 50 → 100".
const show = (v) => (v === null || v === undefined ? 'default' : typeof v === 'object' ? Object.entries(v).map(([k, x]) => `${k.replace(/_/g, ' ')} ${show(x)}`).join(', ') : String(v));
const describe = (m) => Object.entries(m || {}).map(([k, v]) => `${k.replace(/_/g, ' ')}: ${Array.isArray(v) ? v.join(' → ') : show(v)}`).join(' · ');

export function AuditTab() {
    const [action, setAction] = useState('');
    const [page, setPage] = useState(1);
    const [data, setData] = useState(null);
    const [error, setError] = useState('');

    const load = useCallback(async () => {
        setError('');
        setData(null);
        try { setData(await API.get(`/staff/audit/?page=${page}&page_size=${PAGE_SIZE}${action ? '&action=' + encodeURIComponent(action) : ''}`)); } catch (err) { setError(err.message || 'Could not load the audit log.'); }
    }, [action, page]);
    useEffect(() => { load(); }, [load]);

    const rows = (data && data.results) || [];
    return (
        <div className="space-y-4">
            <FilterChips options={FILTERS} value={action} onChange={(a) => { setAction(a); setPage(1); }} />
            <ErrorNote error={error} onRetry={load} />
            {!data && !error ? <LoadingSkeleton /> : rows.length === 0 && !error ? (
                <EmptyState icon="bi-journal-check" title="No staff actions yet" desc="Every change made from this console is recorded here." />
            ) : (
                <>
                    <ol className="glass rounded-3xl divide-y divide-white/5">
                        {rows.map(e => (
                            <li key={e.id} className="p-4 flex gap-3">
                                <i className={`bi ${ACTION_ICON[e.action] || 'bi-dot text-ink-muted'} mt-0.5`} aria-hidden="true" />
                                <div className="min-w-0 flex-1">
                                    <p className="text-sm break-words"><span className="font-medium">{e.actor_repr || 'unknown'}</span> <span className="font-mono text-xs text-ink-muted">{e.action}</span> <span className="font-medium">{e.target_repr}</span></p>
                                    {describe(e.metadata) && <p className="text-xs text-ink-muted mt-0.5 break-words">{describe(e.metadata)}</p>}
                                </div>
                                <p className="text-xs text-ink-muted shrink-0 text-right">{fmtDateTime(e.created_at)}{e.ip && <><br /><span className="font-mono">{e.ip}</span></>}</p>
                            </li>
                        ))}
                    </ol>
                    <Pager page={page} count={data ? data.count : 0} pageSize={PAGE_SIZE} onPage={setPage} noun="entry" nouns="entries" />
                </>
            )}
        </div>
    );
}
