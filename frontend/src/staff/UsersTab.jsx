// Staff console - Users tab: search, sortable table (cards on mobile), detail modal + guarded actions.
import React, { useCallback, useEffect, useRef, useState } from 'react';
import { Avatar, FIELD, FilterChips, LoadingSkeleton, Modal, btn, fmtDate, ui } from '../components/ui';
import { API } from '../lib/api';
import { ErrorNote, Pager, fmtDateTime, fmtMoney, fmtNum, lastActive, timeAgo, useDebounced } from './shared';

const PAGE_SIZE = 20;
const FILTERS = [
    { id: 'all', label: 'All' },
    { id: 'active', label: 'Active' },
    { id: 'inactive', label: 'Deactivated' },
    { id: 'staff', label: 'Staff' },
];
const FILTER_QUERY = { all: '', active: '&is_active=true', inactive: '&is_active=false', staff: '&is_staff=true' };
const COLUMNS = [
    { key: 'username', label: 'User' },
    { key: 'last_event_at', label: 'Last active' },
    { key: 'course_count', label: 'Courses', numeric: true },
    { key: 'document_count', label: 'Docs', numeric: true },
    { key: 'ai_calls_30d', label: 'AI calls 30d', numeric: true },
    { key: 'cost_30d', label: 'Cost 30d', numeric: true },
];
const SORT_OPTIONS = [
    ['-date_joined', 'Newest first'], ['date_joined', 'Oldest first'], ['-last_event_at', 'Recently active'],
    ['-cost_30d', 'Highest AI cost'], ['-ai_calls_30d', 'Most AI calls'], ['-document_count', 'Most documents'], ['username', 'Username A-Z'],
];

function Badges({ u }) {
    return (
        <span className="inline-flex flex-wrap gap-1">
            {!u.is_active && <span className="px-1.5 py-0.5 rounded-md text-[10px] font-semibold bg-rose/10 text-rose">Deactivated</span>}
            {u.is_superuser ? <span className="px-1.5 py-0.5 rounded-md text-[10px] font-semibold bg-accent/10 text-accent">Superuser</span>
                : u.is_staff && <span className="px-1.5 py-0.5 rounded-md text-[10px] font-semibold bg-accent/10 text-accent">Staff</span>}
            {u.email_verified ? <span className="px-1.5 py-0.5 rounded-md text-[10px] font-semibold bg-emerald/10 text-emerald">Verified</span>
                : <span className="px-1.5 py-0.5 rounded-md text-[10px] font-semibold bg-white/5 text-ink-muted">Unverified</span>}
        </span>
    );
}

function SortHeader({ col, ordering, onSort }) {
    const active = ordering.replace('-', '') === col.key;
    const desc = ordering.startsWith('-');
    const next = active && !desc ? '-' + col.key : active ? col.key : (col.numeric || col.key === 'last_event_at' ? '-' + col.key : col.key);
    return (
        <th scope="col" aria-sort={active ? (desc ? 'descending' : 'ascending') : 'none'} className={`px-3 py-3 font-semibold ${col.numeric ? 'text-right' : 'text-left'}`}>
            <button onClick={() => onSort(next)} className={`inline-flex items-center gap-1 hover:text-ink transition ${active ? 'text-accent' : ''}`}>
                {col.label}<i className={`bi ${active ? (desc ? 'bi-arrow-down' : 'bi-arrow-up') : 'bi-arrow-down-up opacity-40'} text-[10px]`} aria-hidden="true" />
            </button>
        </th>
    );
}

export function UserDetailModal({ userId, features, onClose, onChanged, currentUser }) {
    const [d, setD] = useState(null);
    const [error, setError] = useState('');
    const [busy, setBusy] = useState('');

    useEffect(() => {
        let live = true;
        API.get(`/staff/users/${userId}/`).then(x => { if (live) setD(x); }).catch(err => { if (live) setError(err.message || 'Could not load this user.'); });
        return () => { live = false; };
    }, [userId]);

    const run = async (action, confirm) => {
        const ok = await ui.confirm(confirm);
        if (!ok) return;
        setBusy(action);
        try {
            const res = await API.post(`/staff/users/${userId}/action/`, { action });
            setD(res.user);
            onChanged(res.user);
            ui.toast(res.detail, 'success');
        } catch (err) {
            ui.toast(err.message || 'The action failed.', 'error');
        } finally {
            setBusy('');
        }
    };

    const self = d && currentUser && d.id === currentUser.id;
    // Staff accounts can only be deactivated by a superuser; the API enforces it and explains.
    const canDeactivate = d && d.is_active && !self && !d.is_superuser;

    return (
        <Modal title={d ? d.display_name : 'User'} onClose={onClose} width="max-w-2xl">
            {error ? <ErrorNote error={error} /> : !d ? <LoadingSkeleton /> : (
                <div className="space-y-5">
                    <div className="flex items-center gap-3">
                        <Avatar user={d} size={48} />
                        <div className="min-w-0">
                            <p className="font-medium truncate">{d.username} <span className="text-ink-muted">· {d.email}</span></p>
                            <p className="text-xs text-ink-muted">Joined {fmtDate(d.date_joined)} · last active {timeAgo(lastActive(d))}{d.institution ? ` · ${d.institution}` : ''}</p>
                            <div className="mt-1"><Badges u={d} /></div>
                        </div>
                    </div>

                    <dl className="grid grid-cols-2 sm:grid-cols-4 gap-3">
                        {[['AI calls 30d', fmtNum(d.ai_30d.calls)], ['Cost 30d', fmtMoney(d.ai_30d.cost_usd)], ['Tokens 30d', fmtNum(d.ai_30d.tokens)], ['Courses', fmtNum(d.course_count)],
                          ['Documents', fmtNum(d.document_count)], ['Failed docs', fmtNum(d.documents_by_status.failed || 0)], ['Tickets', `${fmtNum(d.tickets.unresolved)} open / ${fmtNum(d.tickets.total)}`], ['Streak', `${fmtNum(d.streak_days)} days`]].map(([k, v]) => (
                            <div key={k} className="rounded-2xl bg-white/5 p-3">
                                <dt className="text-[11px] uppercase tracking-widest text-ink-muted">{k}</dt>
                                <dd className="font-display text-lg font-semibold tabular-nums mt-0.5">{v}</dd>
                            </div>
                        ))}
                    </dl>

                    {d.quota && typeof d.quota === 'object' && (
                        <div className="rounded-2xl border border-violet/30 bg-violet/5 p-3 text-sm">
                            <p className="text-xs font-semibold text-violet mb-1">AI quota</p>
                            <ul className="flex flex-wrap gap-x-4 gap-y-1 text-ink-muted">
                                {Object.entries(d.quota).filter(([, v]) => v === null || typeof v !== 'object').map(([k, v]) => <li key={k}>{k.replace(/_/g, ' ')}: <span className="text-ink tabular-nums">{String(v)}</span></li>)}
                            </ul>
                        </div>
                    )}

                    <div className="grid sm:grid-cols-2 gap-4">
                        <section>
                            <h3 className="text-sm font-semibold mb-2">Usage, last 30 days</h3>
                            {d.usage_by_type.length === 0 ? <p className="text-sm text-ink-muted">No activity.</p> : (
                                <ul className="space-y-1 text-sm">
                                    {d.usage_by_type.map(r => <li key={r.event_type} className="flex justify-between gap-2"><span className="text-ink-muted truncate">{r.label}</span><span className="tabular-nums">{fmtNum(r.count)}</span></li>)}
                                </ul>
                            )}
                        </section>
                        <section>
                            <h3 className="text-sm font-semibold mb-2">Recent activity</h3>
                            {d.recent_events.length === 0 ? <p className="text-sm text-ink-muted">Nothing recorded.</p> : (
                                <ul className="space-y-1 text-sm">
                                    {d.recent_events.slice(0, 6).map((e, i) => (
                                        <li key={i} className="flex justify-between gap-2"><span className="truncate">{e.label}{e.ai_model && <span className="text-violet"> · {e.ai_model}</span>}</span><span className="text-ink-muted text-xs shrink-0">{timeAgo(e.created_at)}</span></li>
                                    ))}
                                </ul>
                            )}
                        </section>
                    </div>

                    {d.recent_audit.length > 0 && (
                        <section>
                            <h3 className="text-sm font-semibold mb-2">Staff actions on this account</h3>
                            <ul className="space-y-1 text-xs text-ink-muted">
                                {d.recent_audit.map(a => <li key={a.id}><span className="text-ink font-mono">{a.action}</span> by {a.actor_repr || 'unknown'} · {fmtDateTime(a.created_at)}</li>)}
                            </ul>
                        </section>
                    )}

                    <div className="flex flex-wrap gap-2 pt-2 border-t border-white/5">
                        {d.is_active ? (
                            <button className={btn('danger', 'sm')} disabled={!canDeactivate || !!busy}
                                    title={canDeactivate ? undefined : 'You cannot deactivate this account'}
                                    onClick={() => run('deactivate', { title: `Deactivate ${d.username}?`, body: 'They are signed out everywhere, their API tokens are revoked and they cannot sign in until reactivated. Their data is kept.', confirmLabel: 'Deactivate', danger: true })}>
                                {busy === 'deactivate' ? <span className="spinner" aria-hidden="true" /> : <i className="bi bi-person-slash" />}Deactivate
                            </button>
                        ) : (
                            <button className={btn('primary', 'sm')} disabled={!!busy}
                                    onClick={() => run('reactivate', { title: `Reactivate ${d.username}?`, body: 'They will be able to sign in again.', confirmLabel: 'Reactivate' })}>
                                {busy === 'reactivate' ? <span className="spinner" aria-hidden="true" /> : <i className="bi bi-person-check" />}Reactivate
                            </button>
                        )}
                        {!d.email_verified && (
                            <button className={btn('ghost', 'sm')} disabled={!!busy}
                                    onClick={() => run('resend_verification', { title: 'Resend verification email?', body: `A new verification link goes to ${d.email}.`, confirmLabel: 'Send' })}>
                                {busy === 'resend_verification' ? <span className="spinner" aria-hidden="true" /> : <i className="bi bi-envelope-check" />}Resend verification
                            </button>
                        )}
                        {features && features.quota && (
                            <button className={btn('ai', 'sm')} disabled={!!busy}
                                    onClick={() => run('reset_quota', { title: `Reset the AI quota of ${d.username}?`, body: 'Their usage counter for the current period starts again from zero.', confirmLabel: 'Reset quota' })}>
                                {busy === 'reset_quota' ? <span className="spinner" aria-hidden="true" /> : <i className="bi bi-arrow-counterclockwise" />}Reset AI quota
                            </button>
                        )}
                    </div>
                </div>
            )}
        </Modal>
    );
}

export function UsersTab({ features, currentUser }) {
    const [query, setQuery] = useState('');
    const search = useDebounced(query.trim());
    const [filter, setFilter] = useState('all');
    const [ordering, setOrdering] = useState('-date_joined');
    const [page, setPage] = useState(1);
    const [data, setData] = useState(null);
    const [error, setError] = useState('');
    const [openId, setOpenId] = useState(null);
    const seq = useRef(0);

    useEffect(() => { setPage(1); }, [search]);
    const changeFilter = (f) => { setFilter(f); setPage(1); };
    const changeOrdering = (o) => { setOrdering(o); setPage(1); };

    const load = useCallback(async () => {
        const mine = ++seq.current;  // ignore responses that arrive after a newer request
        setError('');
        try {
            const q = `/staff/users/?page=${page}&page_size=${PAGE_SIZE}&ordering=${encodeURIComponent(ordering)}${search ? '&search=' + encodeURIComponent(search) : ''}${FILTER_QUERY[filter]}`;
            const res = await API.get(q);
            if (mine === seq.current) setData(res);
        } catch (err) {
            if (mine === seq.current) setError(err.message || 'Could not load users.');
        }
    }, [page, ordering, search, filter]);
    useEffect(() => { load(); }, [load]);

    const rows = (data && data.results) || [];
    const replaceRow = (u) => setData(cur => cur && ({ ...cur, results: cur.results.map(r => (r.id === u.id ? { ...r, ...u } : r)) }));

    return (
        <div className="space-y-4">
            <div className="flex flex-col md:flex-row md:items-center gap-3 justify-between">
                <div className="relative md:w-80">
                    <label htmlFor="staff-user-search" className="sr-only">Search users</label>
                    <i className="bi bi-search absolute left-4 top-1/2 -translate-y-1/2 text-ink-muted" aria-hidden="true" />
                    <input id="staff-user-search" type="search" className={`${FIELD} pl-10`} placeholder="Search name, username or email"
                           value={query} onChange={e => setQuery(e.target.value)} />
                </div>
                <div className="flex flex-wrap items-center gap-3">
                    <FilterChips options={FILTERS} value={filter} onChange={changeFilter} />
                    <label className="md:hidden flex items-center gap-2 text-xs text-ink-muted">Sort
                        <select className={`${FIELD} py-2 text-sm w-auto`} value={ordering} onChange={e => changeOrdering(e.target.value)}>
                            {SORT_OPTIONS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
                        </select>
                    </label>
                </div>
            </div>

            <ErrorNote error={error} onRetry={load} />
            {!data && !error ? <LoadingSkeleton /> : rows.length === 0 && !error ? (
                <p className="glass rounded-3xl p-8 text-center text-ink-muted">No users match.</p>
            ) : (
                <>
                    <div className="hidden md:block glass rounded-3xl overflow-x-auto">
                        <table className="w-full text-sm">
                            <caption className="sr-only">Users, sortable by column</caption>
                            <thead className="text-xs uppercase tracking-wider text-ink-muted border-b border-white/5">
                                <tr>
                                    {COLUMNS.map(c => <SortHeader key={c.key} col={c} ordering={ordering} onSort={changeOrdering} />)}
                                    <th scope="col" className="px-3 py-3 text-left font-semibold">Status</th>
                                    <th scope="col" className="px-3 py-3"><span className="sr-only">Actions</span></th>
                                </tr>
                            </thead>
                            <tbody className="divide-y divide-white/5">
                                {rows.map(u => (
                                    <tr key={u.id} className="hover:bg-white/[0.03] transition">
                                        <td className="px-3 py-3 max-w-[260px]">
                                            <div className="flex items-center gap-3 min-w-0">
                                                <Avatar user={u} size={32} />
                                                <div className="min-w-0"><p className="font-medium truncate">{u.display_name}</p><p className="text-xs text-ink-muted truncate">{u.email}</p></div>
                                            </div>
                                        </td>
                                        <td className="px-3 py-3 text-ink-muted whitespace-nowrap">{timeAgo(lastActive(u))}</td>
                                        <td className="px-3 py-3 text-right tabular-nums">{fmtNum(u.course_count)}</td>
                                        <td className="px-3 py-3 text-right tabular-nums">{fmtNum(u.document_count)}</td>
                                        <td className="px-3 py-3 text-right tabular-nums">{fmtNum(u.ai_calls_30d)}</td>
                                        <td className="px-3 py-3 text-right tabular-nums">{fmtMoney(u.cost_30d)}</td>
                                        <td className="px-3 py-3"><Badges u={u} /></td>
                                        <td className="px-3 py-3 text-right">
                                            <button className={btn('subtle', 'sm')} onClick={() => setOpenId(u.id)} aria-label={`View ${u.username}`}>View</button>
                                        </td>
                                    </tr>
                                ))}
                            </tbody>
                        </table>
                    </div>
                    <ul className="md:hidden space-y-3 stagger">
                        {rows.map((u, i) => (
                            <li key={u.id} style={{ '--i': i }}>
                                <button onClick={() => setOpenId(u.id)} className="w-full text-left glass rounded-3xl p-4 lift" aria-label={`View ${u.username}`}>
                                    <div className="flex items-center gap-3">
                                        <Avatar user={u} size={36} />
                                        <div className="min-w-0 flex-1"><p className="font-medium truncate">{u.display_name}</p><p className="text-xs text-ink-muted truncate">{u.email}</p></div>
                                        <i className="bi bi-chevron-right text-ink-muted" aria-hidden="true" />
                                    </div>
                                    <div className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-ink-muted">
                                        <span>{timeAgo(lastActive(u))}</span><span>{fmtNum(u.ai_calls_30d)} AI calls</span><span>{fmtMoney(u.cost_30d)}</span><span>{fmtNum(u.document_count)} docs</span>
                                    </div>
                                    <div className="mt-2"><Badges u={u} /></div>
                                </button>
                            </li>
                        ))}
                    </ul>
                    <Pager page={page} count={data ? data.count : 0} pageSize={PAGE_SIZE} onPage={setPage} noun="user" />
                </>
            )}
            {openId && <UserDetailModal userId={openId} features={features} currentUser={currentUser} onClose={() => setOpenId(null)} onChanged={replaceRow} />}
        </div>
    );
}
