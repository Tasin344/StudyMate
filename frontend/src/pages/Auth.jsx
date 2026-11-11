import React, { useState } from 'react';
import { Logo } from '../components/ui';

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
                        <label className="block text-xs font-semibold text-ink-muted uppercase tracking-widest mb-2">Username</label>
                        <input type="text" value={username} onChange={e => setUsername(e.target.value)}
                               className="w-full px-4 py-3.5 rounded-xl bg-white/5 border border-white/10 text-ink placeholder-ink-muted/50 focus:border-accent focus:ring-2 focus:ring-accent/20 focus:outline-none transition"
                               placeholder="Enter your username" autoFocus required />
                    </div>
                    <div>
                        <label className="block text-xs font-semibold text-ink-muted uppercase tracking-widest mb-2">Password</label>
                        <input type="password" value={password} onChange={e => setPassword(e.target.value)}
                               className="w-full px-4 py-3.5 rounded-xl bg-white/5 border border-white/10 text-ink placeholder-ink-muted/50 focus:border-accent focus:ring-2 focus:ring-accent/20 focus:outline-none transition"
                               placeholder="Enter your password" required />
                    </div>
                    <button type="submit" disabled={loading}
                            className="w-full py-3.5 rounded-xl bg-accent text-zinc-950 font-semibold text-lg hover:bg-accent/90 transition-all duration-200 disabled:opacity-50 disabled:cursor-not-allowed shadow-lg shadow-accent/25">
                        {loading ? 'Signing in...' : 'Sign in'}
                    </button>
                </form>

                <p className="text-center text-ink-muted text-sm mt-8">
                    New to StudyMate? <a href="#/register" className="text-accent font-medium hover:underline">Create an account</a>
                </p>
            </div>
        </div>
    );
}

// ─── Register Page ─────────────────────────────────────────────────────────────
export function RegisterPage({ onRegister }) {
    const [form, setForm] = useState({ username: '', email: '', full_name: '', password: '', password_confirm: '', institution: '' });
    const [error, setError] = useState('');
    const [loading, setLoading] = useState(false);
    const set = (k, v) => setForm(f => ({ ...f, [k]: v }));

    const submit = async (e) => {
        e.preventDefault();
        setLoading(true); setError('');
        try {
            const res = await onRegister({ ...form, preferred_language: 'en' });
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
                        <label className="block text-xs font-semibold text-ink-muted uppercase tracking-widest mb-2">Username</label>
                        <input type="text" value={form.username} onChange={e => set('username', e.target.value)}
                               className={cls} placeholder="username" required />
                    </div>
                    <div>
                        <label className="block text-xs font-semibold text-ink-muted uppercase tracking-widest mb-2">Full name</label>
                        <input type="text" value={form.full_name} onChange={e => set('full_name', e.target.value)}
                               className={cls} placeholder="Your name" />
                    </div>
                    <div>
                        <label className="block text-xs font-semibold text-ink-muted uppercase tracking-widest mb-2">Email</label>
                        <input type="email" value={form.email} onChange={e => set('email', e.target.value)}
                               className={cls} placeholder="you@example.com" required />
                    </div>
                    <div>
                        <label className="block text-xs font-semibold text-ink-muted uppercase tracking-widest mb-2">Institution</label>
                        <input type="text" value={form.institution} onChange={e => set('institution', e.target.value)}
                               className={cls} placeholder="Your university" />
                    </div>
                    <div>
                        <label className="block text-xs font-semibold text-ink-muted uppercase tracking-widest mb-2">Password</label>
                        <input type="password" value={form.password} onChange={e => set('password', e.target.value)}
                               className={cls} placeholder="password" required />
                    </div>
                    <div>
                        <label className="block text-xs font-semibold text-ink-muted uppercase tracking-widest mb-2">Confirm password</label>
                        <input type="password" value={form.password_confirm} onChange={e => set('password_confirm', e.target.value)}
                               className={cls} placeholder="confirm" required />
                    </div>
                    <button type="submit" disabled={loading}
                            className="w-full py-3.5 rounded-xl bg-accent text-zinc-950 font-semibold text-lg hover:bg-accent/90 transition-all duration-200 disabled:opacity-50">
                        {loading ? 'Creating...' : 'Create account'}
                    </button>
                </form>

                <p className="text-center text-ink-muted text-sm mt-6">
                    Already have an account? <a href="#/login" className="text-accent font-medium hover:underline">Sign in</a>
                </p>
            </div>
        </div>
    );
}
