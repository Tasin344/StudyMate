// Staff console - Support tab: inbox with status filter, reply form and status change.
import React, { useCallback, useEffect, useRef, useState } from 'react';
import { EmptyState, FIELD, FilterChips, LABEL, LoadingSkeleton, Modal, btn, ui } from '../components/ui';
import { API } from '../lib/api';
import { ErrorNote, Pager, TICKET_STATUSES, TicketStatusChip, categoryOf, fmtDateTime, timeAgo, useDebounced } from './shared';

const PAGE_SIZE = 20;
const REPLY_MAX = 5000;
const FILTERS = [{ id: 'unresolved', label: 'Needs attention' }, ...TICKET_STATUSES, { id: 'all', label: 'All' }];

function TicketModal({ ticket, onClose, onSaved }) {
    const [reply, setReply] = useState(ticket.staff_reply || '');
    const [status, setStatus] = useState(ticket.status);
    const [busy, setBusy] = useState(false);
    const replyChanged = reply.trim() !== (ticket.staff_reply || '');
    const dirty = replyChanged || status !== ticket.status;

    const save = async (e) => {
        e.preventDefault();
        if (!dirty || busy) return;
        if (replyChanged && reply.trim()) {
            const ok = await ui.confirm({ title: 'Send this reply?', body: `It is emailed to ${ticket.user.email} and shown in their Help & feedback page.`, confirmLabel: 'Send reply' });
            if (!ok) return;
        }
        setBusy(true);
        try {
            const body = {};
            if (replyChanged) body.staff_reply = reply.trim();
            if (status !== ticket.status) body.status = status;
            const res = await API.patch(`/staff/tickets/${ticket.id}/`, body);
            if (replyChanged && reply.trim()) ui.toast(res.email_sent ? 'Reply saved and emailed.' : 'Reply saved, but the email could not be sent.', res.email_sent ? 'success' : 'error');
            else ui.toast('Ticket updated.', 'success');
            onSaved(res);
        } catch (err) {
            ui.toast(err.message || 'Could not update the ticket.', 'error');
        } finally {
            setBusy(false);
        }
    };

    const cat = categoryOf(ticket.category);
    return (
        <Modal title={ticket.subject} onClose={onClose} width="max-w-2xl">
            <div className="space-y-4">
                <div className="flex flex-wrap items-center gap-2 text-xs text-ink-muted">
                    <TicketStatusChip status={ticket.status} label={ticket.status_label} />
                    <span><i className={`bi ${cat.icon}`} aria-hidden="true" /> {ticket.category_label}</span>
                    <span>· #{ticket.id} · {fmtDateTime(ticket.created_at)}</span>
                </div>
                <div className="rounded-2xl bg-white/5 p-4">
                    <p className="text-xs text-ink-muted mb-2">From <span className="text-ink">{ticket.user.display_name}</span> ({ticket.user.username} · {ticket.user.email})</p>
                    <p className="text-sm whitespace-pre-wrap break-words">{ticket.message}</p>
                </div>
                <dl className="text-xs text-ink-muted space-y-1 break-all">
                    {ticket.page_url && <div><dt className="inline font-semibold">Page: </dt><dd className="inline">{ticket.page_url}</dd></div>}
                    {ticket.user_agent && <div><dt className="inline font-semibold">Browser: </dt><dd className="inline">{ticket.user_agent}</dd></div>}
                    {ticket.replied_at && <div><dt className="inline font-semibold">Last reply: </dt><dd className="inline">{ticket.replied_by || 'staff'} · {fmtDateTime(ticket.replied_at)}</dd></div>}
                </dl>
                <form onSubmit={save} className="space-y-4">
                    <div>
                        <label htmlFor="ticket-reply" className={LABEL}>Reply to the user</label>
                        <textarea id="ticket-reply" className={`${FIELD} min-h-[140px]`} value={reply} maxLength={REPLY_MAX}
                                  onChange={e => setReply(e.target.value)} placeholder="Write a reply. It is emailed to the user." />
                        <p className="text-xs text-ink-muted mt-1 text-right tabular-nums">{reply.length}/{REPLY_MAX}</p>
                    </div>
                    <div className="flex flex-col sm:flex-row sm:items-end gap-3 justify-between">
                        <div>
                            <label htmlFor="ticket-status" className={LABEL}>Status</label>
                            <select id="ticket-status" className={`${FIELD} sm:w-48`} value={status} onChange={e => setStatus(e.target.value)}>
                                {TICKET_STATUSES.map(s => <option key={s.id} value={s.id}>{s.label}</option>)}
                            </select>
                        </div>
                        <button type="submit" className={btn('primary')} disabled={!dirty || busy}>
                            {busy ? <span className="spinner" aria-hidden="true" /> : <i className={`bi ${replyChanged && reply.trim() ? 'bi-send' : 'bi-check2'}`} />}
                            {replyChanged && reply.trim() ? 'Send reply' : 'Save'}
                        </button>
                    </div>
                </form>
            </div>
        </Modal>
    );
}

export function TicketsTab({ onChanged }) {
    const [filter, setFilter] = useState('unresolved');
    const [query, setQuery] = useState('');
    const search = useDebounced(query.trim());
    const [page, setPage] = useState(1);
    const [data, setData] = useState(null);
    const [error, setError] = useState('');
    const [open, setOpen] = useState(null);
    const seq = useRef(0);

    useEffect(() => { setPage(1); }, [search]);

    const load = useCallback(async () => {
        const mine = ++seq.current;
        setError('');
        try {
            const status = filter === 'all' ? '' : `&status=${filter}`;
            const res = await API.get(`/staff/tickets/?page=${page}&page_size=${PAGE_SIZE}${status}${search ? '&search=' + encodeURIComponent(search) : ''}`);
            if (mine === seq.current) setData(res);
        } catch (err) {
            if (mine === seq.current) setError(err.message || 'Could not load tickets.');
        }
    }, [filter, page, search]);
    useEffect(() => { load(); }, [load]);

    const saved = (t) => {
        setOpen(null);
        setData(cur => cur && ({ ...cur, results: cur.results.map(r => (r.id === t.id ? t : r)) }));
        onChanged && onChanged();
    };

    const rows = (data && data.results) || [];
    return (
        <div className="space-y-4">
            <div className="flex flex-col md:flex-row md:items-center gap-3 justify-between">
                <FilterChips options={FILTERS} value={filter} onChange={(f) => { setFilter(f); setPage(1); }} />
                <div className="relative md:w-72">
                    <label htmlFor="staff-ticket-search" className="sr-only">Search tickets</label>
                    <i className="bi bi-search absolute left-4 top-1/2 -translate-y-1/2 text-ink-muted" aria-hidden="true" />
                    <input id="staff-ticket-search" type="search" className={`${FIELD} pl-10`} placeholder="Search subject, message, user"
                           value={query} onChange={e => setQuery(e.target.value)} />
                </div>
            </div>
            <ErrorNote error={error} onRetry={load} />
            {!data && !error ? <LoadingSkeleton /> : rows.length === 0 && !error ? (
                <EmptyState icon="bi-inbox" title="Inbox zero" desc="No tickets match this filter." />
            ) : (
                <>
                    <ul className="space-y-3 stagger">
                        {rows.map((t, i) => (
                            <li key={t.id} style={{ '--i': i }}>
                                <button onClick={() => setOpen(t)} className="w-full text-left glass rounded-3xl p-4 sm:p-5 lift" aria-label={`Open ticket ${t.subject}`}>
                                    <div className="flex flex-wrap items-start justify-between gap-2">
                                        <div className="min-w-0">
                                            <p className="font-medium break-words">{t.subject}</p>
                                            <p className="text-xs text-ink-muted mt-0.5">{t.user.username} · {t.category_label} · {timeAgo(t.created_at)}</p>
                                        </div>
                                        <TicketStatusChip status={t.status} label={t.status_label} />
                                    </div>
                                    <p className="text-sm text-ink-muted mt-2 line-clamp-2 break-words">{t.message}</p>
                                    {t.staff_reply && <p className="text-xs text-emerald mt-2"><i className="bi bi-reply" aria-hidden="true" /> Replied by {t.replied_by || 'staff'} · {timeAgo(t.replied_at)}</p>}
                                </button>
                            </li>
                        ))}
                    </ul>
                    <Pager page={page} count={data ? data.count : 0} pageSize={PAGE_SIZE} onPage={setPage} noun="ticket" />
                </>
            )}
            {open && <TicketModal ticket={open} onClose={() => setOpen(null)} onSaved={saved} />}
        </div>
    );
}
