import React, { useState } from 'react';
import { LanguageToggle } from '../components/LanguageSwitcher';
import { Logo } from '../components/ui';
import { LegalLinks } from '../account/PublicFrame';
import { getLanguage, t } from '../lib/i18n';

// ─── Login Page ────────────────────────────────────────────────────────────────
export function LoginPage({ onLogin }) {
    const [username, setUsername] = useState('');
    const [password, setPassword] = useState('');
    const [error, setError] = useState('');
    const [loading, setLoading] = useState(false);

    const submit = async (e) => {
        e.preventDefault();
        setLoading(true); setError('');
        try {
            const res = await onLogin(username, password);
            if (!res) setError(t('auth.invalidUsernameOrPassword'));
        } catch (err) {
            setError(err.message || t('auth.loginFailed'));
        } finally { setLoading(false); }
    };

    return (
        <div className="min-h-screen flex items-center justify-center relative overflow-hidden">
            <div className="mesh-bg" />
            <LanguageToggle className="absolute top-4 right-4 z-20" />
            <div className="relative z-10 w-full max-w-md px-6">
                <div className="text-center mb-10">
                    <div className="inline-flex items-center justify-center w-20 h-20 rounded-3xl bg-accent/10 mb-6">
                        <Logo size={48} />
                    </div>
                    <h1 className="font-display text-5xl font-semibold tracking-tight mb-3">
                        {t('auth.welcomeBack')}
                    </h1>
                    <p className="text-ink-muted text-lg">{t('auth.signInToYourStudy')}</p>
                </div>

                {error && (
                    <div className="mb-6 px-4 py-3 rounded-xl bg-rose/10 border border-rose/20 text-rose text-sm">
                        <i className="bi bi-exclamation-circle mr-2" />{error}
                    </div>
                )}

                <form onSubmit={submit} className="space-y-5">
                    <div>
                        <label htmlFor="login-username" className="block text-xs font-semibold text-ink-muted uppercase tracking-widest mb-2">{t('common.usernameOrEmail')}</label>
                        <input id="login-username" type="text" value={username} onChange={e => setUsername(e.target.value)} autoComplete="username"
                               className="w-full px-4 py-3.5 rounded-xl bg-white/5 border border-white/10 text-ink placeholder-ink-muted/50 focus:border-accent focus:ring-2 focus:ring-accent/20 focus:outline-none transition"
                               placeholder={t('auth.enterYourUsername')} autoFocus required />
                    </div>
                    <div>
                        <div className="flex items-center justify-between mb-2">
                            <label htmlFor="login-password" className="block text-xs font-semibold text-ink-muted uppercase tracking-widest">{t('common.password')}</label>
                            <a href="#/forgot" className="text-xs text-accent font-medium hover:underline">{t('auth.forgotPassword')}</a>
                        </div>
                        <input id="login-password" type="password" value={password} onChange={e => setPassword(e.target.value)}
                               className="w-full px-4 py-3.5 rounded-xl bg-white/5 border border-white/10 text-ink placeholder-ink-muted/50 focus:border-accent focus:ring-2 focus:ring-accent/20 focus:outline-none transition"
                               placeholder={t('auth.enterYourPassword')} autoComplete="current-password" required />
                    </div>
                    <button type="submit" disabled={loading}
                            className="w-full py-3.5 rounded-xl bg-accent text-zinc-950 font-semibold text-lg hover:bg-accent/90 transition-all duration-200 disabled:opacity-50 disabled:cursor-not-allowed shadow-lg shadow-accent/25">
                        {loading ? t('auth.signingIn') : t('common.signIn')}
                    </button>
                </form>

                <p className="text-center text-ink-muted text-sm mt-8">
                    {t('auth.newToStudymate')} <a href="#/register" className="text-accent font-medium hover:underline">{t('auth.createAnAccount')}</a>
                </p>
                <LegalLinks className="text-center mt-4" />
            </div>
        </div>
    );
}

// ─── Register Page ─────────────────────────────────────────────────────────────
export function RegisterPage({ onRegister }) {
    const [form, setForm] = useState({ username: '', email: '', full_name: '', password: '', password_confirm: '', institution: '' });
    const [accepted, setAccepted] = useState(false);
    const [error, setError] = useState('');
    const [loading, setLoading] = useState(false);
    const set = (k, v) => setForm(f => ({ ...f, [k]: v }));

    const submit = async (e) => {
        e.preventDefault();
        if (!accepted) { setError(t('auth.acceptTheTermsOfService')); return; }
        if (form.password !== form.password_confirm) { setError(t('common.theTwoPasswordsDoNot')); return; }
        setLoading(true); setError('');
        try {
            const res = await onRegister({ ...form, preferred_language: getLanguage(), accept_terms: true });
            if (!res) setError(t('auth.registrationFailed'));
        } catch (err) { setError(err.message || t('auth.registrationFailed')); }
        finally { setLoading(false); }
    };

    const cls = "w-full px-4 py-3 rounded-xl bg-white/5 border border-white/10 text-ink placeholder-ink-muted/50 focus:border-accent focus:ring-2 focus:ring-accent/20 focus:outline-none transition";

    return (
        <div className="min-h-screen flex items-center justify-center relative overflow-hidden">
            <div className="mesh-bg" />
            <LanguageToggle className="absolute top-4 right-4 z-20" />
            <div className="relative z-10 w-full max-w-md px-6">
                <div className="text-center mb-8">
                    <div className="inline-flex items-center justify-center w-16 h-16 rounded-2xl bg-accent/10 mb-4">
                        <Logo size={36} />
                    </div>
                    <h1 className="font-display text-4xl font-semibold tracking-tight mb-2">{t('common.createAccount')}</h1>
                    <p className="text-ink-muted">{t('auth.joinStudymateAi')}</p>
                </div>

                {error && (
                    <div className="mb-6 px-4 py-3 rounded-xl bg-rose/10 border border-rose/20 text-rose text-sm">
                        {error}
                    </div>
                )}

                <form onSubmit={submit} className="space-y-4">
                    <div>
                        <label htmlFor="reg-username" className="block text-xs font-semibold text-ink-muted uppercase tracking-widest mb-2">{t('auth.username')}</label>
                        <input id="reg-username" type="text" value={form.username} onChange={e => set('username', e.target.value)}
                               className={cls} placeholder={t('auth.username2')} required />
                    </div>
                    <div>
                        <label htmlFor="reg-name" className="block text-xs font-semibold text-ink-muted uppercase tracking-widest mb-2">{t('common.fullName')}</label>
                        <input id="reg-name" type="text" value={form.full_name} onChange={e => set('full_name', e.target.value)}
                               className={cls} placeholder={t('auth.yourName')} />
                    </div>
                    <div>
                        <label htmlFor="reg-email" className="block text-xs font-semibold text-ink-muted uppercase tracking-widest mb-2">{t('common.email')}</label>
                        <input id="reg-email" type="email" value={form.email} onChange={e => set('email', e.target.value)}
                               className={cls} placeholder={t('common.youExampleCom')} required />
                    </div>
                    <div>
                        <label htmlFor="reg-inst" className="block text-xs font-semibold text-ink-muted uppercase tracking-widest mb-2">{t('common.institution')}</label>
                        <input id="reg-inst" type="text" value={form.institution} onChange={e => set('institution', e.target.value)}
                               className={cls} placeholder={t('auth.yourUniversity')} />
                    </div>
                    <div>
                        <label htmlFor="reg-password" className="block text-xs font-semibold text-ink-muted uppercase tracking-widest mb-2">{t('common.password')}</label>
                        <input id="reg-password" type="password" autoComplete="new-password" value={form.password} onChange={e => set('password', e.target.value)}
                               className={cls} placeholder={t('auth.password')} required />
                    </div>
                    <div>
                        <label htmlFor="reg-confirm" className="block text-xs font-semibold text-ink-muted uppercase tracking-widest mb-2">{t('auth.confirmPassword')}</label>
                        <input id="reg-confirm" type="password" autoComplete="new-password" value={form.password_confirm} onChange={e => set('password_confirm', e.target.value)}
                               className={cls} placeholder={t('auth.confirm')} required />
                    </div>
                    <label htmlFor="reg-terms" className="flex items-start gap-3 text-sm text-ink-muted cursor-pointer select-none">
                        <input id="reg-terms" type="checkbox" checked={accepted} onChange={e => setAccepted(e.target.checked)} required
                               className="mt-0.5 w-4 h-4 shrink-0 accent-[#f97316]" />
                        <span>{t('auth.acceptTerms', {
                            terms: <a href="#/terms" target="_blank" rel="noopener" className="text-accent hover:underline">{t('common.termsOfService')}</a>,
                            privacy: <a href="#/privacy" target="_blank" rel="noopener" className="text-accent hover:underline">{t('common.privacyPolicy')}</a>,
                        })}</span>
                    </label>
                    <button type="submit" disabled={loading || !accepted}
                            className="w-full py-3.5 rounded-xl bg-accent text-zinc-950 font-semibold text-lg hover:bg-accent/90 transition-all duration-200 disabled:opacity-50">
                        {loading ? t('auth.creating') : t('common.createAccount')}
                    </button>
                </form>

                <p className="text-center text-ink-muted text-sm mt-6">
                    {t('auth.alreadyHaveAnAccount')} <a href="#/login" className="text-accent font-medium hover:underline">{t('common.signIn')}</a>
                </p>
                <LegalLinks className="text-center mt-4 mb-8" />
            </div>
        </div>
    );
}
