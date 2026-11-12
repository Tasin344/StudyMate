// Notification preferences: channels, quiet hours, timezone, push on this
// device and a test button.  Switches save immediately.
import React, { useEffect, useMemo, useState } from 'react';
import { FIELD, LABEL, btn, ui } from '../components/ui';
import { currentSubscription, disablePush, enablePush, permissionState, pushSupport, serverPushConfig } from './push';
import { Switch, announceChange, notificationsApi } from './shared';

const deviceTimezone = () => {
    try { return Intl.DateTimeFormat().resolvedOptions().timeZone || ''; } catch (e) { return ''; }
};

function allTimezones(current) {
    let zones = [];
    try { zones = Intl.supportedValuesOf('timeZone'); } catch (e) { zones = []; }
    const set = new Set(zones);
    [current, deviceTimezone(), 'UTC'].forEach((z) => { if (z) set.add(z); });
    return Array.from(set).sort();
}

function Card({ id, icon, title, desc, tone, i = 0, children }) {
    return (
        <section aria-labelledby={id} className="glass rounded-3xl p-5 md:p-6" style={{ '--i': i }}>
            <div className="flex items-start gap-4">
                <span className={`w-10 h-10 shrink-0 rounded-xl flex items-center justify-center ${tone}`} aria-hidden="true"><i className={`bi ${icon}`} /></span>
                <div className="min-w-0 flex-1">
                    <h2 id={id} className="font-display text-xl font-semibold">{title}</h2>
                    {desc && <p className="text-sm text-ink-muted mt-1">{desc}</p>}
                </div>
            </div>
            <div className="mt-3 divide-y divide-white/5">{children}</div>
        </section>
    );
}

function PushDevice({ prefs, onDevicesChanged }) {
    const support = pushSupport();
    const [state, setState] = useState({ loading: true, subscribed: false, serverKey: null, permission: permissionState() });
    const [busy, setBusy] = useState(false);

    useEffect(() => {
        let alive = true;
        Promise.all([currentSubscription(), serverPushConfig()]).then(([sub, key]) => {
            if (alive) setState({ loading: false, subscribed: !!sub, serverKey: key, permission: permissionState() });
        });
        return () => { alive = false; };
    }, []);

    const toggle = async () => {
        setBusy(true);
        try {
            if (state.subscribed) {
                await disablePush();
                ui.toast('Push turned off on this device', 'info');
            } else {
                await enablePush();
                ui.toast('Push is on for this device', 'success');
            }
            setState((s) => ({ ...s, subscribed: !s.subscribed, permission: permissionState() }));
            onDevicesChanged();
        } catch (e) {
            ui.toast(e.message || 'Could not change push on this device', 'error');
            setState((s) => ({ ...s, permission: permissionState() }));
        } finally {
            setBusy(false);
        }
    };

    let note = null;
    if (support === 'unsupported') note = 'This browser does not support push notifications. Reminders still arrive in the app and by email.';
    else if (support === 'insecure') note = 'Push needs a secure (https) connection.';
    else if (!state.loading && !state.serverKey) note = 'Push is not set up on this server yet. Reminders still arrive in the app and by email.';
    else if (state.permission === 'denied') note = 'Notifications are blocked for this site. Allow them in your browser settings, then try again.';
    const unavailable = support !== 'supported' || (!state.loading && !state.serverKey);

    return (
        <div className="py-3">
            <div className="flex flex-wrap items-center justify-between gap-3">
                <div className="min-w-0">
                    <p className="text-sm font-medium">This device</p>
                    <p className="text-xs text-ink-muted mt-0.5" aria-live="polite">
                        {state.loading ? 'Checking…' : state.subscribed ? 'Push is on for this browser.' : 'Push is off for this browser.'}
                        {prefs.push_devices > 0 && ` ${prefs.push_devices} ${prefs.push_devices === 1 ? 'device' : 'devices'} registered in total.`}
                    </p>
                </div>
                <button type="button" onClick={toggle} disabled={busy || state.loading || (unavailable && !state.subscribed) || (state.permission === 'denied' && !state.subscribed)}
                        className={btn(state.subscribed ? 'ghost' : 'primary', 'sm')}>
                    {busy ? <span className="spinner" aria-hidden="true" /> : <i className={`bi ${state.subscribed ? 'bi-bell-slash' : 'bi-phone-vibrate'}`} aria-hidden="true" />}
                    {state.subscribed ? 'Turn off on this device' : 'Enable push on this device'}
                </button>
            </div>
            {note && <p className="text-xs text-ink-muted mt-2 flex items-start gap-1.5"><i className="bi bi-info-circle mt-px" aria-hidden="true" />{note}</p>}
        </div>
    );
}

export function NotificationPreferences() {
    const [prefs, setPrefs] = useState(null);
    const [error, setError] = useState('');
    const [saved, setSaved] = useState('');
    const [quiet, setQuiet] = useState({ start: '22:00', end: '07:00' });
    const [testing, setTesting] = useState(false);
    const zones = useMemo(() => allTimezones(prefs && prefs.timezone), [prefs && prefs.timezone]);

    const load = async () => {
        try {
            const data = await notificationsApi.preferences();
            if (!data) return;
            setPrefs(data);
            if (data.quiet_hours_start) setQuiet({ start: data.quiet_hours_start, end: data.quiet_hours_end });
        } catch (e) {
            setError(e.message || 'Could not load your preferences.');
        }
    };
    useEffect(() => { load(); }, []);

    const save = async (patch) => {
        const before = prefs;
        // The device timezone goes along with the first save while the
        // preference still follows the device.
        const tz = deviceTimezone();
        const body = { ...patch };
        if (prefs.timezone_auto && !('timezone' in body) && tz && tz !== prefs.timezone) body.timezone = tz;
        setPrefs({ ...prefs, ...body });
        try {
            const data = await notificationsApi.savePreferences(body);
            if (data) setPrefs(data);
            setSaved('Saved');
            setTimeout(() => setSaved(''), 1800);
        } catch (e) {
            setPrefs(before);
            ui.toast(e.message || 'Could not save', 'error');
        }
    };

    const sendTest = async () => {
        setTesting(true);
        try {
            const res = await notificationsApi.sendTest();
            if (!res) return;
            const parts = ['in the app'];
            if (res.push === 'sent') parts.push('as a push');
            if (res.email === 'sent') parts.push('by email');
            ui.toast(`Test sent ${parts.join(', ')}`, 'success');
            announceChange();
        } catch (e) {
            ui.toast(e.message || 'Could not send a test notification', 'error');
        } finally {
            setTesting(false);
        }
    };

    if (error) return <p role="alert" className="glass rounded-3xl p-5 text-rose text-sm">{error}</p>;
    if (!prefs) return <div className="space-y-4" aria-label="Loading">{[0, 1, 2].map((i) => <div key={i} className="h-32 rounded-3xl bg-white/5 animate-pulse" />)}</div>;

    const quietOn = !!prefs.quiet_hours_start;
    const device = deviceTimezone();

    return (
        <div className="space-y-5 stagger">
            <p className="sr-only" role="status" aria-live="polite">{saved}</p>
            {!prefs.email_verified && (
                <p className="glass rounded-2xl px-4 py-3 text-sm flex items-start gap-2" style={{ '--i': 0 }}>
                    <i className="bi bi-envelope-exclamation text-accent mt-0.5" aria-hidden="true" />
                    <span>Emails are only sent to verified addresses. <a href="#/settings" className="text-accent underline underline-offset-2">Verify your email</a> to get reminders and the weekly summary.</span>
                </p>
            )}

            <Card id="np-reminders" i={1} icon="bi-alarm" tone="bg-accent/15 text-accent" title="Deadline reminders"
                  desc="24 hours and 1 hour before deadlines, assignments and tasks are due.">
                <Switch id="np-email-deadlines" label="Email reminders" checked={prefs.email_deadline_reminders}
                        onChange={(v) => save({ email_deadline_reminders: v })} />
                <Switch id="np-push-deadlines" label="Push reminders" desc="On the devices where you enabled push."
                        checked={prefs.push_deadline_reminders} onChange={(v) => save({ push_deadline_reminders: v })} />
            </Card>

            <Card id="np-study" i={2} icon="bi-stars" tone="bg-violet/15 text-violet" title="Study nudges"
                  desc="Gentle prompts to keep your streak going.">
                <Switch id="np-review" label="Daily review nudge" desc="Around 08:00 when flashcards are due (inbox and push)."
                        checked={prefs.daily_review_nudge} onChange={(v) => save({ daily_review_nudge: v })} />
                <Switch id="np-weekly" label="Weekly progress email" desc="Sunday evening: quizzes, scores, study time, streak and what is due next."
                        checked={prefs.weekly_progress_email} onChange={(v) => save({ weekly_progress_email: v })} />
                <Switch id="np-inapp" label="Unread badges in the app" desc="When off, new notifications arrive already read."
                        checked={prefs.in_app} onChange={(v) => save({ in_app: v })} />
            </Card>

            <Card id="np-quiet" i={3} icon="bi-moon-stars" tone="bg-emerald/15 text-emerald" title="Quiet hours & timezone"
                  desc="During quiet hours email and push wait until the morning; the inbox still updates.">
                <Switch id="np-quiet-on" label="Quiet hours" checked={quietOn}
                        onChange={(v) => save(v ? { quiet_hours_start: quiet.start, quiet_hours_end: quiet.end } : { quiet_hours_start: null, quiet_hours_end: null })} />
                {quietOn && (
                    <form className="py-3 grid grid-cols-2 gap-3 items-end sm:grid-cols-[1fr_1fr_auto]"
                          onSubmit={(e) => { e.preventDefault(); save({ quiet_hours_start: quiet.start, quiet_hours_end: quiet.end }); }}>
                        <div>
                            <label htmlFor="np-quiet-start" className={LABEL}>From</label>
                            <input id="np-quiet-start" type="time" required className={FIELD} value={quiet.start}
                                   onChange={(e) => setQuiet({ ...quiet, start: e.target.value })} />
                        </div>
                        <div>
                            <label htmlFor="np-quiet-end" className={LABEL}>Until</label>
                            <input id="np-quiet-end" type="time" required className={FIELD} value={quiet.end}
                                   onChange={(e) => setQuiet({ ...quiet, end: e.target.value })} />
                        </div>
                        <button type="submit" className={`${btn('ghost', 'md')} col-span-2 sm:col-span-1`}
                                disabled={quiet.start === prefs.quiet_hours_start && quiet.end === prefs.quiet_hours_end}>Save hours</button>
                    </form>
                )}
                <Switch id="np-tz-auto" label="Use this device's timezone" desc={device ? `Detected: ${device}` : undefined}
                        checked={prefs.timezone_auto}
                        onChange={(v) => save(v && device ? { timezone_auto: true, timezone: device } : { timezone_auto: v })} />
                <div className="py-3">
                    <label htmlFor="np-tz" className={LABEL}>Timezone</label>
                    <select id="np-tz" className={FIELD} value={prefs.timezone} disabled={prefs.timezone_auto}
                            onChange={(e) => save({ timezone: e.target.value, timezone_auto: false })}>
                        {zones.map((z) => <option key={z} value={z}>{z.replace(/_/g, ' ')}</option>)}
                    </select>
                    <p className="text-xs text-ink-muted mt-1.5">Reminders, the morning nudge and the weekly email follow this timezone.</p>
                </div>
            </Card>

            <Card id="np-push" i={4} icon="bi-phone" tone="bg-white/10 text-ink" title="Push on this device"
                  desc="Get reminders even when StudyMate is closed.">
                <PushDevice prefs={prefs} onDevicesChanged={load} />
                <div className="py-3 flex flex-wrap items-center justify-between gap-3">
                    <p className="text-sm text-ink-muted">Check that everything arrives where you expect.</p>
                    <button type="button" onClick={sendTest} disabled={testing} className={btn('subtle', 'sm')}>
                        {testing ? <span className="spinner" aria-hidden="true" /> : <i className="bi bi-send" aria-hidden="true" />}Send test notification
                    </button>
                </div>
            </Card>
        </div>
    );
}
