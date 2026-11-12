// "Help & feedback": open a support ticket and follow your own tickets.
import React, { useCallback, useEffect, useState } from 'react';
import { EYEBROW, EmptyState, FIELD, H1, LABEL, LoadingSkeleton, btn, fmtDate, ui } from '../components/ui';
import { API, getAll } from '../lib/api';
import { ErrorNote, TICKET_CATEGORIES, TicketStatusChip, categoryOf, timeAgo } from './shared';

const SUBJECT_MIN = 3, SUBJECT_MAX = 150, MESSAGE_MIN = 10, MESSAGE_MAX = 5000;

// The page the user was on before opening Help & feedback (set by extensions/staff.jsx).
let previousRoute = '';
export function rememberRoute(hash) {
    if (hash && !hash.startsWith('#/support')) previousRoute = hash;
}

function TicketForm({ onCreated }) {
    const [category, setCategory] = useState('bug');
    const [subject, setSubject] = useState('');
    const [message, setMessage] = useState('');
    const [busy, setBusy] = useState(false);
    const subj = subject.trim(), msg = message.trim();
    const valid = subj.length >= SUBJECT_MIN && subj.length <= SUBJECT_MAX && msg.length >= MESSAGE_MIN && msg.length <= MESSAGE_MAX;

    const submit = async (e) => {
        e.preventDefault();
        if (!valid || busy) return;
        setBusy(true);
        try {
            const page = previousRoute || '#/';
            const ticket = await API.post('/support/tickets/', {
                category, subject: subj, message: msg,
                page_url: (window.location.origin + '/' + page).slice(0, 500),
            });
            setSubject(''); setMessage('');
            ui.toast('Thanks! Your message reached the StudyMate team.', 'success');
            onCreated(ticket);
        } catch (err) {
            ui.toast(err.message || 'Could not send your message.', 'error');
        } finally {
            setBusy(false);
        }
    };

    return (
        <form onSubmit={submit} className="glass rounded-3xl p-5 space-y-4" aria-labelledby="support-form-title">
            <h2 id="support-form-title" className="font-display text-2xl font-semibold">Send us a message</h2>
            <fieldset>
                <legend className={LABEL}>What is it about?</legend>
                <div className="flex flex-wrap gap-2">
                    {TICKET_CATEGORIES.map(c => (
                        <label key={c.id} className={`cursor-pointer px-3 py-1.5 rounded-full text-xs font-medium border transition inline-flex items-center gap-1.5 focus-within:ring-2 focus-within:ring-accent/40 ${category === c.id ? 'bg-accent/15 border-accent/40 text-accent' : 'bg-white/5 border-white/10 text-ink-muted hover:text-ink'}`}>
                            <input type="radio" name="category" value={c.id} checked={category === c.id} onChange={() => setCategory(c.id)} className="sr-only" />
                            <i className={`bi ${c.icon}`} aria-hidden="true" />{c.label}
                        </label>
                    ))}
                </div>
            </fieldset>
            <div>
                <label htmlFor="support-subject" className={LABEL}>Subject</label>
                <input id="support-subject" className={FIELD} value={subject} maxLength={SUBJECT_MAX} required
                       onChange={e => setSubject(e.target.value.replace(/[\r\n]+/g, ' '))} placeholder="A short summary" />
            </div>
            <div>
                <label htmlFor="support-message" className={LABEL}>Message</label>
                <textarea id="support-message" className={`${FIELD} min-h-[140px]`} value={message} maxLength={MESSAGE_MAX} required
                          onChange={e => setMessage(e.target.value)} aria-describedby="support-message-hint"
                          placeholder="What happened? What did you expect? Steps to reproduce help a lot." />
                <p id="support-message-hint" className="text-xs text-ink-muted mt-1.5 flex justify-between gap-3">
                    <span>We attach the page you came from and your browser so we can reproduce issues.</span>
                    <span className="tabular-nums shrink-0">{msg.length}/{MESSAGE_MAX}</span>
                </p>
            </div>
            <div className="flex justify-end">
                <button type="submit" className={btn('primary')} disabled={!valid || busy}>
                    {busy ? <span className="spinner" aria-hidden="true" /> : <i className="bi bi-send" />}Send
                </button>
            </div>
        </form>
    );
}

function TicketCard({ t, index }) {
    const cat = categoryOf(t.category);
    return (
        <article className="glass rounded-3xl p-5" style={{ '--i': index }}>
            <div className="flex flex-wrap items-start justify-between gap-2">
                <div className="min-w-0">
                    <h3 className="font-semibold break-words">{t.subject}</h3>
                    <p className="text-xs text-ink-muted mt-0.5"><i className={`bi ${cat.icon}`} aria-hidden="true" /> {t.category_label} · sent {fmtDate(t.created_at)}</p>
                </div>
                <TicketStatusChip status={t.status} label={t.status_label} />
            </div>
            <p className="text-sm text-ink-muted mt-3 whitespace-pre-wrap break-words line-clamp-4">{t.message}</p>
            {t.staff_reply && (
                <div className="mt-4 rounded-2xl border border-emerald/30 bg-emerald/5 p-4">
                    <p className="text-xs font-semibold text-emerald flex items-center gap-1.5"><i className="bi bi-reply" />Reply from the StudyMate team · {timeAgo(t.replied_at)}</p>
                    <p className="text-sm mt-2 whitespace-pre-wrap break-words">{t.staff_reply}</p>
                </div>
            )}
        </article>
    );
}

export function SupportPage() {
    const [tickets, setTickets] = useState(null);
    const [error, setError] = useState('');

    const load = useCallback(async () => {
        setError('');
        try { setTickets(await getAll('/support/tickets/', 5)); } catch (err) { setError(err.message || 'Could not load your messages.'); setTickets([]); }
    }, []);
    useEffect(() => { load(); }, [load]);

    return (
        <div className="space-y-6">
            <header>
                <p className={EYEBROW}>Help &amp; feedback</p>
                <h1 className={H1}>How can we help?</h1>
                <p className="text-ink-muted mt-2">Report a problem, suggest an idea or ask about your account. Replies arrive by email and here.</p>
            </header>
            <div className="grid lg:grid-cols-5 gap-6 items-start">
                <div className="lg:col-span-2"><TicketForm onCreated={(t) => setTickets(list => [t, ...(list || [])])} /></div>
                <section className="lg:col-span-3 space-y-3" aria-labelledby="my-tickets">
                    <h2 id="my-tickets" className="font-display text-2xl font-semibold">Your messages</h2>
                    <ErrorNote error={error} onRetry={load} />
                    {tickets === null ? <LoadingSkeleton /> : tickets.length === 0 ? (
                        <EmptyState icon="bi-life-preserver" title="No messages yet" desc="Anything you send appears here with its status and our reply." />
                    ) : (
                        <div className="space-y-3 stagger">{tickets.map((t, i) => <TicketCard key={t.id} t={t} index={i} />)}</div>
                    )}
                </section>
            </div>
        </div>
    );
}
