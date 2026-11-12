import React, { useState } from 'react';
import { Logo } from '../components/ui';
import { LegalLinks } from '../account/PublicFrame';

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
            if (!res) setError('Invalid username or password');
        } catch (err) {
            setError(err.message || 'Login failed');
        } finally { setLoading(false); }
    };

    return (
        <div className="min-h-screen flex items-center justify-center relative overflow-hidden">
            <div className="mesh-bg" />
            <div className="relative z-10 w-full max-w-md px-6">
                <div className="text-center mb-10">
                    <div className="inline-flex items-center justify-center w-20 h-20 rounded-3xl bg-accent/10 mb-6">
                        <Logo size={48} />
                    </div>
                    <h1 className="font-display text-5xl font-semibold tracking-tight mb-3">
                        Welcome back
                    </h1>
                    <p className="text-ink-muted text-lg">Sign in to your study space</p>
                </div>

                {error && (
                    <div className="mb-6 px-4 py-3 rounded-xl bg-rose/10 border border-rose/20 text-rose text-sm">
                        <i className="bi bi-exclamation-circle mr-2" />{error}
                    </div>
                )}

                <form onSubmit={submit} className="space-y-5">
                    <div>
                        <label htmlFor="login-username" className="block text-xs font-semibold text-ink-muted uppercase tracking-widest mb-2">Username or email</label>
                        <input id="login-username" type="text" value={username} onChange={e => setUsername(e.target.value)} autoComplete="username"
                               className="w-full px-4 py-3.5 rounded-xl bg-white/5 border border-white/10 text-ink placeholder-ink-muted/50 focus:border-accent focus:ring-2 focus:ring-accent/20 focus:outline-none transition"
                               placeholder="Enter your username" autoFocus required />
                    </div>
                    <div>
                        <div className="flex items-center justify-between mb-2">
                            <label htmlFor="login-password" className="block text-xs font-semibold text-ink-muted uppercase tracking-widest">Password</label>
                            <a href="#/forgot" className="text-xs text-accent font-medium hover:underline">Forgot password?</a>
                        </div>
                        <input id="login-password" type="password" value={password} onChange={e => setPassword(e.target.value)}
                               className="w-full px-4 py-3.5 rounded-xl bg-white/5 border border-white/10 text-ink placeholder-ink-muted/50 focus:border-accent focus:ring-2 focus:ring-accent/20 focus:outline-none transition"
                               placeholder="Enter your password" autoComplete="current-password" required />
                    </div>
                    <button type="submit" disabled={loading}
                            className="w-full py-3.5 rounded-xl bg-accent text-zinc-950 font-semibold text-lg hover:bg-accent/90 transition-all duration-200 disabled:opacity-50 disabled:cursor-not-allowed shadow-lg shadow-accent/25">
                        {loading ? 'Signing in...' : 'Sign in'}
                    </button>
                </form>

                <p className="text-center text-ink-muted text-sm mt-8">
                    New to StudyMate? <a href="#/register" className="text-accent font-medium hover:underline">Create an account</a>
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
        if (!accepted) { setError('Accept the Terms of Service and the Privacy Policy to create an account.'); return; }
        if (form.password !== form.password_confirm) { setError('The two passwords do not match.'); return; }
        setLoading(true); setError('');
        try {
            const res = await onRegister({ ...form, preferred_language: 'en', accept_terms: true });
            if (!res) setError('Registration failed');
        } catch (err) { setError(err.message || 'Registration failed'); }
        finally { setLoading(false); }
    };

    const cls = "w-full px-4 py-3 rounded-xl bg-white/5 border border-white/10 text-ink placeholder-ink-muted/50 focus:border-accent focus:ring-2 focus:ring-accent/20 focus:outline-none transition";

    return (
        <div className="min-h-screen flex items-center justify-center relative overflow-hidden">
            <div className="mesh-bg" />
            <div className="relative z-10 w-full max-w-md px-6">
                <div className="text-center mb-8">
                    <div className="inline-flex items-center justify-center w-16 h-16 rounded-2xl bg-accent/10 mb-4">
                        <Logo size={36} />
                    </div>
                    <h1 className="font-display text-4xl font-semibold tracking-tight mb-2">Create account</h1>
                    <p className="text-ink-muted">Join StudyMate AI</p>
                </div>

                {error && (
                    <div className="mb-6 px-4 py-3 rounded-xl bg-rose/10 border border-rose/20 text-rose text-sm">
                        {error}
                    </div>
                )}

                <form onSubmit={submit} className="space-y-4">
                    <div>
                        <label htmlFor="reg-username" className="block text-xs font-semibold text-ink-muted uppercase tracking-widest mb-2">Username</label>
                        <input id="reg-username" type="text" value={form.username} onChange={e => set('username', e.target.value)}
                               className={cls} placeholder="username" required />
                    </div>
                    <div>
                        <label htmlFor="reg-name" className="block text-xs font-semibold text-ink-muted uppercase tracking-widest mb-2">Full name</label>
                        <input id="reg-name" type="text" value={form.full_name} onChange={e => set('full_name', e.target.value)}
                               className={cls} placeholder="Your name" />
                    </div>
                    <div>
                        <label htmlFor="reg-email" className="block text-xs font-semibold text-ink-muted uppercase tracking-widest mb-2">Email</label>
                        <input id="reg-email" type="email" value={form.email} onChange={e => set('email', e.target.value)}
                               className={cls} placeholder="you@example.com" required />
                    </div>
                    <div>
                        <label htmlFor="reg-inst" className="block text-xs font-semibold text-ink-muted uppercase tracking-widest mb-2">Institution</label>
                        <input id="reg-inst" type="text" value={form.institution} onChange={e => set('institution', e.target.value)}
                               className={cls} placeholder="Your university" />
                    </div>
                    <div>
                        <label htmlFor="reg-password" className="block text-xs font-semibold text-ink-muted uppercase tracking-widest mb-2">Password</label>
                        <input id="reg-password" type="password" autoComplete="new-password" value={form.password} onChange={e => set('password', e.target.value)}
                               className={cls} placeholder="password" required />
                    </div>
                    <div>
                        <label htmlFor="reg-confirm" className="block text-xs font-semibold text-ink-muted uppercase tracking-widest mb-2">Confirm password</label>
                        <input id="reg-confirm" type="password" autoComplete="new-password" value={form.password_confirm} onChange={e => set('password_confirm', e.target.value)}
                               className={cls} placeholder="confirm" required />
                    </div>
                    <label htmlFor="reg-terms" className="flex items-start gap-3 text-sm text-ink-muted cursor-pointer select-none">
                        <input id="reg-terms" type="checkbox" checked={accepted} onChange={e => setAccepted(e.target.checked)} required
                               className="mt-0.5 w-4 h-4 shrink-0 accent-[#f97316]" />
                        <span>I accept the <a href="#/terms" target="_blank" rel="noopener" className="text-accent hover:underline">Terms of Service</a> and
                            the <a href="#/privacy" target="_blank" rel="noopener" className="text-accent hover:underline">Privacy Policy</a> (course material and questions may be processed by Google Gemini).</span>
                    </label>
                    <button type="submit" disabled={loading || !accepted}
                            className="w-full py-3.5 rounded-xl bg-accent text-zinc-950 font-semibold text-lg hover:bg-accent/90 transition-all duration-200 disabled:opacity-50">
                        {loading ? 'Creating...' : 'Create account'}
                    </button>
                </form>

                <p className="text-center text-ink-muted text-sm mt-6">
                    Already have an account? <a href="#/login" className="text-accent font-medium hover:underline">Sign in</a>
                </p>
                <LegalLinks className="text-center mt-4 mb-8" />
            </div>
        </div>
    );
}
