// Staff console - Announcements tab: send a message to every student's notification inbox
// (POST /api/staff/announcements/) and see what was sent before. In-app only: no email or push.
import React, { useCallback, useEffect, useState } from 'react';
import { FIELD, FilterChips, LABEL, LoadingSkeleton, PANEL, PanelHeader, btn, ui } from '../components/ui';
import { API } from '../lib/api';
import { ErrorNote, fmtDateTime, fmtNum } from './shared';

const AUDIENCES = [
    { id: 'students', label: 'All students' },
    { id: 'everyone', label: 'Everyone (incl. staff)' },
];
// Pages an announcement can link to (optional).
const LINKS = [
    ['', 'No link'], ['#/', 'Dashboard'], ['#/courses', 'Courses'], ['#/planner', 'Planner'],
    ['#/quizzes', 'Quizzes'], ['#/forecast', 'Exam forecast'], ['#/support', 'Help & feedback'],
];
const TITLE_MAX = 120;
const BODY_MAX = 1000;

export function AnnouncementsTab() {
    const [title, setTitle] = useState('');
    const [body, setBody] = useState('');
    const [audience, setAudience] = useState('students');
    const [url, setUrl] = useState('');
    const [sending, setSending] = useState(false);
    const [sent, setSent] = useState(null);
    const [error, setError] = useState('');

    const load = useCallback(async () => {
        setError('');
        try { setSent((await API.get('/staff/announcements/')).results); } catch (err) { setError(err.message || 'Could not load announcements.'); }
    }, []);
    useEffect(() => { load(); }, [load]);

    const send = async (e) => {
        e.preventDefault();
        if (!title.trim() || sending) return;
        const who = audience === 'students' ? 'every student' : 'everyone, staff included';
        const ok = await ui.confirm({ title: 'Send this announcement?', body: `“${title.trim()}” goes to the notification inbox of ${who}. It cannot be taken back.`, confirmLabel: 'Send' });
        if (!ok) return;
        setSending(true);
        try {
            const res = await API.post('/staff/announcements/', { title: title.trim(), body: body.trim(), audience, url });
            ui.toast(res.detail, 'success');
            setSent(cur => [res.announcement, ...(cur || [])]);
            setTitle(''); setBody(''); setUrl('');
        } catch (err) {
            ui.toast(err.message || 'The announcement could not be sent.', 'error');
        } finally {
            setSending(false);
        }
    };

    return (
        <div className="grid xl:grid-cols-[minmax(0,1fr)_minmax(0,1fr)] gap-6 items-start">
            <form className={PANEL} onSubmit={send} aria-labelledby="announce-title">
                <PanelHeader id="announce-title" icon="bi-megaphone" title="New announcement" />
                <p className="text-sm text-ink-muted -mt-2 mb-4">It appears in each student's notification bell. No email is sent.</p>
                <label className={LABEL} htmlFor="announce-heading">Title</label>
                <input id="announce-heading" className={FIELD} maxLength={TITLE_MAX} value={title} onChange={e => setTitle(e.target.value)}
                       placeholder="e.g. Final exam timetable is out" required />
                <p className="mt-1 mb-4 text-[11px] text-ink-muted text-right tabular-nums">{title.length}/{TITLE_MAX}</p>
                <label className={LABEL} htmlFor="announce-body">Message (optional)</label>
                <textarea id="announce-body" className={FIELD + ' min-h-[110px]'} maxLength={BODY_MAX} value={body} onChange={e => setBody(e.target.value)}
                          placeholder="What students need to know" />
                <p className="mt-1 mb-4 text-[11px] text-ink-muted text-right tabular-nums">{body.length}/{BODY_MAX}</p>
                <p className={LABEL}>Send to</p>
                <FilterChips options={AUDIENCES} value={audience} onChange={setAudience} />
                <label className={LABEL + ' mt-4'} htmlFor="announce-link">Opens</label>
                <select id="announce-link" className={FIELD} value={url} onChange={e => setUrl(e.target.value)}>
                    {LINKS.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
                </select>
                <button type="submit" className={btn('primary') + ' mt-5 w-full sm:w-auto'} disabled={!title.trim() || sending}>
                    {sending ? <span className="spinner" aria-hidden="true" /> : <i className="bi bi-send" />}Send announcement
                </button>
            </form>

            <section className={PANEL} aria-labelledby="announce-history">
                <PanelHeader id="announce-history" icon="bi-clock-history" title="Sent" count={sent ? sent.length : null} />
                <ErrorNote error={error} onRetry={load} />
                {!sent && !error ? <LoadingSkeleton /> : sent && sent.length === 0 ? (
                    <p className="text-sm text-ink-muted py-6 text-center">Nothing sent yet. Announcements you send appear here, with how many people they reached.</p>
                ) : (
                    <ul className="space-y-3" data-testid="announcement-list">
                        {(sent || []).map(a => (
                            <li key={a.id} className="rounded-2xl bg-white/5 p-4">
                                <p className="font-medium break-words">{a.title}</p>
                                {a.body && <p className="mt-1 text-sm text-ink-muted whitespace-pre-line break-words">{a.body}</p>}
                                <p className="mt-2 text-xs text-ink-muted">
                                    {a.audience_label} · {fmtNum(a.recipients)} {a.recipients === 1 ? 'person' : 'people'} · {a.created_by || 'unknown'} · {fmtDateTime(a.created_at)}
                                    {a.url && <> · opens <span className="font-mono">{a.url}</span></>}
                                </p>
                            </li>
                        ))}
                    </ul>
                )}
            </section>
        </div>
    );
}
