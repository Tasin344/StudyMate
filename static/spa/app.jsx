const { useState, useEffect, useCallback, useMemo, useRef } = React;

// ─── API Client ────────────────────────────────────────────────────────────────
const API = {
    base: '/api',
    token: null,
    setToken(t) { this.token = t; },
    clearToken() { this.token = null; },
    getCsrf() {
        const m = document.cookie.match(/csrftoken=([^;]+)/);
        return m ? decodeURIComponent(m[1]) : null;
    },
    async request(method, path, body) {
        const headers = { 'Content-Type': 'application/json' };
        if (this.token) headers['Authorization'] = 'Token ' + this.token;
        const csrf = this.getCsrf();
        if (csrf && method !== 'GET') headers['X-CSRFToken'] = csrf;
        const res = await fetch(this.base + path, {
            method, headers,
            credentials: 'include',
            body: body ? JSON.stringify(body) : undefined,
        });
        if (res.status === 401) { this.clearToken(); window.location.hash = '#/login'; return null; }
        if (!res.ok) {
            const err = await res.json().catch(() => ({}));
            throw new Error(err?.error?.message || err?.detail || res.statusText);
        }
        if (res.status === 204) return null;
        return res.json();
    },
    async upload(path, formData) {
        const headers = {};
        if (this.token) headers['Authorization'] = 'Token ' + this.token;
        const csrf = this.getCsrf();
        if (csrf) headers['X-CSRFToken'] = csrf;
        const res = await fetch(this.base + path, {
            method: 'POST', headers, credentials: 'include', body: formData,
        });
        if (res.status === 401) { this.clearToken(); window.location.hash = '#/login'; return null; }
        if (!res.ok) {
            const err = await res.json().catch(() => ({}));
            throw new Error(err?.error?.message || err?.detail || res.statusText);
        }
        return res.json();
    },
    get(p) { return this.request('GET', p); },
    async patchForm(path, formData) {
        const headers = {};
        if (this.token) headers['Authorization'] = 'Token ' + this.token;
        const csrf = this.getCsrf();
        if (csrf) headers['X-CSRFToken'] = csrf;
        const res = await fetch(this.base + path, {
            method: 'PATCH', headers, credentials: 'include', body: formData,
        });
        if (res.status === 401) { this.clearToken(); window.location.hash = '#/login'; return null; }
        if (!res.ok) {
            const err = await res.json().catch(() => ({}));
            throw new Error(err?.error?.message || err?.detail || res.statusText);
        }
        return res.json();
    },
    post(p, b) { return this.request('POST', p, b); },
    patch(p, b) { return this.request('PATCH', p, b); },
    delete(p) { return this.request('DELETE', p); },
};

// ─── Hooks ─────────────────────────────────────────────────────────────────────
function useAuth() {
    const [user, setUser] = useState(null);
    const [loading, setLoading] = useState(true);
    useEffect(() => {
        let mounted = true;
        API.get('/auth/profile/').then(u => { if (mounted && u) setUser(u); if (mounted) setLoading(false); }).catch(() => { if (mounted) setLoading(false); });
        return () => { mounted = false; };
    }, []);
    const login = async (username, password) => {
        const res = await API.post('/auth/login/', { username, password });
        if (res) { API.setToken(res.token); setUser(res.user); }
        return res;
    };
    const logout = async () => {
        try { await API.post('/auth/logout/'); }
        finally { API.clearToken(); setUser(null); }
    };
    const register = async (data) => {
        const res = await API.post('/auth/register/', data);
        if (res) { API.setToken(res.token); setUser(res.user); }
        return res;
    };
    return { user, loading, login, register, logout, setUser };
}

function useHashRoute() {
    const [route, setRoute] = useState(window.location.hash || '#/');
    useEffect(() => {
        const handler = () => setRoute(window.location.hash || '#/');
        window.addEventListener('hashchange', handler);
        return () => window.removeEventListener('hashchange', handler);
    }, []);
    const navigate = (r) => { window.location.hash = r; };
    return { route, navigate };
}

// ─── PWA Install ───────────────────────────────────────────────────────────────
let deferredInstallPrompt = null;

function usePWAInstall() {
    const [installable, setInstallable] = useState(false);
    useEffect(() => {
        const handleBeforeInstall = (e) => {
            e.preventDefault();
            deferredInstallPrompt = e;
            window.__deferredInstallPrompt = e;
            setInstallable(true);
        };
        const handleInstalled = () => {
            deferredInstallPrompt = null;
            window.__deferredInstallPrompt = null;
            setInstallable(false);
        };
        window.addEventListener('beforeinstallprompt', handleBeforeInstall);
        window.addEventListener('appinstalled', handleInstalled);
        if ('serviceWorker' in navigator) {
            navigator.serviceWorker.register('/sw.js').catch(() => {});
        }
        return () => {
            window.removeEventListener('beforeinstallprompt', handleBeforeInstall);
            window.removeEventListener('appinstalled', handleInstalled);
        };
    }, []);
    return { installable, setInstallable };
}

async function install() {
    const e = (typeof deferredInstallPrompt !== 'undefined' ? deferredInstallPrompt : null) || window.__deferredInstallPrompt;
    if (!e) return false;
    if (typeof deferredInstallPrompt !== 'undefined') deferredInstallPrompt = null;
    window.__deferredInstallPrompt = null;
    e.prompt();
    const result = await e.userChoice;
    return result.outcome === 'accepted';
}
window.install = install;

function InstallBanner({ installable, onInstall, onDismiss }) {
    if (!installable) return null;
    return (
        <div className="fixed bottom-4 left-1/2 -translate-x-1/2 z-50 flex items-center gap-3 px-4 py-3 rounded-2xl glass border border-white/10 shadow-xl">
            <span className="text-sm">Install StudyMate for quick access</span>
            <button onClick={onInstall} className="px-3 py-1.5 rounded-lg bg-accent text-white text-sm font-semibold hover:bg-accent/90 transition">Install</button>
            <button onClick={onDismiss} className="px-3 py-1.5 rounded-lg text-ink-muted text-sm hover:text-ink transition">Dismiss</button>
        </div>
    );
}

// ─── Components ────────────────────────────────────────────────────────────────

function Logo({ size = 28 }) {
    const gradId = useState(() => 'lg-' + Math.random().toString(36).slice(2))[0];
    return (
        <svg width={size} height={size} viewBox="0 0 32 32" aria-hidden="true">
            <defs>
                <linearGradient id={gradId} x1="0" y1="0" x2="1" y2="1">
                    <stop offset="0" stopColor="#f97316" />
                    <stop offset="1" stopColor="#ea580c" />
                </linearGradient>
            </defs>
            <rect x="2" y="2" width="28" height="28" rx="9" fill={`url(#${gradId})`} />
            <path d="M9 11.5h14M9 16h9M9 20.5h11" stroke="#fff" strokeWidth="2" strokeLinecap="round" />
            <circle cx="23.5" cy="20.5" r="2.2" fill="#fff" />
        </svg>
    );
}

function Shell({ user, onLogout, children }) {
    const { route, navigate } = useHashRoute();
    const [dark, setDark] = useState(() => localStorage.getItem('sm_theme') !== 'light');
    useEffect(() => {
        document.documentElement.classList.toggle('dark', dark);
        document.documentElement.classList.toggle('light', !dark);
        localStorage.setItem('sm_theme', dark ? 'dark' : 'light');
        document.body.style.background = dark ? '#09090b' : '#fafaf9';
        document.body.style.color = dark ? '#fafafa' : '#18181b';
    }, [dark]);
    useEffect(() => {
        let lastFocused = null;
        const handler = (e) => {
            if (e.key !== 'Escape') return;
            lastFocused = document.activeElement;
            // Prefer the Bootstrap modal API when available.
            if (window.bootstrap && window.bootstrap.Modal) {
                document.querySelectorAll('.modal.show').forEach((el) => {
                    const instance = window.bootstrap.Modal.getInstance(el);
                    if (instance) instance.hide();
                });
            }
            // Fall back to any open custom dialog.
            const dialog = document.querySelector('[role="dialog"][aria-modal="true"]') || document.querySelector('[role="dialog"]');
            if (dialog) dialog.click();
            // Restore focus to the element that opened the modal/dialog.
            window.requestAnimationFrame(() => {
                if (lastFocused && document.contains(lastFocused)) {
                    try { lastFocused.focus(); } catch (err) { /* ignore */ }
                }
            });
        };
        window.addEventListener('keydown', handler);
        return () => window.removeEventListener('keydown', handler);
    }, []);
        const navItems = [
        { path: '#/', icon: 'bi-grid-1x2', label: 'Dashboard' },
        { path: '#/planner', icon: 'bi-calendar-check', label: 'Planner' },
        { path: '#/analytics', icon: 'bi-graph-up', label: 'Analytics' },
        { path: '#/courses', icon: 'bi-journal-bookmark', label: 'Courses' },
        { path: '#/quizzes', icon: 'bi-patch-question', label: 'Quizzes' },
        { path: '#/documents', icon: 'bi-file-earmark', label: 'Library' },
        { path: '#/chat', icon: 'bi-chat-dots', label: 'Tutor' },
        { path: '#/profile', icon: 'bi-person-circle', label: 'Profile' },
    ];
    return (
        <div className="min-h-screen">
            <div className="mesh-bg" />
            {/* Top nav */}
            <header className="sticky top-0 z-50 glass border-b border-white/5">
                <div className="max-w-7xl mx-auto px-6 h-16 flex items-center justify-between">
                    <a href="#/" className="flex items-center gap-2.5 no-underline">
                        <Logo size={32} />
                        <span className="font-display font-semibold text-lg tracking-tight">
                            StudyMate<span className="text-accent">AI</span>
                        </span>
                    </a>
                    <nav className="hidden md:flex items-center gap-1">
                        {navItems.map(n => (
                            <a key={n.path} href={n.path}
                               className={`px-3.5 py-2 rounded-lg text-sm font-medium transition-all duration-200 ${
                                   route === n.path || route.startsWith(n.path + '/')
                                       ? 'text-accent bg-accent/10'
                                       : 'text-ink-muted hover:text-ink hover:bg-white/5'
                               }`}>
                                <i className={`bi ${n.icon} mr-1.5`} />{n.label}
                            </a>
                        ))}
                    </nav>
                    <div className="flex items-center gap-3">
                        <button onClick={() => setDark(d => !d)} aria-label="Toggle theme"
                                className="w-9 h-9 rounded-lg flex items-center justify-center text-ink-muted hover:text-ink hover:bg-white/5 transition">
                            <i className={`bi ${dark ? 'bi-moon-stars' : 'bi-sun'}`} />
                        </button>
                        <div className="relative group">
                            <button className="w-9 h-9 rounded-full bg-accent/20 text-accent font-semibold text-sm flex items-center justify-center">
                                {user?.username?.[0]?.toUpperCase() || '?'}
                            </button>
                            <div className="absolute right-0 top-full mt-2 w-56 glass rounded-xl py-2 opacity-0 invisible group-hover:opacity-100 group-hover:visible transition-all duration-200 shadow-2xl">
                                <div className="px-4 py-2 border-b border-white/5">
                                    <p className="text-sm font-medium">{user?.username}</p>
                                    <p className="text-xs text-ink-muted">{user?.email}</p>
                                </div>
                                <a href="#/progress" className="flex items-center gap-2 px-4 py-2 text-sm text-ink-muted hover:text-ink hover:bg-white/5">
                                    <i className="bi bi-graph-up" /> Progress
                                </a>
                                <a href="#/knowledge-map" className="flex items-center gap-2 px-4 py-2 text-sm text-ink-muted hover:text-ink hover:bg-white/5">
                                    <i className="bi bi-diagram-3" /> Knowledge map
                                </a>
                                <button onClick={onLogout} className="w-full flex items-center gap-2 px-4 py-2 text-sm text-rose hover:bg-rose/10">
                                    <i className="bi bi-box-arrow-right" /> Sign out
                                </button>
                            </div>
                        </div>
                    </div>
                </div>
            </header>

            {/* Mobile bottom nav */}
            <nav className="fixed bottom-0 left-0 right-0 z-50 glass border-t border-white/5 md:hidden flex justify-around py-2">
                {navItems.map(n => (
                    <a key={n.path} href={n.path}
                       className={`flex flex-col items-center gap-0.5 px-3 py-1 rounded-lg text-[10px] ${
                           route === n.path ? 'text-accent' : 'text-ink-muted'
                       }`}>
                        <i className={`bi ${n.icon} text-lg`} />
                        <span>{n.label}</span>
                    </a>
                ))}
            </nav>

            <main className="max-w-7xl mx-auto px-6 py-8 pb-24 md:pb-8">
                {children}
            </main>
        </div>
    );
}

// ─── Login Page ────────────────────────────────────────────────────────────────
function LoginPage({ onLogin }) {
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
                            className="w-full py-3.5 rounded-xl bg-accent text-white font-semibold text-lg hover:bg-accent/90 transition-all duration-200 disabled:opacity-50 disabled:cursor-not-allowed shadow-lg shadow-accent/25">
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
function RegisterPage({ onRegister }) {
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
                            className="w-full py-3.5 rounded-xl bg-accent text-white font-semibold text-lg hover:bg-accent/90 transition-all duration-200 disabled:opacity-50">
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

// ─── Dashboard Page ────────────────────────────────────────────────────────────
function DashboardPage() {
    const [data, setData] = useState(null);
    const [loading, setLoading] = useState(true);
    useEffect(() => {
        let mounted = true;
        API.get('/dashboard/summary/').then(d => { if (mounted) { setData(d); setLoading(false); } }).catch(() => { if (mounted) setLoading(false); });
        return () => { mounted = false; };
    }, []);

    if (loading) return <LoadingSkeleton />;
    if (!data) return <EmptyState icon="bi-exclamation-circle" title="Couldn't load dashboard" />;

    const stats = data || {};
    return (
        <div className="space-y-8">
            {/* Hero */}
            <div className="relative overflow-hidden rounded-3xl bg-gradient-to-br from-accent/10 via-violet/5 to-transparent border border-white/5 p-8 md:p-12">
                <div className="absolute inset-0 opacity-30" style={{
                    background: 'radial-gradient(circle at 20% 50%, rgba(249,115,22,0.15), transparent 50%), radial-gradient(circle at 80% 20%, rgba(139,92,246,0.1), transparent 50%)'
                }} />
                <div className="relative">
                    <p className="text-accent font-mono text-xs uppercase tracking-widest mb-3">Dashboard</p>
                    <h1 className="font-display text-5xl md:text-6xl font-semibold tracking-tight leading-[0.95] mb-4">
                        Welcome back
                    </h1>
                    <p className="text-ink-muted text-lg max-w-xl">
                        {stats.documents || 0} sources · {stats.questions_asked || 0} questions asked · {stats.flashcards_due || 0} cards due
                    </p>
                    <div className="flex flex-wrap gap-3 mt-8">
                        <a href="#/chat" className="px-5 py-3 rounded-xl bg-accent text-white font-semibold hover:bg-accent/90 transition shadow-lg shadow-accent/25">
                            <i className="bi bi-chat-dots mr-2" />Ask the tutor
                        </a>
                        <a href="#/courses" className="px-5 py-3 rounded-xl glass text-ink font-medium hover:bg-white/10 transition">
                            <i className="bi bi-plus-lg mr-2" />New course
                        </a>
                    </div>
                </div>
            </div>

            {/* Bento stats */}
            <div className="bento">
                <div className="bento-2 bento-tall glass rounded-3xl p-6 flex flex-col justify-between group hover:border-accent/30 transition-all duration-300">
                    <div>
                        <p className="text-xs font-mono uppercase tracking-widest text-ink-muted mb-4">Day streak</p>
                        <div className="font-display text-8xl font-bold leading-none text-accent">{stats.streak_days || 0}</div>
                        <p className="text-ink-muted mt-2">days in a row</p>
                    </div>
                    <div className="flex items-center gap-2 text-ink-muted text-sm">
                        <i className="bi bi-fire text-accent" />
                        <span>Keep the momentum going</span>
                    </div>
                </div>
                <div className="glass rounded-3xl p-6 group hover:border-violet/30 transition-all duration-300">
                    <p className="text-xs font-mono uppercase tracking-widest text-ink-muted mb-3">Documents</p>
                    <div className="font-display text-5xl font-bold leading-none">{stats.documents || 0}</div>
                    <p className="text-ink-muted text-sm mt-2">{stats.pages || 0} pages indexed</p>
                </div>
                <div className="glass rounded-3xl p-6 group hover:border-emerald/30 transition-all duration-300">
                    <p className="text-xs font-mono uppercase tracking-widest text-ink-muted mb-3">Questions</p>
                    <div className="font-display text-5xl font-bold leading-none">{stats.questions_asked || 0}</div>
                    <p className="text-ink-muted text-sm mt-2">to the AI tutor</p>
                </div>
                <div className="bento-2 glass rounded-3xl p-6 group hover:border-rose/30 transition-all duration-300">
                    <div className="flex items-end justify-between">
                        <div>
                            <p className="text-xs font-mono uppercase tracking-widest text-ink-muted mb-3">Average score</p>
                            <div className="font-display text-6xl font-bold leading-none">{stats.average_score || 0}%</div>
                            <p className="text-ink-muted text-sm mt-2">best {stats.best_score || 0}%</p>
                        </div>
                        <div className="w-24 h-24 rounded-full border-4 border-accent/20 flex items-center justify-center">
                            <div className="w-16 h-16 rounded-full bg-accent/10 flex items-center justify-center">
                                <i className="bi bi-graph-up text-accent text-xl" />
                            </div>
                        </div>
                    </div>
                </div>
                <div className="glass rounded-3xl p-6 group hover:border-accent/30 transition-all duration-300">
                    <p className="text-xs font-mono uppercase tracking-widest text-ink-muted mb-3">Courses</p>
                    <div className="font-display text-5xl font-bold leading-none">{stats.courses || 0}</div>
                </div>
                <div className="glass rounded-3xl p-6 group hover:border-violet/30 transition-all duration-300">
                    <p className="text-xs font-mono uppercase tracking-widest text-ink-muted mb-3">Quizzes</p>
                    <div className="font-display text-5xl font-bold leading-none">{stats.quizzes || 0}</div>
                </div>
                <div className="glass rounded-3xl p-6 group hover:border-emerald/30 transition-all duration-300">
                    <p className="text-xs font-mono uppercase tracking-widest text-ink-muted mb-3">Flashcards due</p>
                    <div className="font-display text-5xl font-bold leading-none">{stats.flashcards_due || 0}</div>
                </div>
            </div>

            {/* Quick actions */}
            <div className="glass rounded-3xl p-6">
                <h2 className="font-display text-xl font-semibold mb-4 flex items-center gap-2">
                    <i className="bi bi-lightning-charge text-accent" /> Quick actions
                </h2>
                <div className="grid grid-cols-2 md:grid-cols-3 gap-3">
                    <QuickAction icon="bi-calendar2-check" label="Daily review" href="#/quizzes" />
                    <QuickAction icon="bi-diagram-3" label="Knowledge map" href="#/knowledge-map" />
                    <QuickAction icon="bi-calendar-check" label="Planner" href="#/planner" />
                    <QuickAction icon="bi-scissors" label="Clip URL" href="#/documents" />
                    <QuickAction icon="bi-journal-plus" label="New note" href="#/planner" />
                    <QuickAction icon="bi-chat-dots" label="New chat" href="#/chat" />
                </div>
            </div>
        </div>
    );
}

// ─── Progress Page ─────────────────────────────────────────────────────────────
function ProgressPage() {
    const [summary, setSummary] = useState(null);
    const [scores, setScores] = useState([]);
    const [loading, setLoading] = useState(true);
    useEffect(() => {
        let mounted = true;
        Promise.all([
            API.get('/dashboard/summary/').catch(() => null),
            API.get('/dashboard/scores/').catch(() => []),
        ]).then(([s, sc]) => {
            if (!mounted) return;
            setSummary(s);
            setScores(Array.isArray(sc) ? sc : (sc?.results || []));
            setLoading(false);
        });
        return () => { mounted = false; };
    }, []);
    if (loading) return <LoadingSkeleton />;
    const stats = summary || {};
    return (
        <div className="space-y-8">
            <div>
                <p className="text-accent font-mono text-xs uppercase tracking-widest mb-2">Progress</p>
                <h1 className="font-display text-5xl font-semibold tracking-tight leading-[0.95]">Your progress</h1>
            </div>
            <div className="bento">
                <div className="glass rounded-3xl p-6">
                    <p className="text-xs font-mono uppercase tracking-widest text-ink-muted mb-3">Average score</p>
                    <div className="font-display text-5xl font-bold leading-none">{stats.average_score || 0}%</div>
                </div>
                <div className="glass rounded-3xl p-6">
                    <p className="text-xs font-mono uppercase tracking-widest text-ink-muted mb-3">Best score</p>
                    <div className="font-display text-5xl font-bold leading-none">{stats.best_score || 0}%</div>
                </div>
                <div className="glass rounded-3xl p-6">
                    <p className="text-xs font-mono uppercase tracking-widest text-ink-muted mb-3">Quizzes</p>
                    <div className="font-display text-5xl font-bold leading-none">{stats.quizzes || 0}</div>
                </div>
            </div>
            {scores.length > 0 && (
                <div className="glass rounded-3xl p-6">
                    <h2 className="font-display text-xl font-semibold mb-4">Recent scores</h2>
                    <ul className="space-y-2">
                        {scores.map((s, i) => (
                            <li key={i} className="flex justify-between text-sm">
                                <span>{s.quiz_title || s.title || 'Quiz'}</span>
                                <span className="text-accent font-semibold">{s.percentage ?? s.score}%</span>
                            </li>
                        ))}
                    </ul>
                </div>
            )}
        </div>
    );
}

function TaskRow({ icon, color, title, action, href }) {
    const colorMap = {
        accent: { bg: 'bg-accent/10', text: 'text-accent' },
        violet: { bg: 'bg-violet/10', text: 'text-violet' },
        emerald: { bg: 'bg-emerald/10', text: 'text-emerald' },
        rose: { bg: 'bg-rose/10', text: 'text-rose' },
    };
    const c = colorMap[color] || colorMap.accent;
    return (
        <a href={href} className="flex items-center gap-3 py-3 px-4 rounded-xl hover:bg-white/5 transition group">
            <div className={`w-9 h-9 rounded-lg ${c.bg} flex items-center justify-center`}>
                <i className={`bi ${icon} ${c.text}`} />
            </div>
            <div className="flex-1 min-w-0">
                <p className="text-sm font-medium">{title}</p>
            </div>
            <span className="text-xs text-ink-muted group-hover:text-accent transition">{action} →</span>
        </a>
    );
}

function QuickAction({ icon, label, href }) {
    return (
        <a href={href} className="flex items-center gap-3 p-3 rounded-xl bg-white/5 hover:bg-white/10 transition group">
            <i className={`bi ${icon} text-accent`} />
            <span className="text-sm font-medium">{label}</span>
        </a>
    );
}

function LoadingSkeleton() {
    return (
        <div className="space-y-6 animate-pulse">
            <div className="h-48 rounded-3xl bg-white/5" />
            <div className="bento">
                <div className="bento-2 bento-tall rounded-3xl bg-white/5" />
                <div className="rounded-3xl bg-white/5" />
                <div className="rounded-3xl bg-white/5" />
                <div className="bento-2 rounded-3xl bg-white/5" />
            </div>
        </div>
    );
}

function EmptyState({ icon, title, desc }) {
    return (
        <div className="text-center py-20">
            <i className={`bi ${icon} text-4xl text-ink-muted/30 block mb-4`} />
            <h3 className="font-display text-2xl font-semibold mb-2">{title}</h3>
            {desc && <p className="text-ink-muted">{desc}</p>}
        </div>
    );
}

// ─── Planner Page ──────────────────────────────────────────────────────────────
function PlannerPage() {
    const [deadlines, setDeadlines] = useState([]);
    const [assignments, setAssignments] = useState([]);
    const [notes, setNotes] = useState([]);
    const [courses, setCourses] = useState([]);
    const [loading, setLoading] = useState(true);
    const [showDeadline, setShowDeadline] = useState(false);
    const [showAssignment, setShowAssignment] = useState(false);
    const [todos, setTodos] = useState(() => {
        try { return JSON.parse(localStorage.getItem('studymate_todos') || '[]'); } catch { return []; }
    });
    const [newTodo, setNewTodo] = useState('');
    const [todoFilter, setTodoFilter] = useState('all');

    const saveTodos = (t) => { setTodos(t); try { localStorage.setItem('studymate_todos', JSON.stringify(t)); } catch {} };

    const addTodo = () => {
        if (!newTodo.trim()) return;
        const t = [...todos, { id: Date.now(), text: newTodo.trim(), status: 'todo' }];
        saveTodos(t);
        setNewTodo('');
    };

    const moveTodo = (id, status) => {
        saveTodos(todos.map(t => t.id === id ? { ...t, status } : t));
    };

    const deleteTodo = (id) => {
        saveTodos(todos.filter(t => t.id !== id));
    };

    const deleteDeadline = async (id) => {
        if (!confirm('Delete this deadline?')) return;
        try { await API.delete(`/deadlines/${id}/`); setDeadlines(prev => prev.filter(d => d.id !== id)); } catch {}
    };
    const deleteAssignment = async (id) => {
        if (!confirm('Delete this assignment?')) return;
        try {
            await API.delete(`/assignments/${id}/`);
            setAssignments(prev => prev.filter(a => a.id !== id));
            saveTodos(todos.filter(t => t.assignmentId !== id));
        } catch {}
    };
    const deleteNote = async (id) => {
        if (!confirm('Delete this note?')) return;
        try { await API.delete(`/notes/${id}/`); setNotes(prev => prev.filter(n => n.id !== id)); } catch {}
    };

    const updateAssignmentStatus = async (id, status) => {
        try {
            const updated = await API.patch(`/assignments/${id}/`, { status });
            setAssignments(prev => prev.map(a => a.id === id ? { ...a, status: updated.status || status } : a));
            saveTodos(todos.map(t => t.assignmentId === id ? { ...t, status: status === 'todo' ? 'todo' : status === 'in_progress' ? 'in_progress' : 'done' } : t));
        } catch {}
    };

    const syncTodosWithAssignments = (assignments) => {
        const existingIds = new Set(todos.map(t => t.assignmentId).filter(Boolean));
        const newTodos = [...todos];
        assignments.forEach(a => {
            if (!existingIds.has(a.id)) {
                newTodos.push({ id: Date.now() + Math.random(), text: a.title, status: a.status === 'todo' ? 'todo' : a.status === 'in_progress' ? 'in_progress' : 'done', assignmentId: a.id });
            } else {
                const idx = newTodos.findIndex(t => t.assignmentId === a.id);
                if (idx >= 0) {
                    newTodos[idx] = { ...newTodos[idx], text: a.title, status: a.status === 'todo' ? 'todo' : a.status === 'in_progress' ? 'in_progress' : 'done' };
                }
            }
        });
        const assignmentIds = new Set(assignments.map(a => a.id));
        const filtered = newTodos.filter(t => !t.assignmentId || assignmentIds.has(t.assignmentId));
        saveTodos(filtered);
    };

    const [editingDeadline, setEditingDeadline] = useState(null);
    const [editDeadlineTitle, setEditDeadlineTitle] = useState('');

    const startEditDeadline = (d) => {
        setEditingDeadline(d.id);
        setEditDeadlineTitle(d.title);
    };

    const saveEditDeadline = async (id) => {
        if (!editDeadlineTitle.trim()) { setEditingDeadline(null); return; }
        try {
            const updated = await API.patch(`/deadlines/${id}/`, { title: editDeadlineTitle.trim() });
            setDeadlines(prev => prev.map(d => d.id === id ? { ...d, title: updated.title || editDeadlineTitle.trim() } : d));
        } catch {}
        setEditingDeadline(null);
    };
    const [editingAssignment, setEditingAssignment] = useState(null);
    const [editTitle, setEditTitle] = useState('');

    const startEditAssignment = (a) => {
        setEditingAssignment(a.id);
        setEditTitle(a.title);
    };

    const saveEditAssignment = async (id) => {
        if (!editTitle.trim()) { setEditingAssignment(null); return; }
        try {
            const updated = await API.patch(`/assignments/${id}/`, { title: editTitle.trim() });
            setAssignments(prev => prev.map(a => a.id === id ? { ...a, title: updated.title || editTitle.trim() } : a));
            saveTodos(todos.map(t => t.assignmentId === id ? { ...t, text: editTitle.trim() } : t));
        } catch {}
        setEditingAssignment(null);
    };

    const load = useCallback(() => {
        let mounted = true;
        Promise.all([
            API.get('/deadlines/').catch(() => []),
            API.get('/assignments/').catch(() => []),
            API.get('/notes/').catch(() => []),
            API.get('/courses/').catch(() => []),
        ]).then(([d, a, n, c]) => {
            if (!mounted) return;
            setDeadlines(d?.results || d || []);
            setAssignments(a?.results || a || []);
            setNotes(n?.results || n || []);
            setCourses(c?.results || c || []);
            syncTodosWithAssignments(a?.results || a || []);
            setLoading(false);
        }).catch(() => { if (mounted) setLoading(false); });
        return () => { mounted = false; };
    }, []);

    useEffect(() => { const cleanup = load(); return cleanup; }, [load]);

    const cls = "w-full px-4 py-3 rounded-xl bg-white/5 border border-white/10 text-ink placeholder-ink-muted/50 focus:border-accent focus:ring-2 focus:ring-accent/20 focus:outline-none transition";

    if (loading) return <LoadingSkeleton />;

    return (
        <div className="space-y-8">
            <div className="flex items-end justify-between">
                <div>
                    <p className="text-accent font-mono text-xs uppercase tracking-widest mb-2">Planner</p>
                    <h1 className="font-display text-5xl font-semibold tracking-tight leading-[0.95]">Your plan</h1>
                </div>
                <div className="flex gap-3">
                    <button onClick={() => setShowDeadline(true)} className="px-4 py-2 rounded-xl glass text-sm font-medium hover:bg-white/10 transition">
                        <i className="bi bi-calendar-plus mr-2" />Deadline
                    </button>
                    <button onClick={() => setShowAssignment(true)} className="px-4 py-2 rounded-xl bg-accent text-white text-sm font-semibold hover:bg-accent/90 transition">
                        <i className="bi bi-plus-lg mr-2" />Assignment
                    </button>
                </div>
            </div>

            <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
                {/* Deadlines column */}
                <div className="glass rounded-3xl p-6">
                    <h2 className="font-display text-lg font-semibold mb-4 flex items-center gap-2">
                        <i className="bi bi-calendar-event text-accent" /> Deadlines
                    </h2>
                    <div className="space-y-3">
                        {deadlines.length === 0 && <p className="text-ink-muted text-sm">No upcoming deadlines.</p>}
                        {deadlines.map(d => (
                            <div key={d.id} className="flex items-center gap-3 py-2 border-b border-white/5 last:border-0 group">
                                <input type="checkbox" checked={d.completed} onChange={async () => {
                                    try {
                                        const updated = await API.patch(`/deadlines/${d.id}/`, { completed: !d.completed });
                                        setDeadlines(prev => prev.map(dd => dd.id === d.id ? { ...dd, completed: updated.completed ?? !d.completed } : dd));
                                    } catch {}
                                }} className="w-4 h-4 rounded accent-accent" />
                                <div className="flex-1 min-w-0">
                                    {editingDeadline === d.id ? (
                                        <input value={editDeadlineTitle} onChange={e => setEditDeadlineTitle(e.target.value)}
                                               onBlur={() => saveEditDeadline(d.id)}
                                               onKeyDown={e => { if (e.key === 'Enter') saveEditDeadline(d.id); if (e.key === 'Escape') setEditingDeadline(null); }}
                                               autoFocus
                                               className="w-full text-sm px-2 py-1 rounded-lg bg-white/5 border border-accent text-ink focus:outline-none" />
                                    ) : (
                                        <p className={`text-sm font-medium truncate cursor-pointer ${d.completed ? 'line-through text-ink-muted' : ''}`} onClick={() => startEditDeadline(d)} title="Click to edit">{d.title}</p>
                                    )}
                                    <p className="text-xs text-ink-muted">{d.kind} · {new Date(d.due_at).toLocaleDateString()}</p>
                                </div>
                                <button onClick={() => deleteDeadline(d.id)} className="opacity-0 group-hover:opacity-100 text-rose hover:text-rose/80 transition text-xs" title="Delete">
                                    <i className="bi bi-trash" />
                                </button>
                            </div>
                        ))}
                    </div>
                </div>

                {/* Assignments column */}
                <div className="glass rounded-3xl p-6">
                    <h2 className="font-display text-lg font-semibold mb-4 flex items-center gap-2">
                        <i className="bi bi-kanban text-violet" /> Assignments
                    </h2>
                    <div className="space-y-3">
                        {assignments.length === 0 && <p className="text-ink-muted text-sm">No assignments yet.</p>}
                        {assignments.map(a => (
                            <div key={a.id} className="py-2 border-b border-white/5 last:border-0 group">
                                <div className="flex items-center justify-between gap-2">
                                    {editingAssignment === a.id ? (
                                        <input value={editTitle} onChange={e => setEditTitle(e.target.value)}
                                               onBlur={() => saveEditAssignment(a.id)}
                                               onKeyDown={e => { if (e.key === 'Enter') saveEditAssignment(a.id); if (e.key === 'Escape') setEditingAssignment(null); }}
                                               autoFocus
                                               className="flex-1 text-sm px-2 py-1 rounded-lg bg-white/5 border border-accent text-ink focus:outline-none" />
                                    ) : (
                                        <p className="text-sm font-medium truncate flex-1 cursor-pointer" onClick={() => startEditAssignment(a)} title="Click to edit">{a.title}</p>
                                    )}
                                    <button onClick={() => deleteAssignment(a.id)} className="opacity-0 group-hover:opacity-100 text-rose hover:text-rose/80 transition text-xs" title="Delete">
                                        <i className="bi bi-trash" />
                                    </button>
                                </div>
                                <div className="flex items-center gap-2 mt-1">
                                    <select value={a.status} onChange={e => updateAssignmentStatus(a.id, e.target.value)}
                                            className="text-xs px-2 py-1 rounded-lg bg-white/5 border border-white/10 text-ink focus:border-accent focus:outline-none">
                                        <option value="todo">To do</option>
                                        <option value="in_progress">In progress</option>
                                        <option value="submitted">Submitted</option>
                                        <option value="graded">Graded</option>
                                    </select>
                                    {a.due_at && <span className="text-xs text-ink-muted">due {new Date(a.due_at).toLocaleDateString()}</span>}
                                </div>
                            </div>
                        ))}
                    </div>
                </div>

                {/* Notes column */}
                <div className="glass rounded-3xl p-6">
                    <h2 className="font-display text-lg font-semibold mb-4 flex items-center gap-2">
                        <i className="bi bi-journal-text text-emerald" /> Notes
                    </h2>
                    <div className="space-y-3">
                        {notes.length === 0 && <p className="text-ink-muted text-sm">No notes yet.</p>}
                        {notes.map(n => (
                            <div key={n.id} className="py-2 border-b border-white/5 last:border-0 group">
                                <div className="flex items-center justify-between gap-2">
                                    <a href={`#/notes/${n.id}`} className="text-sm font-medium truncate flex-1 hover:text-accent transition">{n.title}</a>
                                    <button onClick={() => deleteNote(n.id)} className="opacity-0 group-hover:opacity-100 text-rose hover:text-rose/80 transition text-xs" title="Delete">
                                        <i className="bi bi-trash" />
                                    </button>
                                </div>
                                <p className="text-xs text-ink-muted">{n.updated_at ? new Date(n.updated_at).toLocaleDateString() : ''}</p>
                            </div>
                        ))}
                    </div>
                </div>
            </div>

            {/* Todo / Checklist */}
            <div className="glass rounded-3xl p-6">
                <h2 className="font-display text-lg font-semibold mb-4 flex items-center gap-2">
                    <i className="bi bi-check2-square text-accent" /> Todo checklist
                </h2>
                <div className="flex gap-2 mb-4">
                    <input value={newTodo} onChange={e => setNewTodo(e.target.value)}
                           onKeyDown={e => { if (e.key === 'Enter') addTodo(); }}
                           placeholder="Add a task..."
                           className="flex-1 px-4 py-2 rounded-xl bg-white/5 border border-white/10 text-ink placeholder-ink-muted/50 focus:border-accent focus:outline-none transition text-sm" />
                    <button onClick={addTodo} className="px-4 py-2 rounded-xl bg-accent text-white text-sm font-semibold hover:bg-accent/90 transition">
                        <i className="bi bi-plus-lg" />
                    </button>
                </div>
                <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
                    {['todo', 'in_progress', 'done'].map(status => (
                        <div key={status} className="bg-white/5 rounded-2xl p-4">
                            <h3 className="text-sm font-semibold text-ink-muted uppercase tracking-wider mb-3">
                                {status === 'todo' ? 'To Do' : status === 'in_progress' ? 'In Progress' : 'Done'}
                            </h3>
                            <div className="space-y-2">
                                {todos.filter(t => t.status === status).map(t => (
                                    <div key={t.id} className="glass rounded-xl p-3 flex items-center gap-2 group">
                                        <span className="flex-1 text-sm truncate">{t.text}</span>
                                        <div className="flex gap-1 opacity-0 group-hover:opacity-100 transition">
                                            {status !== 'todo' && (
                                                <button onClick={() => moveTodo(t.id, 'todo')} className="text-xs px-1.5 py-0.5 rounded bg-white/10 hover:bg-white/20" title="To Do">↩</button>
                                            )}
                                            {status !== 'in_progress' && (
                                                <button onClick={() => moveTodo(t.id, 'in_progress')} className="text-xs px-1.5 py-0.5 rounded bg-amber-500/20 text-amber-400 hover:bg-amber-500/30" title="In Progress">▶</button>
                                            )}
                                            {status !== 'done' && (
                                                <button onClick={() => moveTodo(t.id, 'done')} className="text-xs px-1.5 py-0.5 rounded bg-emerald/20 text-emerald hover:bg-emerald/30" title="Done">✓</button>
                                            )}
                                            <button onClick={() => deleteTodo(t.id)} className="text-xs px-1.5 py-0.5 rounded bg-rose/20 text-rose hover:bg-rose/30" title="Delete">✕</button>
                                        </div>
                                    </div>
                                ))}
                                {todos.filter(t => t.status === status).length === 0 && (
                                    <p className="text-xs text-ink-muted/50 text-center py-2">Empty</p>
                                )}
                            </div>
                        </div>
                    ))}
                </div>
            </div>

            {/* Pomodoro */}
            <div className="glass rounded-3xl p-8 text-center max-w-md mx-auto">
                <h2 className="font-display text-xl font-semibold mb-6 flex items-center justify-center gap-2">
                    <i className="bi bi-stopwatch text-accent" /> Focus timer
                </h2>
                <PomodoroTimer />
            </div>

            {showDeadline && (
                <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm" onClick={() => setShowDeadline(false)} role="dialog" aria-modal="true" aria-label="New deadline">
                    <div className="glass rounded-3xl p-8 w-full max-w-md mx-4" onClick={e => e.stopPropagation()}>
                        <h2 className="font-display text-2xl font-semibold mb-6">New deadline</h2>
                        <DeadlineForm courses={courses} onCreated={(d) => { setDeadlines(prev => [...prev, d].sort((a,b) => new Date(a.due_at) - new Date(b.due_at))); setShowDeadline(false); }} onCancel={() => setShowDeadline(false)} />
                    </div>
                </div>
            )}

            {showAssignment && (
                <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm" onClick={() => setShowAssignment(false)} role="dialog" aria-modal="true" aria-label="New assignment">
                    <div className="glass rounded-3xl p-8 w-full max-w-md mx-4" onClick={e => e.stopPropagation()}>
                        <h2 className="font-display text-2xl font-semibold mb-6">New assignment</h2>
                        <AssignmentForm courses={courses} onCreated={(a) => { setAssignments(prev => [a, ...prev]); syncTodosWithAssignments([a, ...assignments]); setShowAssignment(false); }} onCancel={() => setShowAssignment(false)} />
                    </div>
                </div>
            )}
        </div>
    );
}

function DeadlineForm({ courses, onCreated, onCancel }) {
    const [form, setForm] = useState({ title: '', kind: 'other', due_at: '', notes: '', course: courses[0]?.id || '' });
    const [loading, setLoading] = useState(false);
    const [error, setError] = useState('');
    const set = (k, v) => setForm(f => ({ ...f, [k]: v }));
    const cls = "w-full px-4 py-3 rounded-xl bg-white/5 border border-white/10 text-ink placeholder-ink-muted/50 focus:border-accent focus:ring-2 focus:ring-accent/20 focus:outline-none transition";

    const submit = async (e) => {
        e.preventDefault();
        setLoading(true); setError('');
        try {
            const d = await API.post('/deadlines/', { ...form, course: form.course || null });
            if (d) onCreated(d);
        } catch (err) { setError(err.message); }
        finally { setLoading(false); }
    };

    return (
        <form onSubmit={submit} className="space-y-4">
            {error && <div className="mb-4 px-4 py-3 rounded-xl bg-rose/10 border border-rose/20 text-rose text-sm">{error}</div>}
            <div>
                <label className="block text-xs font-semibold text-ink-muted uppercase tracking-widest mb-2">Title</label>
                <input type="text" value={form.title} onChange={e => set('title', e.target.value)} className={cls} required />
            </div>
            <div className="grid grid-cols-3 gap-3">
                <div>
                    <label className="block text-xs font-semibold text-ink-muted uppercase tracking-widest mb-2">Kind</label>
                    <select value={form.kind} onChange={e => set('kind', e.target.value)} className={cls}>
                        <option value="exam">Exam</option>
                        <option value="assignment">Assignment</option>
                        <option value="quiz">Quiz</option>
                        <option value="project">Project</option>
                        <option value="other">Other</option>
                    </select>
                </div>
                <div>
                    <label className="block text-xs font-semibold text-ink-muted uppercase tracking-widest mb-2">Due date</label>
                    <input type="date" value={form.due_at ? form.due_at.split('T')[0] : ''} onChange={e => set('due_at', e.target.value + (form.due_at?.includes('T') ? 'T' + form.due_at.split('T')[1] : 'T00:00'))} className={cls} required />
                </div>
                <div>
                    <label className="block text-xs font-semibold text-ink-muted uppercase tracking-widest mb-2">Due time</label>
                    <input type="time" value={form.due_at?.includes('T') ? form.due_at.split('T')[1] : ''} onChange={e => set('due_at', (form.due_at?.split('T')[0] || '') + 'T' + e.target.value)} className={cls} />
                </div>
            </div>
            <div>
                <label className="block text-xs font-semibold text-ink-muted uppercase tracking-widest mb-2">Course</label>
                <select value={form.course} onChange={e => set('course', e.target.value)} className={cls}>
                    <option value="">None</option>
                    {courses.map(c => <option key={c.id} value={c.id}>{c.code}</option>)}
                </select>
            </div>
            <div className="flex gap-3 pt-2">
                <button type="button" onClick={onCancel} className="flex-1 py-3 rounded-xl glass text-ink font-medium hover:bg-white/10 transition">Cancel</button>
                <button type="submit" disabled={loading} className="flex-1 py-3 rounded-xl bg-accent text-white font-semibold hover:bg-accent/90 transition disabled:opacity-50">
                    {loading ? 'Creating...' : 'Create'}
                </button>
            </div>
        </form>
    );
}

function AssignmentForm({ courses, onCreated, onCancel }) {
    const [form, setForm] = useState({ title: '', description: '', status: 'todo', due_at: '', course: courses[0]?.id || '' });
    const [loading, setLoading] = useState(false);
    const [error, setError] = useState('');
    const set = (k, v) => setForm(f => ({ ...f, [k]: v }));
    const cls = "w-full px-4 py-3 rounded-xl bg-white/5 border border-white/10 text-ink placeholder-ink-muted/50 focus:border-accent focus:ring-2 focus:ring-accent/20 focus:outline-none transition";

    const submit = async (e) => {
        e.preventDefault();
        setLoading(true); setError('');
        try {
            const a = await API.post('/assignments/', { ...form, course: form.course, due_at: form.due_at || null });
            if (a) onCreated(a);
        } catch (err) { setError(err.message); }
        finally { setLoading(false); }
    };

    return (
        <form onSubmit={submit} className="space-y-4">
            {error && <div className="mb-4 px-4 py-3 rounded-xl bg-rose/10 border border-rose/20 text-rose text-sm">{error}</div>}
            <div>
                <label className="block text-xs font-semibold text-ink-muted uppercase tracking-widest mb-2">Title</label>
                <input type="text" value={form.title} onChange={e => set('title', e.target.value)} className={cls} required />
            </div>
            <div>
                <label className="block text-xs font-semibold text-ink-muted uppercase tracking-widest mb-2">Course</label>
                <select value={form.course} onChange={e => set('course', e.target.value)} className={cls} required>
                    {courses.map(c => <option key={c.id} value={c.id}>{c.code}</option>)}
                </select>
            </div>
            <div>
                <label className="block text-xs font-semibold text-ink-muted uppercase tracking-widest mb-2">Due date</label>
                <input type="date" value={form.due_at ? form.due_at.split('T')[0] : ''} onChange={e => set('due_at', e.target.value + (form.due_at?.includes('T') ? 'T' + form.due_at.split('T')[1] : 'T00:00'))} className={cls} />
            </div>
            <div>
                <label className="block text-xs font-semibold text-ink-muted uppercase tracking-widest mb-2">Due time</label>
                <input type="time" value={form.due_at?.includes('T') ? form.due_at.split('T')[1] : ''} onChange={e => set('due_at', (form.due_at?.split('T')[0] || '') + 'T' + e.target.value)} className={cls} />
            </div>
            <div className="flex gap-3 pt-2">
                <button type="button" onClick={onCancel} className="flex-1 py-3 rounded-xl glass text-ink font-medium hover:bg-white/10 transition">Cancel</button>
                <button type="submit" disabled={loading || !courses || courses.length === 0} className="flex-1 py-3 rounded-xl bg-accent text-white font-semibold hover:bg-accent/90 transition disabled:opacity-50">
                    {loading ? 'Creating...' : 'Create'}
                </button>
            </div>
        </form>
    );
}

function PomodoroTimer() {
    const [secs, setSecs] = useState(25 * 60);
    const [running, setRunning] = useState(false);
    const iv = useRef(null);
    useEffect(() => {
        if (running) {
            iv.current = setInterval(() => setSecs(s => {
                if (s <= 1) { clearInterval(iv.current); setRunning(false); return 25 * 60; }
                return s - 1;
            }), 1000);
        } else if (iv.current) clearInterval(iv.current);
        return () => clearInterval(iv.current);
    }, [running]);
    const fmt = (s) => Math.floor(s / 60) + ':' + String(s % 60).padStart(2, '0');
    return (
        <div>
            <div className="font-display text-7xl font-bold tabular-nums mb-2">{fmt(secs)}</div>
            <p className="text-ink-muted text-sm mb-6">minutes of focus</p>
            <div className="flex gap-3 justify-center">
                <button onClick={() => setRunning(r => !r)}
                        className="px-8 py-3 rounded-xl bg-accent text-white font-semibold hover:bg-accent/90 transition shadow-lg shadow-accent/25">
                    {running ? 'Pause' : 'Start'}
                </button>
                <button onClick={() => { clearInterval(iv.current); setRunning(false); setSecs(25 * 60); }}
                        className="px-8 py-3 rounded-xl glass text-ink font-medium hover:bg-white/10 transition">
                    Reset
                </button>
            </div>
        </div>
    );
}

// ─── Course Creation Modal ─────────────────────────────────────────────────────
function CourseCreateModal({ onClose, onCreated }) {
    const [form, setForm] = useState({ code: '', title: '', description: '', semester: '', instructor: '', color: 'indigo' });
    const [loading, setLoading] = useState(false);
    const [error, setError] = useState('');
    const set = (k, v) => setForm(f => ({ ...f, [k]: v }));

    const submit = async (e) => {
        e.preventDefault();
        setLoading(true); setError('');
        try {
            const course = await API.post('/courses/', form);
            if (course) { onCreated(course); onClose(); }
        } catch (err) { setError(err.message); }
        finally { setLoading(false); }
    };

    const cls = "w-full px-4 py-3 rounded-xl bg-white/5 border border-white/10 text-ink placeholder-ink-muted/50 focus:border-accent focus:ring-2 focus:ring-accent/20 focus:outline-none transition";

    return (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm" onClick={onClose} role="dialog" aria-modal="true" aria-label="New course">
            <div className="glass rounded-3xl p-8 w-full max-w-lg mx-4" onClick={e => e.stopPropagation()}>
                <h2 className="font-display text-2xl font-semibold mb-6">New course</h2>
                {error && <div className="mb-4 px-4 py-3 rounded-xl bg-rose/10 border border-rose/20 text-rose text-sm">{error}</div>}
                <form onSubmit={submit} className="space-y-4">
                    <div className="grid grid-cols-2 gap-3">
                        <div>
                            <label className="block text-xs font-semibold text-ink-muted uppercase tracking-widest mb-2">Code</label>
                            <input type="text" value={form.code} onChange={e => set('code', e.target.value)} className={cls} placeholder="CSE-401" required />
                        </div>
                        <div>
                            <label className="block text-xs font-semibold text-ink-muted uppercase tracking-widest mb-2">Semester</label>
                            <input type="text" value={form.semester} onChange={e => set('semester', e.target.value)} className={cls} placeholder="8th" />
                        </div>
                    </div>
                    <div>
                        <label className="block text-xs font-semibold text-ink-muted uppercase tracking-widest mb-2">Title</label>
                        <input type="text" value={form.title} onChange={e => set('title', e.target.value)} className={cls} placeholder="Software Development IV" required />
                    </div>
                    <div>
                        <label className="block text-xs font-semibold text-ink-muted uppercase tracking-widest mb-2">Instructor</label>
                        <input type="text" value={form.instructor} onChange={e => set('instructor', e.target.value)} className={cls} placeholder="Prof. Name" />
                    </div>
                    <div>
                        <label className="block text-xs font-semibold text-ink-muted uppercase tracking-widest mb-2">Description</label>
                        <textarea value={form.description} onChange={e => set('description', e.target.value)} className={cls} rows={3} placeholder="Course description" />
                    </div>
                    <div className="flex gap-3 pt-2">
                        <button type="button" onClick={onClose} className="flex-1 py-3 rounded-xl glass text-ink font-medium hover:bg-white/10 transition">Cancel</button>
                        <button type="submit" disabled={loading} className="flex-1 py-3 rounded-xl bg-accent text-white font-semibold hover:bg-accent/90 transition disabled:opacity-50">
                            {loading ? 'Creating...' : 'Create'}
                        </button>
                    </div>
                </form>
            </div>
        </div>
    );
}
// ─── Course Tutor (embedded in CourseDetailPage) ──────────────────────────────
function CourseTutor({ courseId, courseCode }) {
    const [session, setSession] = useState(null);
    const [messages, setMessages] = useState([]);
    const [question, setQuestion] = useState('');
    const [asking, setAsking] = useState(false);
    const [loading, setLoading] = useState(true);
    const mountedRef = useRef(true);

    useEffect(() => {
        mountedRef.current = true;
        // Find or create a session for this course
        API.get('/chats/').then(sessions => {
            if (!mountedRef.current) return;
            const list = sessions?.results || sessions || [];
            const existing = list.find(s => s.course === courseId || s.course_id === courseId);
            if (existing) {
                setSession(existing);
                API.get('/chats/' + existing.id + '/').then(detail => {
                    if (mountedRef.current) setMessages(detail?.messages || []);
                }).catch(() => {});
            } else {
                API.post('/chats/', { course: courseId, title: (courseCode || 'Course') + ' tutor' }).then(s => {
                    if (mountedRef.current && s) { setSession(s); setMessages([]); }
                }).catch(() => {});
            }
            setLoading(false);
        }).catch(() => { if (mountedRef.current) setLoading(false); });
        return () => { mountedRef.current = false; };
    }, [courseId]);

    const askQuestion = async (e) => {
        e.preventDefault();
        if (!question.trim() || !session) return;
        const q = question.trim();
        setAsking(true);
        const userMsg = { id: 'user-' + Date.now(), role: 'user', content: q };
        const streamId = 'assistant-stream-' + Date.now();
        setMessages(prev => [...prev, userMsg, { id: streamId, role: 'assistant', content: '' }]);
        let assistantContent = '';
        try {
            const headers = { 'Content-Type': 'application/json' };
            const csrf = API.getCsrf();
            if (csrf) headers['X-CSRFToken'] = csrf;
            const res = await fetch(API.base + '/chats/' + session.id + '/ask_stream/', {
                method: 'POST',
                headers,
                credentials: 'include',
                body: JSON.stringify({ question: q, course: courseId }),
            });
            if (res.status === 401) { API.clearToken(); window.location.hash = '#/login'; return; }
            if (!res.ok) {
                const err = await res.json().catch(() => ({}));
                throw new Error(err?.error?.message || err?.detail || res.statusText);
            }
            const reader = res.body.getReader();
            const decoder = new TextDecoder();
            let buffer = '';
            while (true) {
                const { done, value } = await reader.read();
                if (done) break;
                buffer += decoder.decode(value, { stream: true });
                const lines = buffer.split('\n');
                buffer = lines.pop();
                for (const line of lines) {
                    const trimmed = line.trim();
                    if (!trimmed.startsWith('data:')) continue;
                    const payload = trimmed.slice(5).trim();
                    if (!payload || payload === '[DONE]') continue;
                    let evt;
                    try { evt = JSON.parse(payload); } catch (e) { continue; }
                    if (evt.error) throw new Error(evt.error?.message || 'Streaming failed');
                    const token = evt.token || evt.delta || evt.content || evt.text;
                    if (token) {
                        assistantContent += token;
                        setMessages(prev => prev.map(m => m.id === streamId ? { ...m, content: assistantContent } : m));
                    }
                    const finalMsg = evt.answer || evt.message;
                    if (finalMsg) {
                        setMessages(prev => prev.map(m => m.id === streamId ? finalMsg : m));
                    }
                }
            }
            const detail = await API.get('/chats/' + session.id + '/');
            if (mountedRef.current) setMessages(detail?.messages || []);
            if (mountedRef.current) setQuestion('');
        } catch (err) {
            if (mountedRef.current) {
                setMessages(prev => prev.filter(m => m.id !== streamId && m.id !== userMsg.id));
                alert(err.message);
            }
        } finally {
            if (mountedRef.current) setAsking(false);
        }
    };

    if (loading) return <div className="text-ink-muted text-sm">Loading tutor...</div>;

    const cls = "w-full px-4 py-3 rounded-xl bg-white/5 border border-white/10 text-ink placeholder-ink-muted/50 focus:border-accent focus:ring-2 focus:ring-accent/20 focus:outline-none transition";

    return (
        <div className="glass rounded-3xl p-6 flex flex-col" style={{ minHeight: '50vh' }}>
            <h2 className="font-display text-lg font-semibold mb-4 flex items-center gap-2">
                <i className="bi bi-chat-dots text-accent" /> AI Tutor for this course
            </h2>
            <div className="flex-1 overflow-y-auto space-y-4 mb-4" style={{ maxHeight: '40vh' }}>
                {messages.length === 0 && (
                    <div className="text-center py-8">
                        <i className="bi bi-chat-dots text-4xl text-accent/30 block mb-3" />
                        <p className="text-ink-muted text-sm">Ask anything about this course's materials.</p>
                    </div>
                )}
                {messages.map(m => (
                    <div key={m.id} className={`flex ${m.role === 'user' ? 'justify-end' : 'justify-start'}`}>
                        <div className={`max-w-[85%] rounded-2xl px-4 py-3 ${m.role === 'user' ? 'bg-accent text-white' : 'bg-white/5 text-ink'}`}>
                            <p className="text-sm whitespace-pre-wrap">{m.content}</p>
                            {m.role === 'assistant' && m.citations && m.citations.length > 0 && (
                                <div className="mt-2 pt-2 border-t border-white/10 text-xs text-ink-muted">
                                    <p className="font-medium mb-1">Sources:</p>
                                    {m.citations.map((c, i) => (
                                        <p key={i}>{c.document_title} p.{c.page_number}</p>
                                    ))}
                                </div>
                            )}
                        </div>
                    </div>
                ))}
                {asking && (
                    <div className="flex justify-start">
                        <div className="bg-white/5 rounded-2xl px-4 py-3">
                            <div className="flex gap-1">
                                <div className="w-2 h-2 rounded-full bg-accent animate-bounce" />
                                <div className="w-2 h-2 rounded-full bg-accent animate-bounce" style={{ animationDelay: '0.1s' }} />
                                <div className="w-2 h-2 rounded-full bg-accent animate-bounce" style={{ animationDelay: '0.2s' }} />
                            </div>
                        </div>
                    </div>
                )}
            </div>
            <form onSubmit={askQuestion} className="flex gap-2">
                <input value={question} onChange={e => setQuestion(e.target.value)} placeholder="Ask about this course..."
                       className={cls} disabled={asking} />
                <button type="submit" disabled={asking || !question.trim()} className="px-5 py-3 rounded-xl bg-accent text-white font-semibold hover:bg-accent/90 transition disabled:opacity-50">
                    <i className="bi bi-send" />
                </button>
            </form>
        </div>
    );
}

function CourseDetailPage({ courseId }) {
    const [course, setCourse] = useState(null);
    const [docs, setDocs] = useState([]);
    const [quizzes, setQuizzes] = useState([]);
    const [loading, setLoading] = useState(true);
    const [generating, setGenerating] = useState(false);
    const [showUpload, setShowUpload] = useState(false);
    const [showYouTube, setShowYouTube] = useState(false);
    const mountedRef = useRef(true);

    const load = useCallback(() => {
        setLoading(true);
        Promise.all([
            API.get('/courses/' + courseId + '/').catch(() => null),
            API.get('/documents/?course=' + courseId).catch(() => []),
            API.get('/quizzes/?course=' + courseId).catch(() => []),
        ]).then(([c, d, q]) => {
            if (!mountedRef.current) return;
            setCourse(c);
            setDocs(d?.results || d || []);
            setQuizzes(q?.results || q || []);
            setLoading(false);
        }).catch(() => { if (mountedRef.current) setLoading(false); });
    }, [courseId]);

    useEffect(() => { mountedRef.current = true; load(); return () => { mountedRef.current = false; }; }, [load]);

    const generateQuiz = async () => {
        setGenerating(true);
        try {
            const quiz = await API.post('/generate/quiz/', { course: courseId, count: 5, difficulty: 'medium' });
            if (!mountedRef.current) return;
            if (quiz) { setQuizzes(prev => [quiz, ...prev]); }
        } catch (e) { if (mountedRef.current) alert(e.message); }
        finally { if (mountedRef.current) setGenerating(false); }
    };

    const removeDoc = async (docId) => {
        if (!confirm('Remove this material?')) return;
        try {
            await API.delete('/documents/' + docId + '/remove/');
            if (mountedRef.current) setDocs(prev => prev.filter(d => d.id !== docId));
        } catch (e) { if (mountedRef.current) alert(e.message); }
    };

    const removeQuiz = async (quizId) => {
        if (!confirm('Remove this quiz?')) return;
        try {
            await API.delete('/quizzes/' + quizId + '/');
            if (mountedRef.current) setQuizzes(prev => prev.filter(q => q.id !== quizId));
        } catch (e) { if (mountedRef.current) alert(e.message); }
    };

    const handleUploaded = (doc) => {
        if (mountedRef.current && doc) setDocs(prev => [doc, ...prev]);
    };

    if (loading) return <LoadingSkeleton />;
    if (!course) return <EmptyState icon="bi-journal-bookmark" title="Course not found" desc="This course doesn't exist." />;

    const cls = "w-full px-4 py-3 rounded-xl bg-white/5 border border-white/10 text-ink placeholder-ink-muted/50 focus:border-accent focus:ring-2 focus:ring-accent/20 focus:outline-none transition";

    return (
        <div className="space-y-8">
            <div>
                <a href="#/courses" className="text-ink-muted hover:text-ink transition text-sm mb-4 inline-block">
                    <i className="bi bi-arrow-left mr-2" />Back to courses
                </a>
                <div className="flex items-end justify-between">
                    <div>
                        <p className="text-accent font-mono text-xs uppercase tracking-widest mb-2">{course.code}</p>
                        <h1 className="font-display text-5xl font-semibold tracking-tight leading-[0.95]">{course.title}</h1>
                        <p className="text-ink-muted mt-2">{course.description || 'No description'} · {course.semester} · {course.instructor}</p>
                    </div>
                    <div className="flex gap-3">
                        <button onClick={() => setShowUpload(true)}
                                className="px-4 py-2.5 rounded-xl glass text-sm font-medium hover:bg-white/10 transition">
                            <i className="bi bi-cloud-arrow-up mr-2" />Upload material
                        </button>
                        <button onClick={generateQuiz} disabled={generating}
                                className="px-5 py-3 rounded-xl bg-accent text-white font-semibold hover:bg-accent/90 transition shadow-lg shadow-accent/25 disabled:opacity-50">
                            <i className="bi bi-lightning mr-2" />{generating ? 'Generating...' : 'Generate quiz'}
                        </button>
                    </div>
                </div>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                <div className="glass rounded-2xl p-5 text-center">
                    <div className="font-display text-3xl font-bold text-accent">{course.document_count || 0}</div>
                    <p className="text-ink-muted text-sm">Documents</p>
                </div>
                <div className="glass rounded-2xl p-5 text-center">
                    <div className="font-display text-3xl font-bold text-accent">{course.quiz_count || 0}</div>
                    <p className="text-ink-muted text-sm">Quizzes</p>
                </div>
            </div>

            <div>
                <h2 className="font-display text-2xl font-semibold mb-4">Documents</h2>
                {docs.length === 0 ? (
                    <EmptyState icon="bi-file-earmark" title="No documents" desc="Upload documents using the button above." />
                ) : (
                    <div className="space-y-3">
                        {docs.map(d => (
                            <div key={d.id} className="glass rounded-2xl p-5 flex items-center gap-4">
                                <div className="w-10 h-10 rounded-xl bg-accent/10 flex items-center justify-center text-accent">
                                    <i className={`bi bi-file-earmark-${d.file_type === 'pdf' ? 'pdf' : 'text'}`} />
                                </div>
                                <div className="flex-1 min-w-0">
                                    <h3 className="font-medium truncate">{d.title}</h3>
                                    <p className="text-xs text-ink-muted">{d.page_count} pages · {d.status}</p>
                                </div>
                                <div className="flex gap-2">
                                    <a href={`/api/documents/${d.id}/download/`} target="_blank" rel="noopener"
                                       className="px-3 py-1.5 rounded-lg bg-white/5 text-sm hover:bg-white/10 transition">
                                        <i className="bi bi-eye mr-1" />Read
                                    </a>
                                    <button onClick={() => removeDoc(d.id)}
                                            className="px-3 py-1.5 rounded-lg bg-rose/10 text-rose text-sm hover:bg-rose/20 transition">
                                        <i className="bi bi-trash" />
                                    </button>
                                </div>
                            </div>
                        ))}
                    </div>
                )}
            </div>

            <div>
                <h2 className="font-display text-2xl font-semibold mb-4">Quizzes</h2>
                {quizzes.length === 0 ? (
                    <EmptyState icon="bi-patch-question" title="No quizzes yet" desc="Generate a quiz from course materials." />
                ) : (
                    <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                        {quizzes.map(q => (
                            <div key={q.id} className="glass rounded-2xl p-5 hover:border-accent/20 transition">
                                <a href={`#/quizzes`} className="block">
                                    <h3 className="font-display text-lg font-semibold mb-1">{q.title}</h3>
                                    <p className="text-ink-muted text-sm">{q.question_count} questions · {q.total_points} pts · {q.difficulty}</p>
                                    {q.best_score != null && <p className="text-xs text-ink-muted mt-1">Best: {q.best_score}%</p>}
                                </a>
                                <button onClick={() => removeQuiz(q.id)}
                                        className="mt-2 px-3 py-1.5 rounded-lg bg-rose/10 text-rose text-sm hover:bg-rose/20 transition">
                                    <i className="bi bi-trash mr-1" />Remove
                                </button>
                            </div>
                        ))}
                    </div>
                )}
            </div>
            {/* AI Tutor for this course */}
            <CourseTutor courseId={courseId} courseCode={course.code} />
            {showUpload && <DocumentUploadModal courses={[course]} onClose={() => setShowUpload(false)} onUploaded={handleUploaded} />}
        </div>
    );
}
function CoursesPage() {
    const [courses, setCourses] = useState([]);
    const [loading, setLoading] = useState(true);
    const [showCreate, setShowCreate] = useState(false);

    const load = useCallback(() => {
        let mounted = true;
        API.get('/courses/').then(d => {
            if (!mounted) return;
            setCourses(d?.results || d || []);
            setLoading(false);
        }).catch(() => { if (mounted) setLoading(false); });
        return () => { mounted = false; };
    }, []);

    useEffect(() => { const cleanup = load(); return cleanup; }, [load]);

    const handleCreated = (course) => { setCourses(prev => [course, ...prev]); };

    if (loading) return <LoadingSkeleton />;
    return (
        <div className="space-y-8">
            <div className="flex items-end justify-between">
                <div>
                    <p className="text-accent font-mono text-xs uppercase tracking-widest mb-2">Courses</p>
                    <h1 className="font-display text-5xl font-semibold tracking-tight leading-[0.95]">Your courses</h1>
                </div>
                <button onClick={() => setShowCreate(true)} className="px-5 py-3 rounded-xl bg-accent text-white font-semibold hover:bg-accent/90 transition shadow-lg shadow-accent/25">
                    <i className="bi bi-plus-lg mr-2" />New course
                </button>
            </div>
            {courses.length === 0 ? (
                <EmptyState icon="bi-journal-bookmark" title="No courses yet" desc="Create your first course to start studying." />
            ) : (
                <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6">
                    {courses.map(c => (
                        <a key={c.id} href={`#/courses/${c.id}`}
                           className="glass rounded-3xl p-6 group hover:border-accent/30 transition-all duration-300 block">
                            <div className="flex items-center gap-3 mb-4">
                                <div className="w-12 h-12 rounded-xl bg-accent/10 flex items-center justify-center text-accent font-bold text-lg">
                                    {c.code?.slice(0, 2)}
                                </div>
                                <div>
                                    <h3 className="font-display text-xl font-semibold">{c.code}</h3>
                                    <p className="text-ink-muted text-sm">{c.title}</p>
                                </div>
                            </div>
                            <div className="flex items-center gap-4 text-xs text-ink-muted">
                                <span><i className="bi bi-file-earmark mr-1" />{c.document_count || 0} docs</span>
                                <span><i className="bi bi-lightning mr-1" />{c.quiz_count || 0} quizzes</span>
                            </div>
                        </a>
                    ))}
                </div>
            )}
            {showCreate && <CourseCreateModal onClose={() => setShowCreate(false)} onCreated={handleCreated} />}
        </div>
    );
}

// ─── Document Upload Modal ─────────────────────────────────────────────────────
function DocumentUploadModal({ courses, onClose, onUploaded }) {
    const [courseId, setCourseId] = useState(courses[0]?.id || '');
    const [title, setTitle] = useState('');
    const [file, setFile] = useState(null);
    const [loading, setLoading] = useState(false);
    const [error, setError] = useState('');

    const submit = async (e) => {
        e.preventDefault();
        if (!file) { setError('Select a file'); return; }
        setLoading(true); setError('');
        try {
            const fd = new FormData();
            fd.append('course', courseId);
            fd.append('file', file);
            if (title) fd.append('title', title);
            const doc = await API.upload('/documents/upload/', fd);
            if (doc) { onUploaded(doc); onClose(); }
        } catch (err) { setError(err.message); }
        finally { setLoading(false); }
    };

    const cls = "w-full px-4 py-3 rounded-xl bg-white/5 border border-white/10 text-ink placeholder-ink-muted/50 focus:border-accent focus:ring-2 focus:ring-accent/20 focus:outline-none transition";

    return (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm" onClick={onClose} role="dialog" aria-modal="true" aria-label="Upload document">
            <div className="glass rounded-3xl p-8 w-full max-w-lg mx-4" onClick={e => e.stopPropagation()}>
                <h2 className="font-display text-2xl font-semibold mb-6">Upload document</h2>
                {error && <div className="mb-4 px-4 py-3 rounded-xl bg-rose/10 border border-rose/20 text-rose text-sm">{error}</div>}
                <form onSubmit={submit} className="space-y-4">
                    <div>
                        <label className="block text-xs font-semibold text-ink-muted uppercase tracking-widest mb-2">Course</label>
                        <select value={courseId} onChange={e => setCourseId(e.target.value)} className={cls} required>
                            {courses.map(c => <option key={c.id} value={c.id}>{c.code} — {c.title}</option>)}
                        </select>
                    </div>
                    <div>
                        <label className="block text-xs font-semibold text-ink-muted uppercase tracking-widest mb-2">Title (optional)</label>
                        <input type="text" value={title} onChange={e => setTitle(e.target.value)} className={cls} placeholder="Document title" />
                    </div>
                    <div>
                        <label className="block text-xs font-semibold text-ink-muted uppercase tracking-widest mb-2">File</label>
                        <input type="file" onChange={e => setFile(e.target.files[0])} className={cls} accept=".pdf,.docx,.pptx,.txt,.md" required />
                    </div>
                    <div className="flex gap-3 pt-2">
                        <button type="button" onClick={onClose} className="flex-1 py-3 rounded-xl glass text-ink font-medium hover:bg-white/10 transition">Cancel</button>
                        <button type="submit" disabled={loading} className="flex-1 py-3 rounded-xl bg-accent text-white font-semibold hover:bg-accent/90 transition disabled:opacity-50">
                            {loading ? 'Uploading...' : 'Upload'}
                        </button>
                    </div>
                </form>
            </div>
        </div>
    );
}
function YouTubeClipModal({ courses, onClose, onUploaded }) {
    const [courseId, setCourseId] = useState(courses[0]?.id || '');
    const [url, setUrl] = useState('');
    const [title, setTitle] = useState('');
    const [loading, setLoading] = useState(false);
    const [error, setError] = useState('');

    const submit = async (e) => {
        e.preventDefault();
        if (!url.trim()) { setError('Enter a YouTube URL'); return; }
        setLoading(true); setError('');
        try {
            const doc = await API.post('/documents/youtube/', {
                course: courseId,
                url: url.trim(),
                title: title.trim() || undefined,
            });
            if (doc) { onUploaded(doc); onClose(); }
        } catch (err) { setError(err.message); }
        finally { setLoading(false); }
    };

    const cls = "w-full px-4 py-3 rounded-xl bg-white/5 border border-white/10 text-ink placeholder-ink-muted/50 focus:border-accent focus:ring-2 focus:ring-accent/20 focus:outline-none transition";
    return (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm" onClick={onClose} role="dialog" aria-modal="true" aria-label="Clip YouTube">
            <div className="glass rounded-3xl p-8 w-full max-w-lg mx-4" onClick={e => e.stopPropagation()}>
                <h2 className="font-display text-2xl font-semibold mb-6">Clip YouTube transcript</h2>
                {error && <div className="mb-4 px-4 py-3 rounded-xl bg-rose/10 border border-rose/20 text-rose text-sm">{error}</div>}
                <form onSubmit={submit} className="space-y-4">
                    <div>
                        <label className="block text-xs font-semibold text-ink-muted uppercase tracking-widest mb-2">Course</label>
                        <select value={courseId} onChange={e => setCourseId(e.target.value)} className={cls} required>
                            {courses.map(c => <option key={c.id} value={c.id}>{c.code} — {c.title}</option>)}
                        </select>
                    </div>
                    <div>
                        <label className="block text-xs font-semibold text-ink-muted uppercase tracking-widest mb-2">YouTube URL</label>
                        <input type="url" value={url} onChange={e => setUrl(e.target.value)} className={cls} placeholder="https://www.youtube.com/watch?v=..." required />
                    </div>
                    <div>
                        <label className="block text-xs font-semibold text-ink-muted uppercase tracking-widest mb-2">Title (optional)</label>
                        <input type="text" value={title} onChange={e => setTitle(e.target.value)} className={cls} placeholder="Document title" />
                    </div>
                    <div className="flex gap-3 pt-2">
                        <button type="button" onClick={onClose} className="flex-1 py-3 rounded-xl glass text-ink font-medium hover:bg-white/10 transition">Cancel</button>
                        <button type="submit" disabled={loading} className="flex-1 py-3 rounded-xl bg-accent text-white font-semibold hover:bg-accent/90 transition disabled:opacity-50">
                            {loading ? 'Clipping...' : 'Clip'}
                        </button>
                    </div>
                </form>
            </div>
        </div>
    );
}

function DocumentsPage() {
    const [docs, setDocs] = useState([]);
    const [courses, setCourses] = useState([]);
    const [loading, setLoading] = useState(true);
    const [showUpload, setShowUpload] = useState(false);
    const [showYouTube, setShowYouTube] = useState(false);

    const load = useCallback(() => {
        let mounted = true;
        Promise.all([
            API.get('/documents/').catch(() => []),
            API.get('/courses/').catch(() => []),
        ]).then(([d, c]) => {
            if (!mounted) return;
            setDocs(d?.results || d || []);
            setCourses(c?.results || c || []);
            setLoading(false);
        });
        return () => { mounted = false; };
    }, []);

    useEffect(() => { const cleanup = load(); return cleanup; }, [load]);

    const handleUploaded = (doc) => { setDocs(prev => [doc, ...prev]); };

    if (loading) return <LoadingSkeleton />;
    return (
        <div className="space-y-8">
            <div className="flex items-end justify-between">
                <div>
                    <p className="text-accent font-mono text-xs uppercase tracking-widest mb-2">Library</p>
                    <h1 className="font-display text-5xl font-semibold tracking-tight leading-[0.95]">Your materials</h1>
                </div>
                <div className="flex gap-3">
                    <a href="#/documents/clip" className="px-4 py-2.5 rounded-xl glass text-sm font-medium hover:bg-white/10 transition">
                        <i className="bi bi-scissors mr-2" />Clip URL
                    </a>
                    <button onClick={() => setShowYouTube(true)} className="px-4 py-2.5 rounded-xl glass text-sm font-medium hover:bg-white/10 transition">
                        <i className="bi bi-youtube mr-2" />Clip YouTube
                    </button>
                    <button onClick={() => setShowUpload(true)} className="px-5 py-2.5 rounded-xl bg-accent text-white font-semibold hover:bg-accent/90 transition shadow-lg shadow-accent/25">
                        <i className="bi bi-cloud-arrow-up mr-2" />Upload
                    </button>
                </div>
            </div>
            {docs.length === 0 ? (
                <EmptyState icon="bi-file-earmark" title="No documents yet" desc="Upload a PDF, DOCX, or PPTX to get started." />
            ) : (
                <div className="space-y-3">
                    {docs.map(d => (
                        <div key={d.id} className="glass rounded-2xl p-5 flex items-center gap-4 hover:border-accent/20 transition group">
                            <div className="w-12 h-12 rounded-xl bg-accent/10 flex items-center justify-center text-accent">
                                <i className={`bi bi-file-earmark-${d.file_type === 'pdf' ? 'pdf' : 'text'} text-xl`} />
                            </div>
                            <div className="flex-1 min-w-0">
                                <h3 className="font-medium truncate">{d.title}</h3>
                                <p className="text-xs text-ink-muted">{d.course?.code || ''} · {d.page_count} pages · {d.chunk_count} chunks</p>
                            </div>
                            <span className={`px-2.5 py-1 rounded-lg text-xs font-medium ${
                                d.status === 'ready' ? 'bg-emerald/10 text-emerald' :
                                d.status === 'failed' ? 'bg-rose/10 text-rose' : 'bg-amber-500/10 text-amber-400'
                            }`}>{d.status}</span>
                        </div>
                    ))}
                </div>
            )}
            {showUpload && <DocumentUploadModal courses={courses} onClose={() => setShowUpload(false)} onUploaded={handleUploaded} />}
            {showYouTube && <YouTubeClipModal courses={courses} onClose={() => setShowYouTube(false)} onUploaded={handleUploaded} />}
        </div>
    );
}

// ─── Quizzes Page ──────────────────────────────────────────────────────────────
function QuizzesPage() {
    const [quizzes, setQuizzes] = useState([]);
    const [loading, setLoading] = useState(true);
    const [activeQuiz, setActiveQuiz] = useState(null);
    const [answers, setAnswers] = useState({});
    const [result, setResult] = useState(null);
    const [submitting, setSubmitting] = useState(false);
    const [quizStartedAt, setQuizStartedAt] = useState(null);
    const mountedRef = useRef(true);

    useEffect(() => {
        mountedRef.current = true;
        let mounted = true;
        API.get('/quizzes/').then(d => { if (mounted) { setQuizzes(d?.results || d || []); setLoading(false); } }).catch(() => { if (mounted) setLoading(false); });
        return () => { mounted = false; mountedRef.current = false; };
    }, []);

    const openQuiz = async (quiz) => {
        setQuizStartedAt(null);
        try {
            const detail = await API.get('/quizzes/' + quiz.id + '/');
            if (!mountedRef.current) return;
            setActiveQuiz(detail);
            setAnswers({});
            setResult(null);
            setQuizStartedAt(Date.now());
        } catch (e) { if (mountedRef.current) { setQuizStartedAt(null); alert(e.message); } }
    };

    const submitQuiz = async () => {
        if (!activeQuiz) return;
        const unanswered = (activeQuiz.questions || []).filter(q => answers[q.id] === undefined);
        if (unanswered.length > 0) {
            if (!confirm(`You have ${unanswered.length} unanswered question(s). Submit anyway?`)) return;
        }
        setSubmitting(true);
        try {
            const elapsed = quizStartedAt ? Math.round((Date.now() - quizStartedAt) / 1000) : 0;
            const res = await API.post('/quizzes/' + activeQuiz.id + '/submit/', { answers, time_taken_seconds: elapsed });
            setResult(res);
        } catch (e) { alert(e.message); }
        finally { setSubmitting(false); }
    };

    if (loading) return <LoadingSkeleton />;

    if (activeQuiz) {
        return (
            <div className="space-y-6">
                <button onClick={() => { setActiveQuiz(null); setResult(null); }} className="text-ink-muted hover:text-ink transition">
                    <i className="bi bi-arrow-left mr-2" />Back to quizzes
                </button>
                <div>
                    <p className="text-accent font-mono text-xs uppercase tracking-widest mb-2">Quiz</p>
                    <h1 className="font-display text-4xl font-semibold tracking-tight">{activeQuiz.title}</h1>
                    <p className="text-ink-muted mt-1">{activeQuiz.course_code} · {activeQuiz.question_count} questions</p>
                </div>

                {result ? (
                    <div className="glass rounded-3xl p-8 text-center">
                        <h2 className="font-display text-3xl font-semibold mb-2">Results</h2>
                        <div className="font-display text-6xl font-bold text-accent mb-2">{result.attempt?.percentage ?? result.percentage}%</div>
                        <p className="text-ink-muted">{result.attempt?.correct_count || result.correct_count} / {result.attempt?.question_count || result.question_count} correct · {result.attempt?.score || result.score} / {result.attempt?.total_points || result.total_points} points</p>
                        <button onClick={() => { setActiveQuiz(null); setResult(null); }} className="mt-6 px-6 py-3 rounded-xl bg-accent text-white font-semibold hover:bg-accent/90 transition">
                            Back to quizzes
                        </button>
                    </div>
                ) : (
                    <>
                        <div className="space-y-6">
                            {(activeQuiz.questions || []).map((q, qi) => (
                                <div key={q.id} className="glass rounded-3xl p-6">
                                    <p className="font-medium mb-4">{qi + 1}. {q.text}</p>
                                    <div className="space-y-2">
                                        {(q.options || []).map((opt, oi) => (
                                            <label key={oi} className={`flex items-center gap-3 p-3 rounded-xl cursor-pointer transition ${answers[q.id] === oi ? 'bg-accent/10 border border-accent/30' : 'bg-white/5 hover:bg-white/10 border border-transparent'}`}>
                                                <input type="radio" name={q.id} checked={answers[q.id] === oi}
                                                       onChange={() => setAnswers(a => ({ ...a, [q.id]: oi }))}
                                                       aria-label={`Option ${oi + 1}`}
                                                       className="accent-orange-500" />
                                                <span className="text-sm">{opt}</span>
                                            </label>
                                        ))}
                                    </div>
                                </div>
                            ))}
                        </div>
                        <button onClick={submitQuiz} disabled={submitting}
                                className="w-full py-4 rounded-xl bg-accent text-white font-semibold text-lg hover:bg-accent/90 transition shadow-lg shadow-accent/25 disabled:opacity-50">
                            {submitting ? 'Submitting...' : 'Submit quiz'}
                        </button>
                    </>
                )}
            </div>
        );
    }

    return (
        <div className="space-y-8">
            <div className="flex items-end justify-between">
                <div>
                    <p className="text-accent font-mono text-xs uppercase tracking-widest mb-2">Quizzes</p>
                    <h1 className="font-display text-5xl font-semibold tracking-tight leading-[0.95]">Test yourself</h1>
                </div>
                <a href="#/quizzes/daily" className="px-5 py-3 rounded-xl bg-accent text-white font-semibold hover:bg-accent/90 transition shadow-lg shadow-accent/25">
                    <i className="bi bi-calendar2-check mr-2" />Daily review
                </a>
            </div>
            {quizzes.length === 0 ? (
                <EmptyState icon="bi-patch-question" title="No quizzes yet" desc="Generate a quiz from your course materials." />
            ) : (
                <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
                    {quizzes.map(q => (
                        <div key={q.id} className="glass rounded-3xl p-6 hover:border-accent/20 transition group">
                            <h3 className="font-display text-xl font-semibold mb-2">{q.title}</h3>
                            <p className="text-ink-muted text-sm mb-4">{q.course_code} · {q.question_count} questions · {q.total_points} pts</p>
                            {q.best_score != null && <p className="text-xs text-ink-muted mb-2">Best: {q.best_score}%</p>}
                            <button onClick={() => openQuiz(q)} className="text-accent text-sm font-medium group-hover:underline">
                                Take quiz →
                            </button>
                        </div>
                    ))}
                </div>
            )}
        </div>
    );
}

// ─── Daily Review Page ────────────────────────────────────────────────────────
function DailyReviewPage() {
    const [decks, setDecks] = useState([]);
    const [loading, setLoading] = useState(true);
    const mountedRef = useRef(true);

    useEffect(() => {
        mountedRef.current = true;
        API.get('/decks/').then(d => {
            if (!mountedRef.current) return;
            setDecks(d?.results || d || []);
            setLoading(false);
        }).catch(() => { if (mountedRef.current) setLoading(false); });
        return () => { mountedRef.current = false; };
    }, []);

    if (loading) return <LoadingSkeleton />;
    const totalDue = decks.reduce((sum, d) => sum + (d.cards_due || d.due_count || 0), 0);
    return (
        <div className="space-y-8">
            <div>
                <p className="text-accent font-mono text-xs uppercase tracking-widest mb-2">Daily review</p>
                <h1 className="font-display text-5xl font-semibold tracking-tight leading-[0.95]">Review due cards</h1>
                <p className="text-ink-muted mt-2">{totalDue} card(s) due across {decks.length} deck(s).</p>
            </div>
            {decks.length === 0 ? (
                <EmptyState icon="bi-calendar2-check" title="No flashcard decks" desc="Generate flashcards from a course to start reviewing." />
            ) : (
                <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                    {decks.map(d => (
                        <a key={d.id} href={`#/quizzes`} className="glass rounded-2xl p-5 hover:border-accent/20 transition block">
                            <h3 className="font-display text-lg font-semibold mb-1">{d.title}</h3>
                            <p className="text-ink-muted text-sm">{d.cards_due || d.due_count || 0} due · {d.total_cards || d.card_count || 0} cards</p>
                        </a>
                    ))}
                </div>
            )}
        </div>
    );
}

// ─── Chat Page ─────────────────────────────────────────────────────────────────
function ChatPage() {
    const [sessions, setSessions] = useState([]);
    const [courses, setCourses] = useState([]);
    const [activeSession, setActiveSession] = useState(null);
    const [messages, setMessages] = useState([]);
    const [question, setQuestion] = useState('');
    const [loading, setLoading] = useState(true);
    const [asking, setAsking] = useState(false);
    const [showNew, setShowNew] = useState(false);
    const [newCourseId, setNewCourseId] = useState('');
    const [newTitle, setNewTitle] = useState('');
    const mountedRef = useRef(true);

    const load = useCallback(() => {
        Promise.all([
            API.get('/chats/').catch(() => []),
            API.get('/courses/').catch(() => []),
        ]).then(([s, c]) => {
            if (!mountedRef.current) return;
            setSessions(s?.results || s || []);
            setCourses(c?.results || c || []);
            setLoading(false);
        }).catch(() => { if (mountedRef.current) setLoading(false); });
    }, []);

    useEffect(() => { mountedRef.current = true; load(); return () => { mountedRef.current = false; }; }, [load]);

    const openSession = async (session) => {
        setActiveSession(session);
        try {
            const detail = await API.get('/chats/' + session.id + '/');
            if (!mountedRef.current) return;
            setMessages(detail?.messages || []);
        } catch { if (mountedRef.current) setMessages([]); }
    };

    const createSession = async () => {
        if (!newCourseId) return;
        try {
            const session = await API.post('/chats/', { course: newCourseId, title: newTitle || 'New chat' });
            if (session) {
                setSessions(prev => [session, ...prev]);
                setShowNew(false);
                setNewTitle('');
                openSession(session);
            }
        } catch (e) { alert(e.message); }
    };

    const askQuestion = async (e) => {
        e.preventDefault();
        if (!question.trim() || !activeSession) return;
        const q = question.trim();
        setAsking(true);
        const userMsg = { id: 'user-' + Date.now(), role: 'user', content: q };
        const streamId = 'assistant-stream-' + Date.now();
        setMessages(prev => [...prev, userMsg, { id: streamId, role: 'assistant', content: '' }]);
        let assistantContent = '';
        try {
            const headers = { 'Content-Type': 'application/json' };
            if (API.token) headers['Authorization'] = 'Token ' + API.token;
            const csrf = API.getCsrf();
            if (csrf) headers['X-CSRFToken'] = csrf;
            const res = await fetch(API.base + '/chats/' + activeSession.id + '/ask_stream/', {
                method: 'POST',
                headers,
                credentials: 'include',
                body: JSON.stringify({ question: q, course: activeSession.course }),
            });
            if (res.status === 401) { API.clearToken(); window.location.hash = '#/login'; return; }
            if (!res.ok) {
                const err = await res.json().catch(() => ({}));
                throw new Error(err?.error?.message || err?.detail || res.statusText);
            }
            const reader = res.body.getReader();
            const decoder = new TextDecoder();
            let buffer = '';
            while (true) {
                const { done, value } = await reader.read();
                if (done) break;
                buffer += decoder.decode(value, { stream: true });
                const lines = buffer.split('\n');
                buffer = lines.pop();
                for (const line of lines) {
                    const trimmed = line.trim();
                    if (!trimmed.startsWith('data:')) continue;
                    const payload = trimmed.slice(5).trim();
                    if (!payload || payload === '[DONE]') continue;
                    let evt;
                    try { evt = JSON.parse(payload); } catch (e) { continue; }
                    if (evt.error) throw new Error(evt.error?.message || 'Streaming failed');
                    const token = evt.token || evt.delta || evt.content || evt.text;
                    if (token) {
                        assistantContent += token;
                        setMessages(prev => prev.map(m => m.id === streamId ? { ...m, content: assistantContent } : m));
                    }
                    const finalMsg = evt.answer || evt.message;
                    if (finalMsg) {
                        setMessages(prev => prev.map(m => m.id === streamId ? finalMsg : m));
                    }
                }
            }
            const detail = await API.get('/chats/' + activeSession.id + '/');
            if (!mountedRef.current) return;
            setMessages(detail?.messages || []);
            if (mountedRef.current) setQuestion('');
        } catch (err) {
            if (mountedRef.current) {
                setMessages(prev => prev.filter(m => m.id !== streamId && m.id !== userMsg.id));
                alert(err.message);
            }
        } finally {
            if (mountedRef.current) setAsking(false);
        }
    };

    if (loading) return <LoadingSkeleton />;

    const cls = "w-full px-4 py-3 rounded-xl bg-white/5 border border-white/10 text-ink placeholder-ink-muted/50 focus:border-accent focus:ring-2 focus:ring-accent/20 focus:outline-none transition";

    return (
        <div className="space-y-6">
            <div className="flex items-end justify-between">
                <div>
                    <p className="text-accent font-mono text-xs uppercase tracking-widest mb-2">AI Tutor</p>
                    <h1 className="font-display text-5xl font-semibold tracking-tight leading-[0.95]">Ask anything</h1>
                </div>
                <button onClick={() => setShowNew(true)} className="px-5 py-3 rounded-xl bg-accent text-white font-semibold hover:bg-accent/90 transition shadow-lg shadow-accent/25">
                    <i className="bi bi-plus-lg mr-2" />New chat
                </button>
            </div>

            <div className="grid grid-cols-1 lg:grid-cols-4 gap-6">
                {/* Session list */}
                <div className="glass rounded-3xl p-4 space-y-2 max-h-[70vh] overflow-y-auto">
                    <p className="text-xs font-mono uppercase tracking-widest text-ink-muted px-2 mb-2">Sessions</p>
                    {sessions.length === 0 && <p className="text-ink-muted text-sm px-2">No chats yet.</p>}
                    {sessions.map(s => (
                        <button key={s.id} onClick={() => openSession(s)}
                                className={`w-full text-left px-3 py-2.5 rounded-xl transition ${activeSession?.id === s.id ? 'bg-accent/10 text-accent' : 'hover:bg-white/5 text-ink'}`}>
                            <p className="text-sm font-medium truncate">{s.title}</p>
                            <p className="text-xs text-ink-muted">{s.course_code} · {s.message_count} msgs</p>
                        </button>
                    ))}
                </div>

                {/* Chat area */}
                <div className="lg:col-span-3 glass rounded-3xl p-6 flex flex-col" style={{ minHeight: '60vh' }}>
                    {!activeSession ? (
                        <div className="flex-1 flex items-center justify-center text-center">
                            <div>
                                <i className="bi bi-chat-dots text-5xl text-accent/30 block mb-4" />
                                <h3 className="font-display text-2xl font-semibold mb-2">Start a conversation</h3>
                                <p className="text-ink-muted">Select a session or create a new one.</p>
                            </div>
                        </div>
                    ) : (
                        <>
                            <div className="flex-1 overflow-y-auto space-y-4 mb-4">
                                {messages.map(m => (
                                    <div key={m.id} className={`flex ${m.role === 'user' ? 'justify-end' : 'justify-start'}`}>
                                        <div className={`max-w-[80%] rounded-2xl px-4 py-3 ${m.role === 'user' ? 'bg-accent text-white' : 'bg-white/5 text-ink'}`}>
                                            <p className="text-sm whitespace-pre-wrap">{m.content}</p>
                                            {m.role === 'assistant' && m.citations && m.citations.length > 0 && (
                                                <div className="mt-2 pt-2 border-t border-white/10 text-xs text-ink-muted">
                                                    <p className="font-medium mb-1">Sources:</p>
                                                    {m.citations.map((c, i) => (
                                                        <p key={i}>{c.document_title} p.{c.page_number}</p>
                                                    ))}
                                                </div>
                                            )}
                                        </div>
                                    </div>
                                ))}
                                {asking && (
                                    <div className="flex justify-start">
                                        <div className="bg-white/5 rounded-2xl px-4 py-3">
                                            <div className="flex gap-1">
                                                <div className="w-2 h-2 rounded-full bg-accent animate-bounce" />
                                                <div className="w-2 h-2 rounded-full bg-accent animate-bounce" style={{ animationDelay: '0.1s' }} />
                                                <div className="w-2 h-2 rounded-full bg-accent animate-bounce" style={{ animationDelay: '0.2s' }} />
                                            </div>
                                        </div>
                                    </div>
                                )}
                            </div>
                            <form onSubmit={askQuestion} className="flex gap-3">
                                <input type="text" value={question} onChange={e => setQuestion(e.target.value)}
                                       className={cls} placeholder="Ask a question..." disabled={asking} />
                                <button type="submit" disabled={asking || !question.trim()} aria-label="Send message"
                                        className="px-6 py-3 rounded-xl bg-accent text-white font-semibold hover:bg-accent/90 transition disabled:opacity-50">
                                    <i className="bi bi-send" />
                                </button>
                            </form>
                        </>
                    )}
                </div>
            </div>

            {showNew && (
                <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm" onClick={() => setShowNew(false)} role="dialog" aria-modal="true" aria-label="New chat">
                    <div className="glass rounded-3xl p-8 w-full max-w-md mx-4" onClick={e => e.stopPropagation()}>
                        <h2 className="font-display text-2xl font-semibold mb-6">New chat</h2>
                        <div className="space-y-4">
                            <div>
                                <label className="block text-xs font-semibold text-ink-muted uppercase tracking-widest mb-2">Course</label>
                                <select value={newCourseId} onChange={e => setNewCourseId(e.target.value)} className={cls}>
                                    <option value="">Select course</option>
                                    {courses.map(c => <option key={c.id} value={c.id}>{c.code} — {c.title}</option>)}
                                </select>
                            </div>
                            <div>
                                <label className="block text-xs font-semibold text-ink-muted uppercase tracking-widest mb-2">Title</label>
                                <input type="text" value={newTitle} onChange={e => setNewTitle(e.target.value)} className={cls} placeholder="Chat title" />
                            </div>
                            <div className="flex gap-3 pt-2">
                                <button type="button" onClick={() => setShowNew(false)} className="flex-1 py-3 rounded-xl glass text-ink font-medium hover:bg-white/10 transition">Cancel</button>
                                <button onClick={createSession} disabled={!newCourseId} className="flex-1 py-3 rounded-xl bg-accent text-white font-semibold hover:bg-accent/90 transition disabled:opacity-50">Create</button>
                            </div>
                        </div>
                    </div>
                </div>
            )}
        </div>
    );
}

// ─── Analytics Page ────────────────────────────────────────────────────────────
function AnalyticsPage() {
    const [data, setData] = useState(null);
    const [loading, setLoading] = useState(true);
    useEffect(() => {
        let mounted = true;
        API.get('/dashboard/analytics/').then(d => { if (mounted) { setData(d); setLoading(false); } }).catch(() => { if (mounted) setLoading(false); });
        return () => { mounted = false; };
    }, []);
    if (loading) return <LoadingSkeleton />;
    if (!data) return <EmptyState icon="bi-graph-up" title="Couldn't load analytics" />;

    const courses = data.courses || data.per_course_mastery || data.per_course || [];
    const activity = data.streak_calendar || data.activity || data.activity_series || [];
    const study = data.study_time || data.study_time_estimates || {};
    const docCounts = data.document_counts || data.documents || {};
    const maxActivity = Math.max(1, ...activity.map(a => a.count || 0));

    return (
        <div className="space-y-8">
            <div>
                <p className="text-accent font-mono text-xs uppercase tracking-widest mb-2">Analytics</p>
                <h1 className="font-display text-5xl font-semibold tracking-tight leading-[0.95]">Progress analytics</h1>
            </div>

            <div className="bento">
                <div className="glass rounded-3xl p-6">
                    <p className="text-xs font-mono uppercase tracking-widest text-ink-muted mb-3">Courses</p>
                    <div className="font-display text-5xl font-bold leading-none">{courses.length}</div>
                </div>
                <div className="glass rounded-3xl p-6">
                    <p className="text-xs font-mono uppercase tracking-widest text-ink-muted mb-3">Documents</p>
                    <div className="font-display text-5xl font-bold leading-none">{docCounts.total ?? data.total_documents ?? 0}</div>
                </div>
                <div className="glass rounded-3xl p-6">
                    <p className="text-xs font-mono uppercase tracking-widest text-ink-muted mb-3">Study time</p>
                    <div className="font-display text-5xl font-bold leading-none">{study.total_minutes ?? 0}<span className="text-lg text-ink-muted">m</span></div>
                </div>
                <div className="glass rounded-3xl p-6">
                    <p className="text-xs font-mono uppercase tracking-widest text-ink-muted mb-3">Streak</p>
                    <div className="font-display text-5xl font-bold leading-none">{data.streak_days || 0}</div>
                </div>
            </div>

            <div className="glass rounded-3xl p-6">
                <h2 className="font-display text-xl font-semibold mb-4">Per-course mastery</h2>
                <div className="space-y-3">
                    {courses.map((c, i) => {
                        const score = c.average_score ?? c.avg_score ?? c.mastery ?? 0;
                        return (
                            <div key={i}>
                                <div className="flex justify-between text-sm mb-1">
                                    <span>{c.course_code || c.code || c.title}</span>
                                    <span className="text-accent font-semibold">{score}%</span>
                                </div>
                                <div className="h-2 rounded-full bg-white/5 overflow-hidden">
                                    <div className="h-full bg-accent rounded-full" style={{ width: (score || 0) + '%' }} />
                                </div>
                            </div>
                        );
                    })}
                    {courses.length === 0 && <p className="text-ink-muted text-sm">No courses yet.</p>}
                </div>
            </div>

            <div className="glass rounded-3xl p-6">
                <h2 className="font-display text-xl font-semibold mb-4">Study time by course</h2>
                <div className="space-y-3">
                    {courses.map((c, i) => {
                        const mins = c.study_time_minutes ?? 0;
                        const maxMins = Math.max(1, ...courses.map(x => x.study_time_minutes || 0));
                        return (
                            <div key={i}>
                                <div className="flex justify-between text-sm mb-1">
                                    <span>{c.course_code || c.code || c.title}</span>
                                    <span className="text-accent font-semibold">{mins}m</span>
                                </div>
                                <div className="h-2 rounded-full bg-white/5 overflow-hidden">
                                    <div className="h-full bg-violet rounded-full" style={{ width: ((mins / maxMins) * 100) + '%' }} />
                                </div>
                            </div>
                        );
                    })}
                </div>
            </div>

            <div className="glass rounded-3xl p-6">
                <h2 className="font-display text-xl font-semibold mb-4">Streak calendar (last 30 days)</h2>
                <div className="grid grid-cols-10 gap-1">
                    {activity.map((a, i) => {
                        const intensity = a.count ? Math.max(0.15, a.count / maxActivity) : 0.05;
                        return (
                            <div key={i} title={a.date + ': ' + (a.count || 0)} className="aspect-square rounded" style={{ backgroundColor: 'rgba(99,102,241,' + intensity + ')' }} />
                        );
                    })}
                </div>
            </div>

            <div className="glass rounded-3xl p-6">
                <h2 className="font-display text-xl font-semibold mb-4">Document counts</h2>
                <ul className="space-y-2">
                    {courses.map((c, i) => (
                        <li key={i} className="flex justify-between text-sm">
                            <span>{c.course_code || c.code || c.title}</span>
                            <span className="text-accent font-semibold">{c.document_count ?? c.documents ?? 0}</span>
                        </li>
                    ))}
                    <li className="flex justify-between text-sm border-t border-white/10 pt-2">
                        <span className="font-semibold">Total</span>
                        <span className="text-accent font-semibold">{docCounts.total ?? data.total_documents ?? 0}</span>
                    </li>
                </ul>
            </div>
        </div>
    );
}

// ─── Knowledge Map Page ────────────────────────────────────────────────────────
function KnowledgeMapPage() {
    const [data, setData] = useState(null);
    const [loading, setLoading] = useState(true);
    useEffect(() => {
        let mounted = true;
        API.get('/dashboard/knowledge-map/').then(d => { if (mounted) { setData(d); setLoading(false); } }).catch(() => { if (mounted) setLoading(false); });
        return () => { mounted = false; };
    }, []);
    if (loading) return <LoadingSkeleton />;
    if (!data) return <EmptyState icon="bi-diagram-3" title="Couldn't load knowledge map" />;

    const nodes = data.nodes || [];
    const courses = nodes.filter(n => n.group === 'course');
    const topics = nodes.filter(n => n.group === 'topic');
    const docs = nodes.filter(n => n.group === 'document');

    return (
        <div className="space-y-8">
            <div>
                <p className="text-accent font-mono text-xs uppercase tracking-widest mb-2">Knowledge map</p>
                <h1 className="font-display text-5xl font-semibold tracking-tight leading-[0.95]">Your knowledge graph</h1>
            </div>
            <div className="grid grid-cols-1 md:grid-cols-3 gap-6">
                <div className="glass rounded-3xl p-6">
                    <h2 className="font-display text-lg font-semibold mb-4 flex items-center gap-2">
                        <i className="bi bi-journal-bookmark text-accent" /> Courses ({courses.length})
                    </h2>
                    <div className="space-y-2">
                        {courses.map(n => (
                            <div key={n.id} className="px-3 py-2 rounded-xl bg-accent/10 text-accent text-sm font-medium">{n.label}</div>
                        ))}
                    </div>
                </div>
                <div className="glass rounded-3xl p-6">
                    <h2 className="font-display text-lg font-semibold mb-4 flex items-center gap-2">
                        <i className="bi bi-lightbulb text-violet" /> Topics ({topics.length})
                    </h2>
                    <div className="space-y-2">
                        {topics.map(n => (
                            <div key={n.id} className="px-3 py-2 rounded-xl bg-violet/10 text-violet text-sm">{n.label}</div>
                        ))}
                    </div>
                </div>
                <div className="glass rounded-3xl p-6">
                    <h2 className="font-display text-lg font-semibold mb-4 flex items-center gap-2">
                        <i className="bi bi-file-earmark text-emerald" /> Documents ({docs.length})
                    </h2>
                    <div className="space-y-2">
                        {docs.map(n => (
                            <div key={n.id} className="px-3 py-2 rounded-xl bg-emerald/10 text-emerald text-sm truncate">{n.label}</div>
                        ))}
                    </div>
                </div>
            </div>
            <div className="glass rounded-3xl p-6">
                <h2 className="font-display text-lg font-semibold mb-4">Connections ({data.links?.length || 0})</h2>
                <p className="text-ink-muted text-sm">Courses connect to their topics and documents, forming your personal knowledge graph.</p>
            </div>
        </div>
    );
}

// ─── Error Boundary ────────────────────────────────────────────────────────────
class ErrorBoundary extends React.Component {
    constructor(props) { super(props); this.state = { hasError: false, error: null }; }
    static getDerivedStateFromError(error) { return { hasError: true, error }; }
    componentDidCatch(error, info) { console.error('ErrorBoundary:', error, info); }
    render() {
        if (this.state.hasError) {
            return (
                <div className="min-h-screen flex items-center justify-center">
                    <div className="glass rounded-3xl p-8 text-center max-w-md">
                        <i className="bi bi-exclamation-triangle text-4xl text-rose block mb-4" />
                        <h2 className="font-display text-2xl font-semibold mb-2">Something went wrong</h2>
                        <p className="text-ink-muted text-sm mb-6">{this.state.error?.message || 'An unexpected error occurred.'}</p>
                        <button onClick={() => window.location.reload()} className="px-6 py-3 rounded-xl bg-accent text-white font-semibold hover:bg-accent/90 transition">
                            Reload page
                        </button>
                    </div>
                </div>
            );
        }
        return this.props.children;
    }
}
// ─── Profile Page ─────────────────────────────────────────────────────────────
function ProfilePage() {
    const { user, login } = useAuth();
    const [form, setForm] = useState({
        full_name: user?.full_name || '',
        email: user?.email || '',
        institution: user?.institution || '',
        preferred_language: user?.preferred_language || 'en',
    });
    const [avatarFile, setAvatarFile] = useState(null);
    const [avatarPreview, setAvatarPreview] = useState(user?.avatar || null);
    const [loading, setLoading] = useState(false);
    const [error, setError] = useState('');
    const [success, setSuccess] = useState('');

    const set = (k, v) => setForm(f => ({ ...f, [k]: v }));

    const handleAvatarChange = (e) => {
        const file = e.target.files?.[0];
        if (!file) return;
        setAvatarFile(file);
        const reader = new FileReader();
        reader.onload = (ev) => setAvatarPreview(ev.target.result);
        reader.readAsDataURL(file);
    };

    const submit = async (e) => {
        e.preventDefault();
        setLoading(true); setError(''); setSuccess('');
        try {
            const fd = new FormData();
            Object.entries(form).forEach(([k, v]) => { if (v !== '') fd.append(k, v); });
            if (avatarFile) fd.append('avatar', avatarFile);
            const updated = await API.patchForm('/auth/profile/', fd);
            if (updated) {
                setSuccess('Profile updated successfully.');
                // Update auth context user
                if (login) {
                    // Refresh by re-fetching profile
                    const profile = await API.get('/auth/profile/');
                    if (profile) {
                        // Update user in auth context if possible
                    }
                }
            }
        } catch (err) { setError(err.message); }
        finally { setLoading(false); }
    };

    const cls = "w-full px-4 py-3 rounded-xl bg-white/5 border border-white/10 text-ink placeholder-ink-muted/50 focus:border-accent focus:ring-2 focus:ring-accent/20 focus:outline-none transition";

    return (
        <div className="space-y-8 max-w-2xl">
            <div>
                <p className="text-accent font-mono text-xs uppercase tracking-widest mb-2">Account</p>
                <h1 className="font-display text-5xl font-semibold tracking-tight leading-[0.95]">Your profile</h1>
            </div>

            {error && <div className="px-4 py-3 rounded-xl bg-rose/10 border border-rose/20 text-rose text-sm">{error}</div>}
            {success && <div className="px-4 py-3 rounded-xl bg-emerald/10 border border-emerald/20 text-emerald text-sm">{success}</div>}

            <div className="glass rounded-3xl p-8">
                <form onSubmit={submit} className="space-y-6">
                    {/* Avatar */}
                    <div className="flex items-center gap-6">
                        <div className="w-24 h-24 rounded-full overflow-hidden bg-white/5 border-2 border-white/10 flex items-center justify-center">
                            {avatarPreview ? (
                                <img src={avatarPreview} alt="Avatar" className="w-full h-full object-cover" />
                            ) : (
                                <i className="bi bi-person text-4xl text-ink-muted/50" />
                            )}
                        </div>
                        <div>
                            <label className="block text-xs font-semibold text-ink-muted uppercase tracking-widest mb-2">Profile picture</label>
                            <input type="file" accept="image/*" onChange={handleAvatarChange} className="text-sm text-ink-muted" />
                            <p className="text-xs text-ink-muted/50 mt-1">JPG, PNG, or GIF. Max 5MB.</p>
                        </div>
                    </div>

                    <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                        <div>
                            <label className="block text-xs font-semibold text-ink-muted uppercase tracking-widest mb-2">Full name</label>
                            <input type="text" value={form.full_name} onChange={e => set('full_name', e.target.value)} className={cls} placeholder="Your full name" />
                        </div>
                        <div>
                            <label className="block text-xs font-semibold text-ink-muted uppercase tracking-widest mb-2">Username</label>
                            <input type="text" value={user?.username || ''} disabled className={cls + ' opacity-50 cursor-not-allowed'} />
                        </div>
                        <div>
                            <label className="block text-xs font-semibold text-ink-muted uppercase tracking-widest mb-2">Email</label>
                            <input type="email" value={form.email} onChange={e => set('email', e.target.value)} className={cls} placeholder="you@example.com" />
                        </div>
                        <div>
                            <label className="block text-xs font-semibold text-ink-muted uppercase tracking-widest mb-2">Institution</label>
                            <input type="text" value={form.institution} onChange={e => set('institution', e.target.value)} className={cls} placeholder="Your school/university" />
                        </div>
                        <div>
                            <label className="block text-xs font-semibold text-ink-muted uppercase tracking-widest mb-2">Preferred language</label>
                            <select value={form.preferred_language} onChange={e => set('preferred_language', e.target.value)} className={cls}>
                                <option value="en">English</option>
                                <option value="bn">Bangla</option>
                            </select>
                        </div>
                    </div>

                    <div className="flex gap-3 pt-2">
                        <button type="submit" disabled={loading} className="px-6 py-3 rounded-xl bg-accent text-white font-semibold hover:bg-accent/90 transition disabled:opacity-50">
                            {loading ? 'Saving...' : 'Save changes'}
                        </button>
                    </div>
                </form>
            </div>

            <div className="glass rounded-3xl p-8">
                <h2 className="font-display text-lg font-semibold mb-4">Account info</h2>
                <div className="space-y-2 text-sm">
                    <p><span className="text-ink-muted">Role:</span> {user?.role}</p>
                    <p><span className="text-ink-muted">Member since:</span> {user?.date_joined ? new Date(user.date_joined).toLocaleDateString() : ''}</p>
                    <p><span className="text-ink-muted">Streak:</span> {user?.streak_days} days</p>
                    <p><span className="text-ink-muted">Courses:</span> {user?.course_count}</p>
                </div>
            </div>
        </div>
    );
}

function App() {
    const { user, loading, login, register, logout } = useAuth();
    const { route } = useHashRoute();
    const { installable, setInstallable } = usePWAInstall();

    if (loading) {
        return (
            <div className="min-h-screen flex items-center justify-center">
                <div className="w-10 h-10 border-2 border-accent border-t-transparent rounded-full animate-spin" />
            </div>
        );
    }

    if (!user) {
        if (route === '#/register') return <RegisterPage onRegister={register} />;
        return <LoginPage onLogin={login} />;
    }

    let page = <DashboardPage />;
    const r = route.replace('#', '') || '/';
    if (r === '/' || r === '') page = <DashboardPage />;
    else if (r.startsWith('/planner')) page = <PlannerPage />;
    else if (r.startsWith('/courses/')) {
        const courseId = r.split('/')[2];
        if (!courseId) page = <CoursesPage />;
        else page = <CourseDetailPage courseId={courseId} />;
    } else if (r === '/courses') page = <CoursesPage />;
    else if (r.startsWith('/documents')) page = <DocumentsPage />;
    else if (r === '/quizzes/daily') page = <DailyReviewPage />;
    else if (r.startsWith('/quizzes')) page = <QuizzesPage />;
    else if (r.startsWith('/chat')) page = <ChatPage />;
    else if (r.startsWith('/knowledge-map')) page = <KnowledgeMapPage />;
    else if (r.startsWith('/progress')) page = <ProgressPage />;
    else if (r.startsWith('/analytics')) page = <AnalyticsPage />;
    else if (r.startsWith('/profile')) page = <ProfilePage />;
    else page = <DashboardPage />;

    return (
        <>
            <Shell user={user} onLogout={logout}>{page}</Shell>
            <InstallBanner
                installable={installable}
                onInstall={async () => { await install(); setInstallable(false); }}
                onDismiss={() => setInstallable(false)}
            />
        </>
    );
}

// ─── Mount ─────────────────────────────────────────────────────────────────────
ReactDOM.createRoot(document.getElementById('root')).render(
    <ErrorBoundary>
        <App />
    </ErrorBoundary>
);
