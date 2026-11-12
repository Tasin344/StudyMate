// "Calendar sync" card: the user's secret iCalendar subscription link.
import React, { useEffect, useState } from 'react';
import { FIELD, btn, fmtDate, ui } from '../components/ui';
import { API } from '../lib/api';

const APPS = [['google', 'Google', 'bi-google'], ['apple', 'Apple', 'bi-apple'], ['outlook', 'Outlook', 'bi-microsoft']];

const HELP = {
    google: {
        steps: ['Open Google Calendar on the web.', 'Next to "Other calendars", choose + and then "From URL".', 'Paste the link and choose "Add calendar".'],
        note: 'Google refreshes subscribed calendars every few hours.',
        link: (feed) => ({ href: 'https://calendar.google.com/calendar/r?cid=' + encodeURIComponent(feed.webcal_url), label: 'Open Google Calendar' }),
    },
    apple: {
        steps: ['On iPhone, iPad or Mac choose "Open in calendar app" below.', 'Or in Calendar on a Mac: File, New Calendar Subscription, then paste the link.', 'Set "Auto-refresh" to every hour.'],
        note: 'On iPhone you can also go to Settings, Calendar, Accounts, Add Subscribed Calendar.',
        link: null,
    },
    outlook: {
        steps: ['In Outlook on the web open the calendar.', 'Choose "Add calendar", then "Subscribe from web".', 'Paste the link, name it StudyMate and import.'],
        note: 'In Outlook for Windows use Add calendar, From Internet.',
        link: (feed) => ({ href: 'https://outlook.live.com/calendar/0/addfromweb?name=StudyMate&url=' + encodeURIComponent(feed.url), label: 'Open Outlook' }),
    },
};

export function CalendarSyncCard() {
    const [feed, setFeed] = useState(null);
    const [error, setError] = useState('');
    const [busy, setBusy] = useState(false);
    const [app, setApp] = useState('google');

    useEffect(() => {
        let alive = true;
        API.get('/calendar/feed/').then(f => { if (alive) setFeed(f); }).catch(e => { if (alive) setError(e.message); });
        return () => { alive = false; };
    }, []);

    const copy = async () => {
        try {
            await navigator.clipboard.writeText(feed.url);
            ui.toast('Calendar link copied.', 'success');
        } catch (e) {
            const input = document.getElementById('calendar-feed-url');
            if (input) { input.focus(); input.select(); }
            ui.toast('Could not copy automatically. The link is selected, press Ctrl+C to copy it.', 'error');
        }
    };

    const regenerate = async () => {
        const ok = await ui.confirm({
            title: 'Regenerate calendar link?',
            body: 'The current link stops working immediately. Calendars subscribed to it stop updating until you add the new link.',
            confirmLabel: 'Regenerate link', danger: true,
        });
        if (!ok) return;
        setBusy(true);
        try { setFeed(await API.post('/calendar/feed/regenerate/')); ui.toast('New calendar link created. Update your calendar apps.', 'success'); }
        catch (e) { ui.toast(e.message, 'error'); }
        finally { setBusy(false); }
    };

    const help = HELP[app];
    const helpLink = feed && help.link ? help.link(feed) : null;
    return (
        <section className="glass rounded-3xl p-5" aria-labelledby="calsync-h">
            <div className="flex items-center gap-2 mb-1">
                <i className="bi bi-calendar2-week text-accent" aria-hidden="true" />
                <h2 id="calsync-h" className="font-display text-lg font-semibold">Calendar sync</h2>
            </div>
            <p className="text-sm text-ink-muted mb-4">Deadlines, dated tasks and exam-prep days in Google, Apple or Outlook calendar.</p>
            {error && <p className="text-sm text-rose" role="alert">{error}</p>}
            {!feed && !error && <div className="h-11 rounded-xl bg-white/5 animate-pulse" aria-label="Loading calendar link" />}
            {feed && (
                <div className="space-y-4">
                    <div>
                        <label htmlFor="calendar-feed-url" className="sr-only">Calendar subscription link</label>
                        <div className="flex gap-2">
                            <input id="calendar-feed-url" readOnly value={feed.url} onFocus={e => e.target.select()} className={FIELD + ' text-xs font-mono py-2.5'} />
                            <button type="button" onClick={copy} aria-label="Copy calendar link" className={btn('ghost', 'sm')}><i className="bi bi-clipboard" />Copy</button>
                        </div>
                        <p className="text-[11px] text-ink-muted mt-2"><i className="bi bi-shield-lock mr-1" aria-hidden="true" />Anyone with this link can see your schedule. Keep it private.</p>
                    </div>
                    <a href={feed.webcal_url} className={btn('primary', 'sm') + ' w-full'}><i className="bi bi-calendar-plus" />Open in calendar app</a>
                    <div>
                        <div className="flex flex-wrap gap-2" role="group" aria-label="Instructions for">
                            {APPS.map(([id, label, icon]) => (
                                <button key={id} type="button" aria-pressed={app === id} onClick={() => setApp(id)}
                                        className={`px-3 py-1.5 rounded-full text-xs font-medium border transition inline-flex items-center gap-1.5 ${app === id ? 'bg-accent/15 border-accent/40 text-accent' : 'bg-white/5 border-white/10 text-ink-muted hover:text-ink'}`}>
                                    <i className={`bi ${icon}`} aria-hidden="true" />{label}
                                </button>
                            ))}
                        </div>
                        <ol className="mt-3 space-y-1.5 text-sm list-decimal list-inside fade-in" key={app}>
                            {help.steps.map(s => <li key={s}>{s}</li>)}
                        </ol>
                        <p className="text-xs text-ink-muted mt-2">{help.note}</p>
                        {helpLink && <a href={helpLink.href} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-1 text-xs text-accent hover:underline mt-2">{helpLink.label}<i className="bi bi-box-arrow-up-right" aria-hidden="true" /></a>}
                    </div>
                    <div className="flex items-center justify-between gap-3 pt-3 border-t border-white/10">
                        <p className="text-xs text-ink-muted">{feed.last_accessed_at ? `Last fetched ${fmtDate(feed.last_accessed_at, { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' })}` : 'Not fetched by a calendar app yet.'}</p>
                        <button type="button" onClick={regenerate} disabled={busy} className={btn('subtle', 'sm')}><i className="bi bi-arrow-repeat" />{busy ? 'Working…' : 'Regenerate link'}</button>
                    </div>
                </div>
            )}
        </section>
    );
}
