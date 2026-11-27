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

// "Default (50)" when empty; a whole number from 0 to 10000 otherwise.
const limitValue = (text) => (String(text).trim() === '' ? null : Number(text));
const limitValid = (text) => String(text).trim() === '' || /^\d{1,5}$/.test(String(text).trim()) && Number(text) <= 10000;

// A student's daily AI limits: today's use, their own limits (empty = the site default), why.
function LimitsPanel({ d, busy, onSave }) {
    const limits = d.ai_limits || {};
    const q = d.quota && typeof d.quota === 'object' ? d.quota : null;
    const [questions, setQuestions] = useState(limits.daily_question_limit == null ? '' : String(limits.daily_question_limit));
    const [generations, setGenerations] = useState(limits.daily_generation_limit == null ? '' : String(limits.daily_generation_limit));
    const [reason, setReason] = useState(limits.reason || '');
    const valid = limitValid(questions) && limitValid(generations);
    const changed = String(limits.daily_question_limit ?? '') !== questions.trim()
        || String(limits.daily_generation_limit ?? '') !== generations.trim() || (limits.reason || '') !== reason.trim();
    return (
        <section className="rounded-2xl border border-violet/30 bg-violet/5 p-4" aria-labelledby="limits-title">
            <div className="flex flex-wrap items-baseline justify-between gap-2">
                <h3 id="limits-title" className="text-sm font-semibold text-violet">Daily AI limits</h3>
                {q && <p className="text-xs text-ink-muted" data-testid="quota-today">
                    Today: {fmtNum(q.questions_used)} / {fmtNum(q.questions_limit)} questions · {fmtNum(q.generations_used)} / {fmtNum(q.generations_limit)} generations
                    {q.exempt ? ' · staff are not limited' : ''}
                </p>}
            </div>
            <form className="mt-3 grid sm:grid-cols-[1fr_1fr_2fr_auto] gap-2 items-end"
                  onSubmit={e => { e.preventDefault(); if (valid && changed) onSave({ daily_question_limit: limitValue(questions), daily_generation_limit: limitValue(generations), reason: reason.trim() }); }}>
                <label className="text-xs text-ink-muted">Questions a day
                    <input className={`${FIELD} py-2 mt-1`} inputMode="numeric" value={questions} onChange={e => setQuestions(e.target.value)}
                           placeholder={`Default (${limits.default_question_limit ?? '-'})`} aria-invalid={!limitValid(questions)} />
                </label>
                <label className="text-xs text-ink-muted">Generations a day
                    <input className={`${FIELD} py-2 mt-1`} inputMode="numeric" value={generations} onChange={e => setGenerations(e.target.value)}
                           placeholder={`Default (${limits.default_generation_limit ?? '-'})`} aria-invalid={!limitValid(generations)} />
                </label>
                <label className="text-xs text-ink-muted">Reason (optional)
                    <input className={`${FIELD} py-2 mt-1`} maxLength={255} value={reason} onChange={e => setReason(e.target.value)} placeholder="e.g. exam week" />
                </label>
                <button type="submit" className={btn('ai', 'sm') + ' h-[42px]'} disabled={!valid || !changed || !!busy}>
                    {busy === 'set_limits' ? <span className="spinner" aria-hidden="true" /> : <i className="bi bi-sliders" />}Save
                </button>
            </form>
            <p className={`mt-2 text-[11px] ${valid ? 'text-ink-muted' : 'text-rose'}`}>
                {valid ? 'Leave a box empty for the site default. Generations are summaries, quizzes, flashcards and the like.' : 'Use a whole number from 0 to 10000, or leave it empty.'}
            </p>
        </section>
    );
}

// Deleting an account: the username must be typed, and it cannot be undone.
function DeleteAccount({ d, busy, onDelete }) {
    const [typed, setTyped] = useState('');
    return (
        <section className="rounded-2xl border border-rose/30 bg-rose/5 p-4" aria-labelledby="delete-title">
            <h3 id="delete-title" className="text-sm font-semibold text-rose">Delete this account</h3>
            <p className="mt-1 text-xs text-ink-muted">Removes {d.username}, their courses, documents, chats, quizzes and flashcards for good. Deactivating keeps their data instead.</p>
            <form className="mt-3 flex flex-col sm:flex-row gap-2" onSubmit={e => { e.preventDefault(); if (typed === d.username) onDelete(typed); }}>
                <label className="flex-1 text-xs text-ink-muted">Type <span className="font-mono text-ink">{d.username}</span> to confirm
                    <input className={`${FIELD} py-2 mt-1`} value={typed} onChange={e => setTyped(e.target.value)} autoComplete="off" spellCheck={false} />
                </label>
                <button type="submit" className={btn('danger', 'sm') + ' sm:self-end h-[42px]'} disabled={typed !== d.username || !!busy}>
                    {busy === 'delete_account' ? <span className="spinner" aria-hidden="true" /> : <i className="bi bi-trash3" />}Delete account
                </button>
            </form>
        </section>
    );
}

export function UserDetailModal({ userId, features, onClose, onChanged, onDeleted = () => {}, currentUser }) {
    const [d, setD] = useState(null);
    const [error, setError] = useState('');
    const [busy, setBusy] = useState('');

    useEffect(() => {
        let live = true;
        API.get(`/staff/users/${userId}/`).then(x => { if (live) setD(x); }).catch(err => { if (live) setError(err.message || 'Could not load this user.'); });
        return () => { live = false; };
    }, [userId]);

    // confirm: the dialog to show first (null: none - the form itself was the confirmation).
    const run = async (action, confirm, extra = {}) => {
        if (confirm && !(await ui.confirm(confirm))) return;
        setBusy(action);
        try {
            const res = await API.post(`/staff/users/${userId}/action/`, { action, ...extra });
            ui.toast(res.detail, 'success');
            if (res.deleted) { onDeleted(userId); onClose(); return; }
            setD(res.user);
            onChanged(res.user);
        } catch (err) {
            ui.toast(err.message || 'The action failed.', 'error');
        } finally {
            setBusy('');
        }
    };

    const self = d && currentUser && d.id === currentUser.id;
    // Staff accounts can only be deactivated by a superuser; the API enforces it and explains.
    const canDeactivate = d && d.is_active && !self && !d.is_superuser;
    const superuser = !!(features && features.superuser);
    // Who is staff, and deleting staff accounts: superusers only (the API enforces it too).
    const canChangeStaff = d && superuser && !self && !d.is_superuser && (d.is_staff || d.is_active);
    const canDelete = d && !self && !d.is_superuser && (!d.is_staff || superuser);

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

                    {features && features.quota && d.ai_limits && (
                        <LimitsPanel key={JSON.stringify(d.ai_limits)} d={d} busy={busy} onSave={extra => run('set_limits', null, extra)} />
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
                        {canChangeStaff && (d.is_staff ? (
                            <button className={btn('ghost', 'sm')} disabled={!!busy}
                                    onClick={() => run('remove_staff', { title: `Remove ${d.username} from staff?`, body: 'They lose the admin console and become a normal account. Their data is kept.', confirmLabel: 'Remove staff', danger: true })}>
                                {busy === 'remove_staff' ? <span className="spinner" aria-hidden="true" /> : <i className="bi bi-person-dash" />}Remove staff
                            </button>
                        ) : (
                            <button className={btn('ghost', 'sm')} disabled={!!busy}
                                    onClick={() => run('make_staff', { title: `Make ${d.username} staff?`, body: 'They can open this admin console: see every account, change accounts, answer support and send announcements. Every change they make is audited.', confirmLabel: 'Make staff' })}>
                                {busy === 'make_staff' ? <span className="spinner" aria-hidden="true" /> : <i className="bi bi-shield-plus" />}Make staff
                            </button>
                        ))}
                    </div>
                    {canDelete && <DeleteAccount d={d} busy={busy} onDelete={confirm => run('delete_account', null, { confirm })} />}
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
    const dropRow = (id) => setData(cur => cur && ({ ...cur, count: Math.max(0, cur.count - 1), results: cur.results.filter(r => r.id !== id) }));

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
            {openId && <UserDetailModal userId={openId} features={features} currentUser={currentUser} onClose={() => setOpenId(null)} onChanged={replaceRow} onDeleted={dropRow} />}
        </div>
    );
}
