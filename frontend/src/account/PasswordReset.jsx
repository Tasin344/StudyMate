import React, { useEffect, useState } from 'react';
import { EYEBROW, FIELD, LABEL, btn, ui } from '../components/ui';
import { API } from '../lib/api';
import { call, fieldErrors, toastAfterRender } from './http';
import { FieldError, FormError, LegalLinks, PublicFrame } from './PublicFrame';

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
                <p className={EYEBROW}>Account recovery</p>
                <h1 className="font-display text-3xl sm:text-4xl font-semibold tracking-tight">Forgot your password?</h1>
                {sent ? (
                    <div className="mt-6 space-y-5 fade-in">
                        <div className="flex gap-3 p-4 rounded-2xl bg-emerald/10 border border-emerald/20" role="status">
                            <i className="bi bi-envelope-check text-emerald text-xl" />
                            <p className="text-sm">{sent}</p>
                        </div>
                        <p className="text-sm text-ink-muted">The link works for a few days and only once. Nothing arrived? Wait a minute, check spam, or try your username instead of your email.</p>
                        <div className="flex flex-wrap gap-3">
                            <a href="#/login" className={btn('primary')}>Back to sign in</a>
                            <button type="button" onClick={() => setSent('')} className={btn('ghost')}>Try again</button>
                        </div>
                    </div>
                ) : (
                    <form onSubmit={submit} className="mt-6 space-y-5" noValidate>
                        <p className="text-ink-muted text-sm">Enter your username or the email address of your account and we'll email you a link to choose a new password.</p>
                        <FormError message={error} />
                        <div>
                            <label htmlFor="fp-id" className={LABEL}>Username or email</label>
                            <input id="fp-id" value={value} onChange={e => setValue(e.target.value)} className={FIELD}
                                   autoComplete="username" placeholder="you@example.com" autoFocus required maxLength={254} />
                        </div>
                        <button type="submit" disabled={busy || !value.trim()} className={btn('primary', 'lg') + ' w-full'}>
                            {busy ? 'Sending…' : 'Email me a reset link'}
                        </button>
                        <p className="text-center text-sm text-ink-muted">Remembered it? <a href="#/login" className="text-accent font-medium hover:underline">Sign in</a></p>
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
        if (form.password !== form.confirm) { setErrors({ new_password_confirm: 'The two passwords do not match.' }); return; }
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
        toastAfterRender(ui, signedIn ? 'Password changed. You are signed in.' : 'Password changed. Sign in with your new password.');
    };

    let body;
    if (state.checking) {
        body = <div className="flex items-center gap-3 text-ink-muted mt-6"><span className="spinner" aria-hidden="true" /> Checking your link…</div>;
    } else if (!state.valid) {
        body = (
            <div className="mt-6 space-y-5 fade-in">
                <div className="flex gap-3 p-4 rounded-2xl bg-rose/10 border border-rose/20" role="alert">
                    <i className="bi bi-link-45deg text-rose text-xl" />
                    <p className="text-sm">This reset link is invalid, has already been used, or has expired.</p>
                </div>
                <a href="#/forgot" className={btn('primary')}>Request a new link</a>
            </div>
        );
    } else {
        body = (
            <form onSubmit={submit} className="mt-6 space-y-5" noValidate>
                <p className="text-ink-muted text-sm">Choose a new password for <span className="text-ink font-medium">@{state.username}</span>. You'll be signed out on every other device.</p>
                <FormError message={error} />
                <div>
                    <label htmlFor="rp-new" className={LABEL}>New password</label>
                    <div className="relative">
                        <input id="rp-new" type={show ? 'text' : 'password'} value={form.password} onChange={e => setForm(f => ({ ...f, password: e.target.value }))}
                               className={FIELD + ' pr-12'} autoComplete="new-password" autoFocus required aria-describedby="rp-hint rp-new-err" aria-invalid={!!errors.new_password} />
                        <button type="button" onClick={() => setShow(s => !s)} aria-label={show ? 'Hide password' : 'Show password'}
                                className="absolute right-2 top-1/2 -translate-y-1/2 w-9 h-9 rounded-lg text-ink-muted hover:text-ink hover:bg-white/5">
                            <i className={`bi ${show ? 'bi-eye-slash' : 'bi-eye'}`} />
                        </button>
                    </div>
                    <p id="rp-hint" className="text-xs text-ink-muted mt-1.5">At least 8 characters, not too common, not all numbers, and not similar to your username.</p>
                    <FieldError id="rp-new-err" message={errors.new_password} />
                </div>
                <div>
                    <label htmlFor="rp-confirm" className={LABEL}>Confirm new password</label>
                    <input id="rp-confirm" type={show ? 'text' : 'password'} value={form.confirm} onChange={e => setForm(f => ({ ...f, confirm: e.target.value }))}
                           className={FIELD} autoComplete="new-password" required aria-describedby="rp-confirm-err" aria-invalid={!!errors.new_password_confirm} />
                    <FieldError id="rp-confirm-err" message={errors.new_password_confirm} />
                </div>
                <button type="submit" disabled={busy || !form.password || !form.confirm} className={btn('primary', 'lg') + ' w-full'}>
                    {busy ? 'Saving…' : 'Set new password'}
                </button>
            </form>
        );
    }

    return (
        <PublicFrame user={user}>
            <div className="glass rounded-3xl p-6 sm:p-8">
                <p className={EYEBROW}>Account recovery</p>
                <h1 className="font-display text-3xl sm:text-4xl font-semibold tracking-tight">Choose a new password</h1>
                {body}
            </div>
            {!user && <LegalLinks className="text-center mt-6" />}
        </PublicFrame>
    );
}
