import React, { useEffect, useState } from 'react';
import { EYEBROW, FIELD, LABEL, btn, ui } from '../components/ui';
import { API } from '../lib/api';
import { call, fieldErrors, toastAfterRender } from './http';
import { FieldError, FormError, LegalLinks, PublicFrame } from './PublicFrame';
import { t } from '../lib/i18n';

// ─── #/forgot ──────────────────────────────────────────────────────────────────
export function ForgotPasswordPage({ user }) {
    const [value, setValue] = useState((user && user.email) || '');
    const [sent, setSent] = useState('');
    const [error, setError] = useState('');
    const [busy, setBusy] = useState(false);

    const submit = async (e) => {
        e.preventDefault();
        setBusy(true); setError('');
        try {
            const res = await call('POST', '/auth/password-reset/', { email: value.trim() });
            setSent(res.message);
        } catch (err) { setError(err.message); }
        finally { setBusy(false); }
    };

    return (
        <PublicFrame user={user}>
            <div className="glass rounded-3xl p-6 sm:p-8">
                <p className={EYEBROW}>{t('passwordReset.accountRecovery')}</p>
                <h1 className="font-display text-3xl sm:text-4xl font-semibold tracking-tight">{t('passwordReset.forgotYourPassword')}</h1>
                {sent ? (
                    <div className="mt-6 space-y-5 fade-in">
                        <div className="flex gap-3 p-4 rounded-2xl bg-emerald/10 border border-emerald/20" role="status">
                            <i className="bi bi-envelope-check text-emerald text-xl" />
                            <p className="text-sm">{sent}</p>
                        </div>
                        <p className="text-sm text-ink-muted">{t('passwordReset.theLinkWorksForA')}</p>
                        <div className="flex flex-wrap gap-3">
                            <a href="#/login" className={btn('primary')}>{t('passwordReset.backToSignIn')}</a>
                            <button type="button" onClick={() => setSent('')} className={btn('ghost')}>{t('common.tryAgain')}</button>
                        </div>
                    </div>
                ) : (
                    <form onSubmit={submit} className="mt-6 space-y-5" noValidate>
                        <p className="text-ink-muted text-sm">{t('passwordReset.enterYourUsernameOrThe')}</p>
                        <FormError message={error} />
                        <div>
                            <label htmlFor="fp-id" className={LABEL}>{t('common.usernameOrEmail')}</label>
                            <input id="fp-id" value={value} onChange={e => setValue(e.target.value)} className={FIELD}
                                   autoComplete="username" placeholder={t('common.youExampleCom')} autoFocus required maxLength={254} />
                        </div>
                        <button type="submit" disabled={busy || !value.trim()} className={btn('primary', 'lg') + ' w-full'}>
                            {busy ? t('common.sending') : t('passwordReset.emailMeAResetLink')}
                        </button>
                        <p className="text-center text-sm text-ink-muted">{t('passwordReset.rememberedIt')} <a href="#/login" className="text-accent font-medium hover:underline">{t('common.signIn')}</a></p>
                    </form>
                )}
            </div>
            {!user && <LegalLinks className="text-center mt-6" />}
        </PublicFrame>
    );
}

// ─── #/reset/<uidb64>/<token> ─────────────────────────────────────────────────
export function ResetPasswordPage({ seg, user, setUser, login }) {
    const uid = seg[1] || '';
    const token = seg[2] || '';
    const [state, setState] = useState({ checking: true, valid: false, username: '' });
    const [form, setForm] = useState({ password: '', confirm: '' });
    const [errors, setErrors] = useState({});
    const [error, setError] = useState('');
    const [busy, setBusy] = useState(false);
    const [show, setShow] = useState(false);

    useEffect(() => {
        let alive = true;
        call('POST', '/auth/password-reset/validate/', { uid, token })
            .then(res => { if (alive) setState({ checking: false, valid: true, username: res.username }); })
            .catch(() => { if (alive) setState({ checking: false, valid: false, username: '' }); });
        return () => { alive = false; };
    }, [uid, token]);

    const submit = async (e) => {
        e.preventDefault();
        setError(''); setErrors({});
        if (form.password !== form.confirm) { setErrors({ new_password_confirm: t('common.theTwoPasswordsDoNot') }); return; }
        setBusy(true);
        try {
            await call('POST', '/auth/password-reset/confirm/', { uid, token, new_password: form.password, new_password_confirm: form.confirm });
        } catch (err) {
            const fields = fieldErrors(err);
            if (fields.token) setState({ checking: false, valid: false, username: '' });
            setErrors(fields);
            if (!Object.keys(fields).length) setError(err.message);
            setBusy(false);
            return;
        }
        // Every session of the account has ended, this one included.
        API.clearToken();
        if (user && setUser) setUser(null);
        let signedIn = false;
        if (!user && login && state.username) {
            try { signedIn = !!(await login(state.username, form.password)); } catch (err) { signedIn = false; }
        }
        window.location.hash = signedIn ? '#/' : '#/login';
        toastAfterRender(ui, signedIn ? t('passwordReset.passwordChangedYouAreSigned') : t('passwordReset.passwordChangedSignInWith'));
    };

    let body;
    if (state.checking) {
        body = <div className="flex items-center gap-3 text-ink-muted mt-6"><span className="spinner" aria-hidden="true" /> {t('passwordReset.checkingYourLink')}</div>;
    } else if (!state.valid) {
        body = (
            <div className="mt-6 space-y-5 fade-in">
                <div className="flex gap-3 p-4 rounded-2xl bg-rose/10 border border-rose/20" role="alert">
                    <i className="bi bi-link-45deg text-rose text-xl" />
                    <p className="text-sm">{t('passwordReset.thisResetLinkIsInvalid')}</p>
                </div>
                <a href="#/forgot" className={btn('primary')}>{t('passwordReset.requestANewLink')}</a>
            </div>
        );
    } else {
        body = (
            <form onSubmit={submit} className="mt-6 space-y-5" noValidate>
                <p className="text-ink-muted text-sm">{t('passwordReset.chooseFor', { username: <span className="text-ink font-medium">@{state.username}</span> })}</p>
                <FormError message={error} />
                <div>
                    <label htmlFor="rp-new" className={LABEL}>{t('common.newPassword')}</label>
                    <div className="relative">
                        <input id="rp-new" type={show ? 'text' : 'password'} value={form.password} onChange={e => setForm(f => ({ ...f, password: e.target.value }))}
                               className={FIELD + ' pr-12'} autoComplete="new-password" autoFocus required aria-describedby="rp-hint rp-new-err" aria-invalid={!!errors.new_password} />
                        <button type="button" onClick={() => setShow(s => !s)} aria-label={show ? t('passwordReset.hidePassword') : t('passwordReset.showPassword')}
                                className="absolute right-2 top-1/2 -translate-y-1/2 w-9 h-9 rounded-lg text-ink-muted hover:text-ink hover:bg-white/5">
                            <i className={`bi ${show ? 'bi-eye-slash' : 'bi-eye'}`} />
                        </button>
                    </div>
                    <p id="rp-hint" className="text-xs text-ink-muted mt-1.5">{t('passwordReset.atLeast8CharactersNot')}</p>
                    <FieldError id="rp-new-err" message={errors.new_password} />
                </div>
                <div>
                    <label htmlFor="rp-confirm" className={LABEL}>{t('common.confirmNewPassword')}</label>
                    <input id="rp-confirm" type={show ? 'text' : 'password'} value={form.confirm} onChange={e => setForm(f => ({ ...f, confirm: e.target.value }))}
                           className={FIELD} autoComplete="new-password" required aria-describedby="rp-confirm-err" aria-invalid={!!errors.new_password_confirm} />
                    <FieldError id="rp-confirm-err" message={errors.new_password_confirm} />
                </div>
                <button type="submit" disabled={busy || !form.password || !form.confirm} className={btn('primary', 'lg') + ' w-full'}>
                    {busy ? t('common.saving') : t('passwordReset.setNewPassword')}
                </button>
            </form>
        );
    }

    return (
        <PublicFrame user={user}>
            <div className="glass rounded-3xl p-6 sm:p-8">
                <p className={EYEBROW}>{t('passwordReset.accountRecovery')}</p>
                <h1 className="font-display text-3xl sm:text-4xl font-semibold tracking-tight">{t('passwordReset.chooseANewPassword')}</h1>
                {body}
            </div>
            {!user && <LegalLinks className="text-center mt-6" />}
        </PublicFrame>
    );
}
