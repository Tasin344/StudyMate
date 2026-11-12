// "Calendar sync" card: the user's secret iCalendar subscription link.
import React, { useEffect, useState } from 'react';
import { FIELD, btn, fmtDate, ui } from '../components/ui';
import { API } from '../lib/api';
import { t } from '../lib/i18n';

const APPS = [['google', 'Google', 'bi-google'], ['apple', 'Apple', 'bi-apple'], ['outlook', 'Outlook', 'bi-microsoft']];

const HELP = {
    google: {
        get steps() { return [t('calendarSync.google1'), t('calendarSync.google2'), t('calendarSync.google3')]; },
        get note() { return t('calendarSync.googleRefreshesSubscribedCalendarsEvery'); },
        link: (feed) => ({ href: 'https://calendar.google.com/calendar/r?cid=' + encodeURIComponent(feed.webcal_url), label: t('calendarSync.openGoogleCalendar') }),
    },
    apple: {
        get steps() { return [t('calendarSync.apple1'), t('calendarSync.apple2'), t('calendarSync.apple3')]; },
        get note() { return t('calendarSync.onIphoneYouCanAlso'); },
        link: null,
    },
    outlook: {
        get steps() { return [t('calendarSync.outlook1'), t('calendarSync.outlook2'), t('calendarSync.outlook3')]; },
        get note() { return t('calendarSync.inOutlookForWindowsUse'); },
        link: (feed) => ({ href: 'https://outlook.live.com/calendar/0/addfromweb?name=StudyMate&url=' + encodeURIComponent(feed.url), label: t('calendarSync.openOutlook') }),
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
            ui.toast(t('calendarSync.calendarLinkCopied'), 'success');
        } catch (e) {
            const input = document.getElementById('calendar-feed-url');
            if (input) { input.focus(); input.select(); }
            ui.toast(t('calendarSync.couldNotCopyAutomaticallyThe'), 'error');
        }
    };

    const regenerate = async () => {
        const ok = await ui.confirm({
            title: t('calendarSync.regenerateCalendarLink'),
            body: t('calendarSync.theCurrentLinkStopsWorking'),
            confirmLabel: t('calendarSync.regenerateLink'), danger: true,
        });
        if (!ok) return;
        setBusy(true);
        try { setFeed(await API.post('/calendar/feed/regenerate/')); ui.toast(t('calendarSync.newCalendarLinkCreatedUpdate'), 'success'); }
        catch (e) { ui.toast(e.message, 'error'); }
        finally { setBusy(false); }
    };

    const help = HELP[app];
    const helpLink = feed && help.link ? help.link(feed) : null;
    return (
        <section className="glass rounded-3xl p-5" aria-labelledby="calsync-h">
            <div className="flex items-center gap-2 mb-1">
                <i className="bi bi-calendar2-week text-accent" aria-hidden="true" />
                <h2 id="calsync-h" className="font-display text-lg font-semibold">{t('calendarSync.calendarSync')}</h2>
            </div>
            <p className="text-sm text-ink-muted mb-4">{t('calendarSync.deadlinesDatedTasksAndExam')}</p>
            {error && <p className="text-sm text-rose" role="alert">{error}</p>}
            {!feed && !error && <div className="h-11 rounded-xl bg-white/5 animate-pulse" aria-label={t('calendarSync.loadingCalendarLink')} />}
            {feed && (
                <div className="space-y-4">
                    <div>
                        <label htmlFor="calendar-feed-url" className="sr-only">{t('calendarSync.calendarSubscriptionLink')}</label>
                        <div className="flex gap-2">
                            <input id="calendar-feed-url" readOnly value={feed.url} onFocus={e => e.target.select()} className={FIELD + ' text-xs font-mono py-2.5'} />
                            <button type="button" onClick={copy} aria-label={t('calendarSync.copyCalendarLink')} className={btn('ghost', 'sm')}><i className="bi bi-clipboard" />{t('common.copy')}</button>
                        </div>
                        <p className="text-[11px] text-ink-muted mt-2"><i className="bi bi-shield-lock mr-1" aria-hidden="true" />{t('calendarSync.anyoneWithThisLinkCan')}</p>
                    </div>
                    <a href={feed.webcal_url} className={btn('primary', 'sm') + ' w-full'}><i className="bi bi-calendar-plus" />{t('calendarSync.openInCalendarApp')}</a>
                    <div>
                        <div className="flex flex-wrap gap-2" role="group" aria-label={t('calendarSync.instructionsFor')}>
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
                        <p className="text-xs text-ink-muted">{feed.last_accessed_at ? t('calendarSync.lastFetchedDate', { date: fmtDate(feed.last_accessed_at, { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' }) }) : t('calendarSync.notFetchedByACalendar')}</p>
                        <button type="button" onClick={regenerate} disabled={busy} className={btn('subtle', 'sm')}><i className="bi bi-arrow-repeat" />{busy ? t('common.working') : t('calendarSync.regenerateLink')}</button>
                    </div>
                </div>
            )}
        </section>
    );
}
