// "Sync with your calendar": a compact card on the planner.  The secret iCalendar
// subscription link is never printed on the page: the card opens a dialog with the
// steps per calendar app, a Copy button and the webcal:// link (the raw address is
// only shown there if copying fails, so it can be selected by hand).
import React, { useEffect, useState } from 'react';
import { createPortal } from 'react-dom';
import { btn, FIELD, fmtDate, Modal, PANEL, PanelHeader, ui } from '../components/ui';
import { API } from '../lib/api';
import { t } from '../lib/i18n';
import './calendar.css';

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

const lastFetched = (feed) => (feed.last_accessed_at
    ? t('calendarSync.lastFetchedDate', { date: fmtDate(feed.last_accessed_at, { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' }) })
    : t('calendarSync.notFetchedByACalendar'));

function SyncDialog({ feed, onFeed, onClose }) {
    const [app, setApp] = useState('google');
    const [busy, setBusy] = useState(false);
    // Only when the clipboard refuses: the address in a field, selected, to copy by hand.
    const [manual, setManual] = useState(false);

    const copy = async () => {
        try {
            await navigator.clipboard.writeText(feed.url);
            ui.toast(t('calendarSync.calendarLinkCopied'), 'success');
        } catch (e) {
            setManual(true);
            setTimeout(() => { const input = document.getElementById('calendar-feed-url'); if (input) { input.focus(); input.select(); } }, 0);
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
        try { onFeed(await API.post('/calendar/feed/regenerate/')); setManual(false); ui.toast(t('calendarSync.newCalendarLinkCreatedUpdate'), 'success'); }
        catch (e) { ui.toast(e.message, 'error'); }
        finally { setBusy(false); }
    };

    const help = HELP[app];
    const helpLink = help.link ? help.link(feed) : null;
    // Rendered at the end of <body>: the page's own stacking contexts can never lift the sticky
    // header over the dialog's dimmed backdrop.
    return createPortal((
        <Modal title={t('calendarSync.syncTitle')} onClose={onClose} width="max-w-lg">
            <div className="space-y-5" data-testid="calendar-sync-dialog">
                <p className="text-sm text-ink-muted">{t('calendarSync.deadlinesDatedTasksAndExam')}</p>
                <div className="flex flex-col sm:flex-row gap-2">
                    <button type="button" onClick={copy} className={btn('primary', 'sm') + ' flex-1'}><i className="bi bi-clipboard" aria-hidden="true" />{t('calendarSync.copyCalendarLink')}</button>
                    <a href={feed.webcal_url} className={btn('ghost', 'sm') + ' flex-1'}><i className="bi bi-calendar-plus" aria-hidden="true" />{t('calendarSync.openInCalendarApp')}</a>
                </div>
                {manual && (
                    <div>
                        <label htmlFor="calendar-feed-url" className="sr-only">{t('calendarSync.calendarSubscriptionLink')}</label>
                        <input id="calendar-feed-url" readOnly value={feed.url} onFocus={e => e.target.select()} className={FIELD + ' text-xs font-mono py-2.5'} />
                    </div>
                )}
                <p className="text-[11px] text-ink-muted -mt-2"><i className="bi bi-shield-lock mr-1" aria-hidden="true" />{t('calendarSync.anyoneWithThisLinkCan')}</p>
                <div>
                    <div className="flex flex-wrap gap-2" role="group" aria-label={t('calendarSync.instructionsFor')}>
                        {APPS.map(([id, label, icon]) => (
                            <button key={id} type="button" aria-pressed={app === id} onClick={() => setApp(id)}
                                    className={`px-3 py-1.5 rounded-full text-xs font-medium border transition inline-flex items-center gap-1.5 ${app === id ? 'bg-accent/15 border-accent/40 cal-accent' : 'bg-white/5 border-white/10 text-ink-muted hover:text-ink'}`}>
                                <i className={`bi ${icon}`} aria-hidden="true" />{label}
                            </button>
                        ))}
                    </div>
                    <ol className="mt-3 space-y-1.5 text-sm list-decimal list-inside fade-in" key={app}>
                        {help.steps.map(s => <li key={s}>{s}</li>)}
                    </ol>
                    <p className="text-xs text-ink-muted mt-2">{help.note}</p>
                    {helpLink && <a href={helpLink.href} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-1 text-xs cal-accent hover:underline mt-2">{helpLink.label}<i className="bi bi-box-arrow-up-right" aria-hidden="true" /></a>}
                </div>
                <div className="flex flex-wrap items-center justify-between gap-3 pt-4 border-t border-white/10">
                    <p className="text-xs text-ink-muted">{lastFetched(feed)}</p>
                    <button type="button" onClick={regenerate} disabled={busy} className={btn('subtle', 'sm')}><i className="bi bi-arrow-repeat" aria-hidden="true" />{busy ? t('common.working') : t('calendarSync.regenerateLink')}</button>
                </div>
            </div>
        </Modal>
    ), document.body);
}

export function CalendarSyncCard() {
    const [feed, setFeed] = useState(null);
    const [error, setError] = useState('');
    const [open, setOpen] = useState(false);

    useEffect(() => {
        let alive = true;
        API.get('/calendar/feed/').then(f => { if (alive) setFeed(f); }).catch(e => { if (alive) setError(e.message); });
        return () => { alive = false; };
    }, []);

    const connected = feed && feed.last_accessed_at;
    // The dialog renders beside the card, not inside it: the card's glass (backdrop-filter) would
    // become the containing block of the dialog's fixed overlay.
    return (
        <>
        <section className={PANEL} aria-labelledby="calsync-h" data-testid="calendar-sync">
            <PanelHeader id="calsync-h" icon="bi-calendar2-week" title={t('calendarSync.syncTitle')} />
            <p className="text-sm text-ink-muted">{t('calendarSync.cardLine')}</p>
            {error && <p className="text-sm text-rose mt-3" role="alert">{error}</p>}
            {!feed && !error && <div className="h-9 mt-4 w-40 rounded-xl bg-white/5 animate-pulse" aria-label={t('calendarSync.loadingCalendarLink')} />}
            {feed && (
                <div className="mt-4 flex flex-wrap items-center gap-x-3 gap-y-2">
                    <button type="button" onClick={() => setOpen(true)} aria-haspopup="dialog" className={btn('ghost', 'sm')} data-testid="calendar-sync-open">
                        <i className="bi bi-link-45deg" aria-hidden="true" />{t('calendarSync.connect')}
                    </button>
                    <span className="text-xs text-ink-muted inline-flex items-center gap-1.5">
                        {connected && <i className="bi bi-check-circle-fill text-emerald" aria-hidden="true" />}{lastFetched(feed)}
                    </span>
                </div>
            )}
        </section>
        {open && feed && <SyncDialog feed={feed} onFeed={setFeed} onClose={() => setOpen(false)} />}
        </>
    );
}
