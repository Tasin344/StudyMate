// Notification preferences: channels, quiet hours, timezone, push on this
// device and a test button.  Switches save immediately.
import React, { useEffect, useMemo, useState } from 'react';
import { FIELD, LABEL, btn, ui } from '../components/ui';
import { currentSubscription, disablePush, enablePush, permissionState, pushSupport, serverPushConfig } from './push';
import { Switch, announceChange, notificationsApi } from './shared';
import { t } from '../lib/i18n';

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
                ui.toast(t('preferences.pushTurnedOffOnThis'), 'info');
            } else {
                await enablePush();
                ui.toast(t('preferences.pushIsOnForThis'), 'success');
            }
            setState((s) => ({ ...s, subscribed: !s.subscribed, permission: permissionState() }));
            onDevicesChanged();
        } catch (e) {
            ui.toast(e.message || t('preferences.couldNotChangePushOn'), 'error');
            setState((s) => ({ ...s, permission: permissionState() }));
        } finally {
            setBusy(false);
        }
    };

    let note = null;
    if (support === 'unsupported') note = t('preferences.thisBrowserDoesNotSupport');
    else if (support === 'insecure') note = t('common.pushNeedsASecureHttps');
    else if (!state.loading && !state.serverKey) note = t('preferences.pushIsNotSetUp');
    else if (state.permission === 'denied') note = t('preferences.notificationsAreBlockedForThis');
    const unavailable = support !== 'supported' || (!state.loading && !state.serverKey);

    return (
        <div className="py-3">
            <div className="flex flex-wrap items-center justify-between gap-3">
                <div className="min-w-0">
                    <p className="text-sm font-medium">{t('common.thisDevice')}</p>
                    <p className="text-xs text-ink-muted mt-0.5" aria-live="polite">
                        {state.loading ? t('preferences.checking') : state.subscribed ? t('preferences.pushIsOnForThis2') : t('preferences.pushIsOffForThis')}
                        {prefs.push_devices > 0 && t('preferences.devicesRegistered', { count: prefs.push_devices })}
                    </p>
                </div>
                <button type="button" onClick={toggle} disabled={busy || state.loading || (unavailable && !state.subscribed) || (state.permission === 'denied' && !state.subscribed)}
                        className={btn(state.subscribed ? 'ghost' : 'primary', 'sm')}>
                    {busy ? <span className="spinner" aria-hidden="true" /> : <i className={`bi ${state.subscribed ? 'bi-bell-slash' : 'bi-phone-vibrate'}`} aria-hidden="true" />}
                    {state.subscribed ? t('preferences.turnOffOnThisDevice') : t('preferences.enablePushOnThisDevice')}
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
            setError(e.message || t('preferences.couldNotLoadYourPreferences'));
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
            setSaved(t('common.saved'));
            setTimeout(() => setSaved(''), 1800);
        } catch (e) {
            setPrefs(before);
            ui.toast(e.message || t('preferences.couldNotSave'), 'error');
        }
    };

    const sendTest = async () => {
        setTesting(true);
        try {
            const res = await notificationsApi.sendTest();
            if (!res) return;
            const parts = [t('preferences.inTheApp')];
            if (res.push === 'sent') parts.push(t('preferences.asAPush'));
            if (res.email === 'sent') parts.push(t('preferences.byEmail'));
            ui.toast(t('preferences.testSentParts', { parts: parts.join(', ') }), 'success');
            announceChange();
        } catch (e) {
            ui.toast(e.message || t('preferences.couldNotSendATest'), 'error');
        } finally {
            setTesting(false);
        }
    };

    if (error) return <p role="alert" className="glass rounded-3xl p-5 text-rose text-sm">{error}</p>;
    if (!prefs) return <div className="space-y-4" aria-label={t('common.loading')}>{[0, 1, 2].map((i) => <div key={i} className="h-32 rounded-3xl bg-white/5 animate-pulse" />)}</div>;

    const quietOn = !!prefs.quiet_hours_start;
    const device = deviceTimezone();

    return (
        <div className="space-y-5 stagger">
            <p className="sr-only" role="status" aria-live="polite">{saved}</p>
            {!prefs.email_verified && (
                <p className="glass rounded-2xl px-4 py-3 text-sm flex items-start gap-2" style={{ '--i': 0 }}>
                    <i className="bi bi-envelope-exclamation text-accent mt-0.5" aria-hidden="true" />
                    <span>{t('preferences.verifyToGetEmails', { link: <a href="#/settings" className="text-accent underline underline-offset-2">{t('preferences.verifyYourEmail')}</a> })}</span>
                </p>
            )}

            <Card id="np-reminders" i={1} icon="bi-alarm" tone="bg-accent/15 text-accent" title={t('preferences.deadlineReminders')}
                  desc={t('preferences.n24HoursAnd1Hour')}>
                <Switch id="np-email-deadlines" label={t('preferences.emailReminders')} checked={prefs.email_deadline_reminders}
                        onChange={(v) => save({ email_deadline_reminders: v })} />
                <Switch id="np-push-deadlines" label={t('preferences.pushReminders')} desc={t('preferences.onTheDevicesWhereYou')}
                        checked={prefs.push_deadline_reminders} onChange={(v) => save({ push_deadline_reminders: v })} />
            </Card>

            <Card id="np-study" i={2} icon="bi-stars" tone="bg-violet/15 text-violet" title={t('preferences.studyNudges')}
                  desc={t('preferences.gentlePromptsToKeepYour')}>
                <Switch id="np-review" label={t('preferences.dailyReviewNudge')} desc={t('preferences.around0800WhenFlashcards')}
                        checked={prefs.daily_review_nudge} onChange={(v) => save({ daily_review_nudge: v })} />
                <Switch id="np-weekly" label={t('preferences.weeklyProgressEmail')} desc={t('preferences.sundayEveningQuizzesScoresStudy')}
                        checked={prefs.weekly_progress_email} onChange={(v) => save({ weekly_progress_email: v })} />
                <Switch id="np-inapp" label={t('preferences.unreadBadgesInTheApp')} desc={t('preferences.whenOffNewNotificationsArrive')}
                        checked={prefs.in_app} onChange={(v) => save({ in_app: v })} />
            </Card>

            <Card id="np-quiet" i={3} icon="bi-moon-stars" tone="bg-emerald/15 text-emerald" title={t('preferences.quietHoursTimezone')}
                  desc={t('preferences.duringQuietHoursEmailAnd')}>
                <Switch id="np-quiet-on" label={t('preferences.quietHours')} checked={quietOn}
                        onChange={(v) => save(v ? { quiet_hours_start: quiet.start, quiet_hours_end: quiet.end } : { quiet_hours_start: null, quiet_hours_end: null })} />
                {quietOn && (
                    <form className="py-3 grid grid-cols-2 gap-3 items-end sm:grid-cols-[1fr_1fr_auto]"
                          onSubmit={(e) => { e.preventDefault(); save({ quiet_hours_start: quiet.start, quiet_hours_end: quiet.end }); }}>
                        <div>
                            <label htmlFor="np-quiet-start" className={LABEL}>{t('preferences.from')}</label>
                            <input id="np-quiet-start" type="time" required className={FIELD} value={quiet.start}
                                   onChange={(e) => setQuiet({ ...quiet, start: e.target.value })} />
                        </div>
                        <div>
                            <label htmlFor="np-quiet-end" className={LABEL}>{t('preferences.until')}</label>
                            <input id="np-quiet-end" type="time" required className={FIELD} value={quiet.end}
                                   onChange={(e) => setQuiet({ ...quiet, end: e.target.value })} />
                        </div>
                        <button type="submit" className={`${btn('ghost', 'md')} col-span-2 sm:col-span-1`}
                                disabled={quiet.start === prefs.quiet_hours_start && quiet.end === prefs.quiet_hours_end}>{t('preferences.saveHours')}</button>
                    </form>
                )}
                <Switch id="np-tz-auto" label={t('preferences.useThisDeviceSTimezone')} desc={device ? t('preferences.detectedDevice', { device }) : undefined}
                        checked={prefs.timezone_auto}
                        onChange={(v) => save(v && device ? { timezone_auto: true, timezone: device } : { timezone_auto: v })} />
                <div className="py-3">
                    <label htmlFor="np-tz" className={LABEL}>{t('preferences.timezone')}</label>
                    <select id="np-tz" className={FIELD} value={prefs.timezone} disabled={prefs.timezone_auto}
                            onChange={(e) => save({ timezone: e.target.value, timezone_auto: false })}>
                        {zones.map((z) => <option key={z} value={z}>{z.replace(/_/g, ' ')}</option>)}
                    </select>
                    <p className="text-xs text-ink-muted mt-1.5">{t('preferences.remindersTheMorningNudgeAnd')}</p>
                </div>
            </Card>

            <Card id="np-push" i={4} icon="bi-phone" tone="bg-white/10 text-ink" title={t('preferences.pushOnThisDevice')}
                  desc={t('preferences.getRemindersEvenWhenStudymate')}>
                <PushDevice prefs={prefs} onDevicesChanged={load} />
                <div className="py-3 flex flex-wrap items-center justify-between gap-3">
                    <p className="text-sm text-ink-muted">{t('preferences.checkThatEverythingArrivesWhere')}</p>
                    <button type="button" onClick={sendTest} disabled={testing} className={btn('subtle', 'sm')}>
                        {testing ? <span className="spinner" aria-hidden="true" /> : <i className="bi bi-send" aria-hidden="true" />}{t('preferences.sendTestNotification')}
                    </button>
                </div>
            </Card>
        </div>
    );
}
