import React, { useEffect, useState } from 'react';
import { LanguageSwitcher } from '../components/LanguageSwitcher';
import { EYEBROW, FIELD, H1, LABEL, btn, fmtDate, ui } from '../components/ui';
import { API } from '../lib/api';
import { call, fieldErrors, toastAfterRender } from './http';
import { FieldError, FormError } from './PublicFrame';
import { resendVerification } from './VerifyEmail';
import { Switch } from '../notifications/shared';
import { t } from '../lib/i18n';

function Card({ id, icon, title, desc, tone = 'accent', children }) {
    const tones = { accent: 'bg-accent/15 text-accent', violet: 'bg-violet/15 text-violet', emerald: 'bg-emerald/15 text-emerald', rose: 'bg-rose/15 text-rose' };
    return (
        <section aria-labelledby={id} className={`glass rounded-3xl p-5 md:p-6 ${tone === 'rose' ? 'border border-rose/25' : ''}`}>
            <div className="flex items-start gap-4">
                <span className={`w-10 h-10 shrink-0 rounded-xl flex items-center justify-center ${tones[tone]}`}><i className={`bi ${icon}`} /></span>
                <div className="min-w-0 flex-1">
                    <h2 id={id} className="font-display text-xl font-semibold">{title}</h2>
                    {desc && <p className="text-sm text-ink-muted mt-1">{desc}</p>}
                </div>
            </div>
            <div className="mt-5">{children}</div>
        </section>
    );
}

// Signing out (password change, account deletion) swaps the whole app tree.
function signOutLocally(setUser, message) {
    API.clearToken();
    if (setUser) setUser(null);
    window.location.hash = '#/login';
    toastAfterRender(ui, message);
}

function EmailCard({ user }) {
    const [busy, setBusy] = useState(false);
    const verified = !!(user && user.email_verified);
    return (
        <Card id="st-email" icon="bi-envelope" title={t('settings.emailAddress')} desc={t('settings.usedToRecoverYourAccount')}>
            <div className="flex flex-col sm:flex-row sm:items-center gap-3 justify-between">
                <p className="text-sm break-all">
                    <span className="font-medium">{user && user.email}</span>{' '}
                    {verified
                        ? <span className="inline-flex items-center gap-1 ml-1 px-2 py-0.5 rounded-md text-[11px] font-medium bg-emerald/10 text-emerald"><i className="bi bi-patch-check-fill" />{t('settings.verified')}</span>
                        : <span className="inline-flex items-center gap-1 ml-1 px-2 py-0.5 rounded-md text-[11px] font-medium bg-accent/10 text-accent"><i className="bi bi-exclamation-circle" />{t('settings.notVerified')}</span>}
                </p>
                <div className="flex gap-2">
                    {!verified && (
                        <button type="button" disabled={busy} className={btn('primary', 'sm')}
                                onClick={async () => { setBusy(true); await resendVerification(user); setBusy(false); }}>
                            {busy ? t('common.sending') : t('settings.resendVerificationEmail')}
                        </button>
                    )}
                    <a href="#/profile" className={btn('ghost', 'sm')}>{t('settings.editProfile')}</a>
                </div>
            </div>
        </Card>
    );
}

function PasswordCard({ setUser }) {
    const empty = { current_password: '', new_password: '', confirm: '' };
    const [form, setForm] = useState(empty);
    const [errors, setErrors] = useState({});
    const [error, setError] = useState('');
    const [busy, setBusy] = useState(false);
    const set = (k) => (e) => setForm(f => ({ ...f, [k]: e.target.value }));

    const submit = async (e) => {
        e.preventDefault();
        setErrors({}); setError('');
        if (form.new_password !== form.confirm) { setErrors({ confirm: t('common.theTwoPasswordsDoNot') }); return; }
        setBusy(true);
        try {
            await call('POST', '/auth/change-password/', { current_password: form.current_password, new_password: form.new_password });
        } catch (err) {
            const fields = fieldErrors(err);
            setErrors(fields);
            if (!Object.keys(fields).length) setError(err.message);
            setBusy(false);
            return;
        }
        signOutLocally(setUser, t('settings.passwordChangedSignInAgain'));
    };

    return (
        <Card id="st-password" icon="bi-key" title={t('common.password')} desc={t('settings.changingItSignsYouOut')}>
            <form onSubmit={submit} className="space-y-4" noValidate>
                <FormError message={error} />
                <div>
                    <label htmlFor="st-cur" className={LABEL}>{t('settings.currentPassword')}</label>
                    <input id="st-cur" type="password" value={form.current_password} onChange={set('current_password')} className={FIELD}
                           autoComplete="current-password" required aria-invalid={!!errors.current_password} aria-describedby="st-cur-err" />
                    <FieldError id="st-cur-err" message={errors.current_password} />
                </div>
                <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                    <div>
                        <label htmlFor="st-new" className={LABEL}>{t('common.newPassword')}</label>
                        <input id="st-new" type="password" value={form.new_password} onChange={set('new_password')} className={FIELD}
                               autoComplete="new-password" required aria-invalid={!!errors.new_password} aria-describedby="st-new-err" />
                        <FieldError id="st-new-err" message={errors.new_password} />
                    </div>
                    <div>
                        <label htmlFor="st-confirm" className={LABEL}>{t('common.confirmNewPassword')}</label>
                        <input id="st-confirm" type="password" value={form.confirm} onChange={set('confirm')} className={FIELD}
                               autoComplete="new-password" required aria-invalid={!!errors.confirm} aria-describedby="st-confirm-err" />
                        <FieldError id="st-confirm-err" message={errors.confirm} />
                    </div>
                </div>
                <div className="flex flex-wrap items-center justify-between gap-3">
                    <a href="#/forgot" className="text-sm text-ink-muted hover:text-ink">{t('settings.forgotYourCurrentPassword')}</a>
                    <button type="submit" disabled={busy || !form.current_password || !form.new_password || !form.confirm} className={btn('primary')}>
                        {busy ? t('common.saving') : t('settings.changePassword')}
                    </button>
                </div>
            </form>
        </Card>
    );
}

function SessionsCard() {
    const [tokens, setTokens] = useState(null);
    const [busy, setBusy] = useState(false);
    const load = () => call('GET', '/auth/tokens/').then(d => setTokens((d && d.tokens) || [])).catch(() => setTokens([]));
    useEffect(() => { load(); }, []);

    const signOutAll = async () => {
        const ok = await ui.confirm({
            title: t('settings.signOutOfAllOther'),
            body: t('settings.everyOtherBrowserAndApp'),
            confirmLabel: t('settings.signOutEverywhere'),
        });
        if (!ok) return;
        setBusy(true);
        try {
            const res = await call('POST', '/account/sign-out-all/');
            // This tab's token was revoked too; it carries on with its fresh session.
            API.clearToken();
            ui.toast(res && res.revoked ? t('settings.signedOutOfOther', { count: res.revoked }) : t('settings.signedOutEverywhereElse'), 'success');
            load();
        } catch (err) { ui.toast(err.message, 'error'); }
        finally { setBusy(false); }
    };

    return (
        <Card id="st-sessions" icon="bi-laptop" title={t('settings.signedInDevices')} desc={t('settings.lostADeviceOrUsed')}>
            {tokens === null ? <p className="text-sm text-ink-muted">{t('settings.loading')}</p> : tokens.length === 0 ? (
                <p className="text-sm text-ink-muted">{t('settings.noAppSessionsOtherThan')}</p>
            ) : (
                <ul className="divide-y divide-white/5 -my-2">
                    {tokens.map(token => (
                        <li key={token.prefix} className="py-2.5 flex items-center gap-3 text-sm">
                            <i className="bi bi-display text-ink-muted" />
                            <span className="flex-1 min-w-0">
                                <span className="block truncate">{(token.user_agent || t('settings.unknownDevice')).slice(0, 80)}</span>
                                <span className="block text-xs text-ink-muted">{t('settings.sessionMeta', { ip: token.ip_address || t('settings.unknownAddress'), when: token.last_used_at ? fmtDate(token.last_used_at, { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' }) : t('settings.never') })}</span>
                            </span>
                            {token.current && <span className="text-[11px] px-2 py-0.5 rounded-md bg-emerald/10 text-emerald">{t('common.thisDevice')}</span>}
                        </li>
                    ))}
                </ul>
            )}
            <div className="flex justify-end mt-4">
                <button type="button" onClick={signOutAll} disabled={busy} className={btn('ghost')}>
                    <i className="bi bi-box-arrow-right" />{busy ? t('settings.signingOut') : t('settings.signOutOfAllDevices')}
                </button>
            </div>
        </Card>
    );
}

function DataCard({ user, setUser }) {
    const [busy, setBusy] = useState(false);
    const [checklist, setChecklist] = useState(null);
    useEffect(() => { call('GET', '/account/onboarding/').then(setChecklist).catch(() => {}); }, []);

    const download = async () => {
        setBusy(true);
        try {
            const headers = {};
            if (API.token) headers.Authorization = 'Token ' + API.token;
            const res = await fetch(API.base + '/account/export/', { headers, credentials: 'include' });
            if (!res.ok) {
                const data = await res.json().catch(() => null);
                throw new Error((data && data.error && data.error.message) || (res.status === 429 ? t('settings.youCanExportYourData') : t('settings.theExportFailed')));
            }
            const blob = await res.blob();
            const match = /filename="([^"]+)"/.exec(res.headers.get('Content-Disposition') || '');
            const url = URL.createObjectURL(blob);
            const a = document.createElement('a');
            a.href = url; a.download = match ? match[1] : 'studymate-export.zip';
            document.body.appendChild(a); a.click(); a.remove();
            setTimeout(() => URL.revokeObjectURL(url), 10000);
            ui.toast(t('settings.yourDataExportHasBeen'), 'success');
        } catch (err) { ui.toast(err.message, 'error'); }
        finally { setBusy(false); }
    };

    const restoreChecklist = async () => {
        try {
            const res = await call('PATCH', '/account/onboarding/', { dismissed: false });
            setChecklist(res);
            if (setUser && user) setUser({ ...user, onboarding_dismissed_at: null });
            ui.toast(t('settings.theGettingStartedChecklistIs'), 'success');
        } catch (err) { ui.toast(err.message, 'error'); }
    };

    return (
        <Card id="st-data" icon="bi-download" tone="violet" title={t('settings.yourData')} desc={t('settings.aZipWithYourProfile')}>
            <div className="flex flex-col sm:flex-row sm:items-center gap-3 justify-between">
                <p className="text-sm text-ink-muted">{t('settings.largeLibrariesCanTakeA')}</p>
                <button type="button" onClick={download} disabled={busy} className={btn('ai')}>
                    {busy ? <><span className="spinner" aria-hidden="true" />{t('settings.preparing')}</> : <><i className="bi bi-file-earmark-zip" />{t('settings.exportMyData')}</>}
                </button>
            </div>
            {checklist && checklist.dismissed && !checklist.complete && (
                <div className="flex flex-col sm:flex-row sm:items-center gap-3 justify-between mt-4 pt-4 border-t border-white/5">
                    <p className="text-sm text-ink-muted">{t('settings.youHidTheGettingStarted', { completed: checklist.completed, total: checklist.total })}</p>
                    <button type="button" onClick={restoreChecklist} className={btn('ghost', 'sm')}>{t('settings.showItAgain')}</button>
                </div>
            )}
            <p className="text-xs text-ink-muted mt-4">
                {t('settings.legalLinks', {
                    privacy: <a href="#/privacy" className="text-accent hover:underline">{t('common.privacyPolicy')}</a>,
                    terms: <a href="#/terms" className="text-accent hover:underline">{t('common.termsOfService')}</a>,
                    support: <a href="#/support" className="text-accent hover:underline">{t('common.helpFeedback')}</a>,
                })}
            </p>
        </Card>
    );
}

function DeleteCard({ user, setUser }) {
    const [form, setForm] = useState({ password: '', confirm: '' });
    const [errors, setErrors] = useState({});
    const [error, setError] = useState('');
    const [busy, setBusy] = useState(false);
    const staff = !!(user && user.is_staff);

    const submit = async (e) => {
        e.preventDefault();
        setErrors({}); setError('');
        const ok = await ui.confirm({
            title: t('settings.deleteYourAccountForGood'),
            body: t('settings.yourCoursesUploadedFilesNotes'),
            confirmLabel: t('settings.deleteEverything'),
            danger: true,
        });
        if (!ok) return;
        setBusy(true);
        try {
            await call('POST', '/account/delete/', form);
        } catch (err) {
            const fields = fieldErrors(err);
            setErrors(fields);
            if (!Object.keys(fields).length) setError(err.message);
            setBusy(false);
            return;
        }
        signOutLocally(setUser, t('settings.yourAccountAndAllOf'));
    };

    return (
        <Card id="st-delete" icon="bi-trash3" tone="rose" title={t('settings.deleteAccount')} desc={t('settings.permanentlyEraseYourAccountAnd')}>
            {staff ? <p className="text-sm text-ink-muted">{t('settings.staffAccountsAreDeletedBy')}</p> : (
                <form onSubmit={submit} className="space-y-4" noValidate>
                    <FormError message={error} />
                    <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                        <div>
                            <label htmlFor="st-del-pw" className={LABEL}>{t('settings.currentPassword')}</label>
                            <input id="st-del-pw" type="password" value={form.password} onChange={e => setForm(f => ({ ...f, password: e.target.value }))}
                                   className={FIELD} autoComplete="current-password" required aria-invalid={!!errors.password} aria-describedby="st-del-pw-err" />
                            <FieldError id="st-del-pw-err" message={errors.password} />
                        </div>
                        <div>
                            <label htmlFor="st-del-confirm" className={LABEL}>{t('settings.typeDeleteToConfirm')}</label>
                            <input id="st-del-confirm" value={form.confirm} onChange={e => setForm(f => ({ ...f, confirm: e.target.value }))}
                                   className={FIELD} autoComplete="off" spellCheck={false} placeholder={t('settings.delete')} required aria-invalid={!!errors.confirm} aria-describedby="st-del-confirm-err" />
                            <FieldError id="st-del-confirm-err" message={errors.confirm} />
                        </div>
                    </div>
                    <div className="flex justify-end">
                        <button type="submit" disabled={busy || !form.password || form.confirm.trim() !== 'DELETE'} className={btn('danger')}>
                            <i className="bi bi-trash3" />{busy ? t('settings.deleting') : t('settings.deleteMyAccount')}
                        </button>
                    </div>
                </form>
            )}
        </Card>
    );
}

// Leaderboards: listed by first name (default) or hidden; a hidden student still sees their own rank.
function LeaderboardCard({ user, setUser }) {
    const listed = !user || user.show_on_leaderboards !== false;
    const [on, setOn] = useState(listed);
    const [busy, setBusy] = useState(false);
    useEffect(() => { setOn(listed); }, [listed]);
    const change = async (next) => {
        setOn(next);
        setBusy(true);
        try {
            const updated = await API.patch('/auth/profile/', { show_on_leaderboards: next });
            if (updated && setUser) setUser(updated);
            ui.toast(next ? t('settings.leaderboardShown') : t('settings.leaderboardHidden'), 'success');
        } catch (err) {
            setOn(!next);
            ui.toast(err.message, 'error');
        } finally { setBusy(false); }
    };
    return (
        <Card id="st-leaderboard" icon="bi-trophy" title={t('settings.leaderboardTitle')} desc={t('settings.leaderboardDesc')}>
            <Switch id="st-leaderboard-switch" checked={on} onChange={change} disabled={busy}
                    label={t('settings.showOnLeaderboards')} desc={t('settings.showOnLeaderboardsDesc')} />
            <a href="#/leaderboard" className="inline-flex items-center gap-1 mt-2 text-sm text-accent hover:underline">{t('settings.openLeaderboard')}</a>
        </Card>
    );
}

// ─── #/settings ────────────────────────────────────────────────────────────────
export function SettingsPage({ user, setUser }) {
    return (
        <div className="max-w-3xl space-y-6">
            <header>
                <p className={EYEBROW}>{t('common.account')}</p>
                <h1 className={H1}>{t('common.settings')}</h1>
                <p className="text-ink-muted mt-2">{t('settings.intro', { profile: <a href="#/profile" className="text-accent hover:underline">{t('common.profile')}</a> })}</p>
            </header>
            <div className="space-y-6 stagger">
                <div style={{ '--i': 0 }}>
                    <Card id="st-language" icon="bi-translate" title={t('language.title')} desc={t('language.desc')}>
                        <LanguageSwitcher hideLegend />
                    </Card>
                </div>
                <div style={{ '--i': 1 }}><EmailCard user={user} /></div>
                <div style={{ '--i': 2 }}><PasswordCard setUser={setUser} /></div>
                <div style={{ '--i': 3 }}><SessionsCard /></div>
                <div style={{ '--i': 4 }}><LeaderboardCard user={user} setUser={setUser} /></div>
                <div style={{ '--i': 5 }}><DataCard user={user} setUser={setUser} /></div>
                <div style={{ '--i': 6 }}><DeleteCard user={user} setUser={setUser} /></div>
            </div>
        </div>
    );
}
