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
    const [installable, setInstallable] = useState(() => !!window.__deferredInstallPrompt);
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
        <div className="toast-in fixed bottom-24 lg:bottom-6 left-1/2 -translate-x-1/2 z-[65] flex items-center gap-3 px-4 py-3 rounded-2xl glass border border-white/10 shadow-xl w-[calc(100%-2rem)] max-w-md">
            <Logo size={28} />
            <span className="text-sm flex-1">Install StudyMate for one-tap access</span>
            <button onClick={onInstall} className={btn('primary', 'sm')}>Install</button>
            <button onClick={onDismiss} aria-label="Dismiss" className={ICON_BTN}><i className="bi bi-x-lg" /></button>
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

// ─── UI primitives ─────────────────────────────────────────────────────────────
// Color roles: orange = actions, violet = AI, emerald = success, rose = danger.
// Primary buttons use dark text on orange (7.5:1) instead of white (2.8:1).
const BTN_BASE = 'inline-flex items-center justify-center gap-2 rounded-xl transition active:scale-[0.98] disabled:opacity-50 disabled:cursor-not-allowed whitespace-nowrap';
const BTN_SIZES = { sm: 'px-3.5 py-2 text-sm', md: 'px-5 py-2.5 text-sm', lg: 'px-6 py-3.5 text-base' };
const BTN_KINDS = {
    primary: 'bg-accent text-zinc-950 font-semibold hover:bg-accent/90 shadow-lg shadow-accent/20',
    ghost: 'glass text-ink font-medium hover:bg-white/10',
    ai: 'bg-violet/15 text-violet border border-violet/30 font-semibold hover:bg-violet/25 shadow-lg shadow-violet/10 hover:shadow-violet/25',
    danger: 'bg-[#e11d48] text-white font-semibold hover:bg-[#be123c]',
    subtle: 'bg-white/5 text-ink font-medium hover:bg-white/10',
};
const btn = (kind = 'primary', size = 'md') => `${BTN_BASE} ${BTN_KINDS[kind] || BTN_KINDS.primary} ${BTN_SIZES[size] || BTN_SIZES.md}`;
const ICON_BTN = 'w-8 h-8 shrink-0 inline-flex items-center justify-center rounded-lg text-ink-muted hover:text-ink hover:bg-white/10 transition';
const ICON_BTN_DANGER = 'w-8 h-8 shrink-0 inline-flex items-center justify-center rounded-lg text-ink-muted hover:text-rose hover:bg-rose/10 transition';
const FIELD = 'w-full px-4 py-3 rounded-xl bg-white/5 border border-white/10 text-ink placeholder-ink-muted/50 focus:border-accent focus:ring-2 focus:ring-accent/20 focus:outline-none transition';
const LABEL = 'block text-xs font-semibold text-ink-muted uppercase tracking-widest mb-2';
const EYEBROW = 'text-accent font-mono text-xs uppercase tracking-widest mb-2';
const H1 = 'font-display text-4xl md:text-5xl font-semibold tracking-tight leading-[1.05]';

// Module-level handles so any component can raise a toast or a confirm
// dialog without prop drilling.  <UIHost /> (mounted once in App) fills them.
const ui = {
    toast: (message) => { console.warn(message); },
    confirm: async () => false,
};

const cap = (s) => (s ? String(s).charAt(0).toUpperCase() + String(s).slice(1) : s);
const plural = (n, word, many) => `${n} ${Number(n) === 1 ? word : (many || word + 's')}`;
const reducedMotion = () => !!(window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches);
const listOf = (d) => (Array.isArray(d) ? d : (d && Array.isArray(d.results) ? d.results : []));
const firstName = (user) => ((user && user.full_name) || '').trim().split(/\s+/)[0] || (user && user.username) || '';
const fmtDate = (iso, opts) => {
    if (!iso) return '';
    const d = /^\d{4}-\d{2}-\d{2}$/.test(iso) ? new Date(iso + 'T00:00:00') : new Date(iso);
    return d.toLocaleDateString(undefined, opts || { month: 'short', day: 'numeric' });
};

// Fetch every page of a paginated list endpoint (bounded).
async function getAll(path, maxPages = 10) {
    let url = path + (path.includes('?') ? '&' : '?') + 'page_size=100';
    let out = [];
    for (let i = 0; i < maxPages && url; i++) {
        const d = await API.get(url);
        if (Array.isArray(d)) return d;
        out = out.concat((d && d.results) || []);
        url = d && d.next ? d.next.replace(/^.*?\/api(?=\/)/, '') : null;
    }
    return out;
}

function dueInfo(iso) {
    if (!iso) return null;
    const due = new Date(iso);
    const now = new Date();
    const today = new Date(); today.setHours(0, 0, 0, 0);
    const dueDay = new Date(due); dueDay.setHours(0, 0, 0, 0);
    const days = Math.round((dueDay - today) / 86400000);
    if (due < now) return { tone: 'rose', label: days < 0 ? `Overdue ${-days}d` : 'Overdue' };
    if (days === 0) return { tone: 'accent', label: 'Today ' + due.toLocaleTimeString(undefined, { hour: 'numeric', minute: '2-digit' }) };
    if (days === 1) return { tone: 'accent', label: 'Tomorrow' };
    if (days < 7) return { tone: 'muted', label: `In ${days} days` };
    return { tone: 'muted', label: fmtDate(iso) };
}

function DueChip({ iso }) {
    const d = dueInfo(iso);
    if (!d) return null;
    const tone = { rose: 'bg-rose/10 text-rose', accent: 'bg-accent/10 text-accent', muted: 'bg-white/5 text-ink-muted' }[d.tone];
    return (
        <span className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-md text-[11px] font-medium whitespace-nowrap ${tone}`}>
            <i className="bi bi-clock" />{d.label}
        </span>
    );
}

function useMediaQuery(query) {
    const get = () => !!(window.matchMedia && window.matchMedia(query).matches);
    const [matches, setMatches] = useState(get);
    useEffect(() => {
        if (!window.matchMedia) return undefined;
        const mq = window.matchMedia(query);
        const onChange = () => setMatches(mq.matches);
        onChange();
        if (mq.addEventListener) mq.addEventListener('change', onChange); else mq.addListener(onChange);
        return () => { if (mq.removeEventListener) mq.removeEventListener('change', onChange); else mq.removeListener(onChange); };
    }, [query]);
    return matches;
}

function UIHost() {
    const [toasts, setToasts] = useState([]);
    const [dialog, setDialog] = useState(null);
    const confirmRef = useRef(null);
    const dialogRef = useRef(null);
    dialogRef.current = dialog;

    useEffect(() => {
        ui.toast = (message, kind = 'info') => {
            const id = Date.now() + Math.random();
            setToasts(list => [...list.slice(-2), { id, kind, message: String(message || 'Something went wrong.') }]);
            setTimeout(() => setToasts(list => list.filter(t => t.id !== id)), kind === 'error' ? 6000 : 3500);
        };
        ui.confirm = (opts) => new Promise(resolve => {
            const o = typeof opts === 'string' ? { title: opts } : (opts || {});
            setDialog({ ...o, resolve });
        });
        return () => { ui.toast = (m) => console.warn(m); ui.confirm = async () => false; };
    }, []);

    const close = (value) => {
        const d = dialogRef.current;
        if (d) d.resolve(value);
        setDialog(null);
    };

    useEffect(() => {
        if (!dialog) return undefined;
        if (confirmRef.current) confirmRef.current.focus();
        // Capture phase so Escape closes only this dialog, not a modal beneath it.
        const onKey = (e) => { if (e.key === 'Escape') { e.stopImmediatePropagation(); close(false); } };
        window.addEventListener('keydown', onKey, true);
        return () => window.removeEventListener('keydown', onKey, true);
    }, [dialog]);

    const toneBorder = { info: 'border-white/10', success: 'border-emerald/40', error: 'border-rose/40' };
    const toneIcon = { info: 'bi-info-circle text-ink-muted', success: 'bi-check-circle-fill text-emerald', error: 'bi-exclamation-circle-fill text-rose' };
    return (
        <>
            <div className="fixed z-[70] bottom-24 lg:bottom-6 left-4 right-4 sm:left-auto sm:w-96 flex flex-col gap-2 pointer-events-none" aria-live="polite">
                {toasts.map(t => (
                    <div key={t.id} role={t.kind === 'error' ? 'alert' : 'status'}
                         className={`toast-in pointer-events-auto glass rounded-2xl px-4 py-3 flex items-start gap-3 border shadow-2xl ${toneBorder[t.kind] || toneBorder.info}`}>
                        <i className={`bi ${toneIcon[t.kind] || toneIcon.info} mt-0.5`} />
                        <p className="text-sm flex-1">{t.message}</p>
                        <button onClick={() => setToasts(list => list.filter(x => x.id !== t.id))} aria-label="Dismiss" className="text-ink-muted hover:text-ink">
                            <i className="bi bi-x-lg text-xs" />
                        </button>
                    </div>
                ))}
            </div>
            {dialog && (
                <div className="fixed inset-0 z-[80] flex items-center justify-center bg-black/60 backdrop-blur-sm px-4 fade-in" onClick={() => close(false)}>
                    <div role="alertdialog" aria-modal="true" aria-labelledby="ui-confirm-title"
                         className="zoom-in glass rounded-3xl p-6 w-full max-w-sm" onClick={e => e.stopPropagation()}>
                        <div className={`w-11 h-11 rounded-2xl flex items-center justify-center mb-4 ${dialog.danger ? 'bg-rose/15 text-rose' : 'bg-accent/15 text-accent'}`}>
                            <i className={`bi ${dialog.danger ? 'bi-trash3' : 'bi-question-lg'} text-lg`} />
                        </div>
                        <h2 id="ui-confirm-title" className="font-display text-xl font-semibold">{dialog.title || 'Are you sure?'}</h2>
                        {dialog.body && <p className="text-sm text-ink-muted mt-1">{dialog.body}</p>}
                        <div className="flex gap-3 mt-6">
                            <button onClick={() => close(false)} className={btn('ghost') + ' flex-1'}>{dialog.cancelLabel || 'Cancel'}</button>
                            <button ref={confirmRef} onClick={() => close(true)} className={btn(dialog.danger ? 'danger' : 'primary') + ' flex-1'}>
                                {dialog.confirmLabel || 'Confirm'}
                            </button>
                        </div>
                    </div>
                </div>
            )}
        </>
    );
}

function Modal({ title, onClose, children, width = 'max-w-md' }) {
    return (
        <div className="fixed inset-0 z-50 flex items-end sm:items-center justify-center bg-black/60 backdrop-blur-sm fade-in"
             onClick={onClose} role="dialog" aria-modal="true" aria-label={title}>
            <div className={`modal-in glass rounded-t-3xl sm:rounded-3xl p-6 sm:p-8 w-full ${width} max-h-[90vh] overflow-y-auto`} onClick={e => e.stopPropagation()}>
                <div className="flex items-center justify-between gap-4 mb-6">
                    <h2 className="font-display text-2xl font-semibold">{title}</h2>
                    <button onClick={onClose} aria-label="Close" className={ICON_BTN}><i className="bi bi-x-lg" /></button>
                </div>
                {children}
            </div>
        </div>
    );
}

function CountUp({ value, decimals = 0, suffix = '', duration = 900 }) {
    const target = Number(value) || 0;
    const skip = () => reducedMotion() || document.hidden;
    const [shown, setShown] = useState(() => (skip() ? target : 0));
    useEffect(() => {
        if (skip()) { setShown(target); return undefined; }
        let raf;
        const start = performance.now();
        const tick = (now) => {
            const t = Math.min(1, (now - start) / duration);
            setShown(target * (1 - Math.pow(1 - t, 3)));
            if (t < 1) raf = requestAnimationFrame(tick);
        };
        raf = requestAnimationFrame(tick);
        // rAF is paused in background tabs; never leave a number stuck at 0.
        const done = setTimeout(() => { cancelAnimationFrame(raf); setShown(target); }, duration + 150);
        return () => { cancelAnimationFrame(raf); clearTimeout(done); };
    }, [target, duration]);
    return <span className="tabular-nums">{shown.toFixed(decimals)}{suffix}</span>;
}

const TONE_HEX = { accent: '#f97316', violet: '#8b5cf6', emerald: '#10b981', rose: '#f43f5e' };

function ProgressRing({ value = 0, size = 72, stroke = 7, tone = 'accent', label, children }) {
    const pct = Math.max(0, Math.min(100, Number(value) || 0));
    const r = (size - stroke) / 2;
    const c = 2 * Math.PI * r;
    const [drawn, setDrawn] = useState(() => (reducedMotion() ? pct : 0));
    useEffect(() => { const t = setTimeout(() => setDrawn(pct), 40); return () => clearTimeout(t); }, [pct]);
    return (
        <div className="relative inline-flex items-center justify-center shrink-0" style={{ width: size, height: size }}
             role="img" aria-label={label || `${Math.round(pct)}%`}>
            <svg width={size} height={size} className="-rotate-90" aria-hidden="true">
                <circle cx={size / 2} cy={size / 2} r={r} fill="none" strokeWidth={stroke} className="ring-track" />
                <circle cx={size / 2} cy={size / 2} r={r} fill="none" stroke={TONE_HEX[tone] || tone} strokeWidth={stroke}
                        strokeLinecap="round" strokeDasharray={c} strokeDashoffset={c * (1 - drawn / 100)} className="ring-value" />
            </svg>
            <div className="absolute inset-0 flex items-center justify-center" aria-hidden="true">{children}</div>
        </div>
    );
}

function AnimatedBar({ value = 0, tone = 'accent' }) {
    const pct = Math.max(0, Math.min(100, Number(value) || 0));
    const [w, setW] = useState(() => (reducedMotion() ? pct : 0));
    useEffect(() => { const t = setTimeout(() => setW(pct), 40); return () => clearTimeout(t); }, [pct]);
    const bg = { accent: 'bg-accent', violet: 'bg-violet', emerald: 'bg-emerald', rose: 'bg-rose' }[tone] || 'bg-accent';
    return (
        <div className="h-2 rounded-full bg-white/5 overflow-hidden">
            <div className={`h-full rounded-full ${bg} bar-fill`} style={{ width: w + '%' }} />
        </div>
    );
}

// Safe Markdown subset rendered to React elements (never innerHTML):
// paragraphs, #-headings, -/*/• and 1. lists, **bold**, `code`, [n] citations.
const FALLBACK_PREFIX = /^\s*\[Local fallback mode\]\s*/i;

function renderInline(text, keyBase) {
    return String(text).split(/(\*\*[^*]+\*\*|`[^`]+`|\[\d+\])/g).filter(p => p !== '').map((p, i) => {
        const k = keyBase + '-' + i;
        if (/^\*\*[^*]+\*\*$/.test(p)) return <strong key={k} className="font-semibold text-ink">{p.slice(2, -2)}</strong>;
        if (/^`[^`]+`$/.test(p)) return <code key={k} className="px-1.5 py-0.5 rounded bg-white/10 font-mono text-[0.85em]">{p.slice(1, -1)}</code>;
        if (/^\[\d+\]$/.test(p)) return <sup key={k} className="cite-badge">{p.slice(1, -1)}</sup>;
        return <React.Fragment key={k}>{p}</React.Fragment>;
    });
}

function Markdown({ text, className = '' }) {
    const blocks = [];
    let list = null;
    let para = [];
    const flushPara = () => { if (para.length) { blocks.push({ type: 'p', text: para.join(' ') }); para = []; } };
    const flushList = () => { if (list) { blocks.push(list); list = null; } };
    String(text || '').replace(/\r\n/g, '\n').split('\n').forEach(raw => {
        const line = raw.replace(/\s+$/, '');
        if (!line.trim()) { flushPara(); flushList(); return; }
        const heading = line.match(/^(#{1,4})\s+(.*)$/);
        const bullet = line.match(/^\s*[-*•]\s+(.*)$/);
        const numbered = line.match(/^\s*\d+[.)]\s+(.*)$/);
        if (heading) { flushPara(); flushList(); blocks.push({ type: 'h', text: heading[2] }); return; }
        if (bullet || numbered) {
            flushPara();
            const type = bullet ? 'ul' : 'ol';
            if (!list || list.type !== type) { flushList(); list = { type, items: [] }; }
            list.items.push((bullet || numbered)[1]);
            return;
        }
        flushList();
        para.push(line.trim());
    });
    flushPara(); flushList();
    return (
        <div className={'md ' + className}>
            {blocks.map((b, i) => {
                if (b.type === 'h') return <p key={i} className="font-semibold text-ink">{renderInline(b.text, 'h' + i)}</p>;
                if (b.type === 'ul') return <ul key={i}>{b.items.map((it, j) => <li key={j}>{renderInline(it, `u${i}-${j}`)}</li>)}</ul>;
                if (b.type === 'ol') return <ol key={i}>{b.items.map((it, j) => <li key={j}>{renderInline(it, `o${i}-${j}`)}</li>)}</ol>;
                return <p key={i}>{renderInline(b.text, 'p' + i)}</p>;
            })}
        </div>
    );
}

function Tabs({ tabs, value, onChange, label = 'Sections' }) {
    const refs = useRef({});
    const onKey = (e, i) => {
        if (e.key !== 'ArrowRight' && e.key !== 'ArrowLeft') return;
        e.preventDefault();
        const next = tabs[(i + (e.key === 'ArrowRight' ? 1 : tabs.length - 1)) % tabs.length];
        onChange(next.id);
        if (refs.current[next.id]) refs.current[next.id].focus();
    };
    return (
        <div role="tablist" aria-label={label} className="inline-flex max-w-full overflow-x-auto p-1 rounded-2xl bg-white/5 border border-white/5 gap-1">
            {tabs.map((t, i) => {
                const active = value === t.id;
                return (
                    <button key={t.id} ref={el => { refs.current[t.id] = el; }} role="tab" aria-selected={active} tabIndex={active ? 0 : -1}
                            onClick={() => onChange(t.id)} onKeyDown={e => onKey(e, i)}
                            className={`px-4 py-2 rounded-xl text-sm font-medium transition inline-flex items-center gap-2 whitespace-nowrap ${active ? 'bg-accent/15 text-accent' : 'text-ink-muted hover:text-ink'}`}>
                        <i className={`bi ${t.icon}`} />{t.label}
                        {t.count != null && <span className={`text-[11px] px-1.5 rounded-md ${active ? 'bg-accent/20' : 'bg-white/10'}`}>{t.count}</span>}
                    </button>
                );
            })}
        </div>
    );
}

function MenuButton({ label, icon, items, kind = 'ghost', align = 'right' }) {
    const [open, setOpen] = useState(false);
    const ref = useRef(null);
    useEffect(() => {
        if (!open) return undefined;
        const onDown = (e) => { if (ref.current && !ref.current.contains(e.target)) setOpen(false); };
        const onKey = (e) => { if (e.key === 'Escape') setOpen(false); };
        document.addEventListener('mousedown', onDown);
        document.addEventListener('keydown', onKey);
        return () => { document.removeEventListener('mousedown', onDown); document.removeEventListener('keydown', onKey); };
    }, [open]);
    return (
        <div className="relative" ref={ref}>
            <button onClick={() => setOpen(o => !o)} aria-haspopup="menu" aria-expanded={open} className={btn(kind)}>
                <i className={`bi ${icon}`} />{label}<i className={`bi bi-chevron-down text-xs transition ${open ? 'rotate-180' : ''}`} />
            </button>
            {open && (
                <div role="menu" className={`zoom-in absolute ${align === 'right' ? 'right-0 origin-top-right' : 'left-0 origin-top-left'} mt-2 w-64 menu-surface rounded-2xl p-1.5 z-40 shadow-2xl`}>
                    {items.map(it => (
                        <button key={it.label} role="menuitem" onClick={() => { setOpen(false); it.onSelect(); }}
                                className="w-full flex items-start gap-3 px-3 py-2.5 rounded-xl text-sm text-left hover:bg-white/10 transition">
                            <i className={`bi ${it.icon} text-ink-muted mt-0.5`} />
                            <span className="flex-1"><span className="block font-medium">{it.label}</span>{it.hint && <span className="block text-xs text-ink-muted">{it.hint}</span>}</span>
                        </button>
                    ))}
                </div>
            )}
        </div>
    );
}

function DocStatus({ status }) {
    const map = {
        ready: ['bg-emerald/10 text-emerald', 'Ready'],
        failed: ['bg-rose/10 text-rose', 'Failed'],
        processing: ['bg-accent/10 text-accent', 'Processing'],
        pending: ['bg-white/5 text-ink-muted', 'Queued'],
    };
    const [cls, label] = map[status] || map.pending;
    return (
        <span className={`inline-flex items-center gap-1.5 px-2 py-0.5 rounded-md text-[11px] font-medium ${cls}`}>
            {(status === 'processing' || status === 'pending') && <span className="spinner spinner-xs" aria-hidden="true" />}{label}
        </span>
    );
}

// Polls documents that are still being processed until they settle.
function useDocPolling(docs, setDocs) {
    const polls = useRef(0);
    useEffect(() => {
        const pending = docs.filter(d => d.status === 'pending' || d.status === 'processing');
        if (!pending.length || polls.current > 60) return undefined;
        const t = setTimeout(async () => {
            polls.current += 1;
            const updates = await Promise.all(pending.map(d => API.get(`/documents/${d.id}/status/`).catch(() => null)));
            setDocs(prev => prev.map(d => {
                const u = updates.find(x => x && String(x.id) === String(d.id));
                return u ? { ...d, ...u } : d;
            }));
        }, 2500);
        return () => clearTimeout(t);
    }, [docs]);
}


const NAV_PRIMARY = [
    { path: '#/', icon: 'bi-grid-1x2', label: 'Dashboard', short: 'Home' },
    { path: '#/courses', icon: 'bi-journal-bookmark', label: 'Courses' },
    { path: '#/quizzes', icon: 'bi-patch-question', label: 'Quizzes' },
    { path: '#/chat', icon: 'bi-stars', label: 'Tutor' },
    { path: '#/planner', icon: 'bi-calendar-check', label: 'Planner' },
    { path: '#/documents', icon: 'bi-collection', label: 'Library' },
    { path: '#/analytics', icon: 'bi-graph-up', label: 'Analytics' },
];
const NAV_MOBILE = ['#/', '#/courses', '#/chat', '#/planner'];
const NAV_MORE = [
    { path: '#/quizzes', icon: 'bi-patch-question', label: 'Quizzes' },
    { path: '#/review', icon: 'bi-layers', label: 'Flashcards' },
    { path: '#/documents', icon: 'bi-collection', label: 'Library' },
    { path: '#/analytics', icon: 'bi-graph-up', label: 'Analytics' },
    { path: '#/knowledge-map', icon: 'bi-diagram-3', label: 'Knowledge map' },
    { path: '#/profile', icon: 'bi-person-circle', label: 'Profile' },
];
const isActive = (route, path) => (path === '#/' ? (route === '#/' || route === '#' || route === '') : (route === path || route.startsWith(path + '/')));

function Avatar({ user, size = 36 }) {
    const initial = ((((user && (user.full_name || user.username)) || '').trim()[0]) || '?').toUpperCase();
    if (user && user.avatar) {
        return <img src={user.avatar} alt="" className="rounded-full object-cover border border-white/10" style={{ width: size, height: size }} />;
    }
    return (
        <span className="rounded-full bg-accent/20 text-accent font-semibold flex items-center justify-center" style={{ width: size, height: size, fontSize: size * 0.4 }}>
            {initial}
        </span>
    );
}

function Shell({ user, onLogout, children }) {
    const { route } = useHashRoute();
    const [dark, setDark] = useState(() => localStorage.getItem('sm_theme') !== 'light');
    const [menuOpen, setMenuOpen] = useState(false);
    const [moreOpen, setMoreOpen] = useState(false);
    const menuRef = useRef(null);

    useEffect(() => {
        document.documentElement.classList.toggle('dark', dark);
        document.documentElement.classList.toggle('light', !dark);
        localStorage.setItem('sm_theme', dark ? 'dark' : 'light');
        document.body.style.background = dark ? '#09090b' : '#fafaf9';
        document.body.style.color = dark ? '#fafafa' : '#18181b';
    }, [dark]);

    // Close menus and start each page at the top.
    useEffect(() => { setMenuOpen(false); setMoreOpen(false); window.scrollTo(0, 0); }, [route]);

    useEffect(() => {
        const handler = (e) => {
            if (e.key !== 'Escape') return;
            setMenuOpen(false);
            const lastFocused = document.activeElement;
            const dialog = document.querySelector('[role="dialog"][aria-modal="true"]');
            if (dialog) dialog.click();
            window.requestAnimationFrame(() => {
                if (lastFocused && document.contains(lastFocused)) {
                    try { lastFocused.focus(); } catch (err) { /* ignore */ }
                }
            });
        };
        window.addEventListener('keydown', handler);
        return () => window.removeEventListener('keydown', handler);
    }, []);

    useEffect(() => {
        if (!menuOpen) return undefined;
        const onDown = (e) => { if (menuRef.current && !menuRef.current.contains(e.target)) setMenuOpen(false); };
        document.addEventListener('mousedown', onDown);
        return () => document.removeEventListener('mousedown', onDown);
    }, [menuOpen]);

    const name = (user && (user.full_name || user.username)) || '';
    const moreActive = NAV_MORE.some(n => isActive(route, n.path)) && !NAV_MOBILE.some(p => isActive(route, p));
    const pageKey = route.split('?')[0];

    return (
        <div className="min-h-screen">
            <div className="mesh-bg" />
            <a href="#main" className="sr-only focus:not-sr-only focus:fixed focus:top-3 focus:left-3 focus:z-[90] focus:px-4 focus:py-2 focus:rounded-xl focus:bg-accent focus:text-zinc-950">Skip to content</a>

            <header className="sticky top-0 z-50 glass border-b border-white/5">
                <div className="max-w-7xl mx-auto px-4 sm:px-6 h-16 flex items-center justify-between gap-4">
                    <a href="#/" className="flex items-center gap-2.5 no-underline shrink-0">
                        <Logo size={32} />
                        <span className="font-display font-semibold text-lg tracking-tight">StudyMate<span className="text-accent">AI</span></span>
                    </a>
                    <nav aria-label="Primary" className="hidden lg:flex items-center gap-1">
                        {NAV_PRIMARY.map(n => {
                            const active = isActive(route, n.path);
                            return (
                                <a key={n.path} href={n.path} aria-current={active ? 'page' : undefined} title={n.label}
                                   className={`px-3 py-2 rounded-lg text-sm font-medium transition inline-flex items-center gap-1.5 ${active ? 'text-accent bg-accent/10' : 'text-ink-muted hover:text-ink hover:bg-white/5'}`}>
                                    <i className={`bi ${n.icon}`} /><span className="hidden xl:inline">{n.label}</span>
                                </a>
                            );
                        })}
                    </nav>
                    <div className="flex items-center gap-2">
                        <button onClick={() => setDark(d => !d)} aria-label={dark ? 'Switch to light theme' : 'Switch to dark theme'}
                                className="w-9 h-9 rounded-lg flex items-center justify-center text-ink-muted hover:text-ink hover:bg-white/5 transition">
                            <i className={`bi ${dark ? 'bi-moon-stars' : 'bi-sun'}`} />
                        </button>
                        <div className="relative hidden lg:block" ref={menuRef}>
                            <button onClick={() => setMenuOpen(o => !o)} aria-haspopup="menu" aria-expanded={menuOpen} aria-label="Account menu"
                                    className="rounded-full ring-2 ring-transparent hover:ring-accent/40 focus-visible:ring-accent transition">
                                <Avatar user={user} size={36} />
                            </button>
                            {menuOpen && (
                                <div role="menu" className="zoom-in origin-top-right absolute right-0 top-full mt-2 w-64 menu-surface rounded-2xl p-1.5 shadow-2xl">
                                    <div className="flex items-center gap-3 px-3 py-3 mb-1 border-b border-white/5">
                                        <Avatar user={user} size={40} />
                                        <div className="min-w-0"><p className="text-sm font-medium truncate">{name}</p><p className="text-xs text-ink-muted truncate">{user && user.email}</p></div>
                                    </div>
                                    {[['#/profile', 'bi-person-circle', 'Profile'], ['#/review', 'bi-layers', 'Flashcard review'], ['#/knowledge-map', 'bi-diagram-3', 'Knowledge map']].map(([href, icon, label]) => (
                                        <a key={href} href={href} role="menuitem" className="flex items-center gap-3 px-3 py-2 rounded-xl text-sm text-ink-muted hover:text-ink hover:bg-white/5">
                                            <i className={`bi ${icon}`} />{label}
                                        </a>
                                    ))}
                                    <button onClick={onLogout} role="menuitem" className="w-full flex items-center gap-3 px-3 py-2 rounded-xl text-sm text-rose hover:bg-rose/10">
                                        <i className="bi bi-box-arrow-right" />Sign out
                                    </button>
                                </div>
                            )}
                        </div>
                    </div>
                </div>
            </header>

            {/* Mobile / tablet bottom navigation: 4 destinations + More */}
            <nav aria-label="Primary" className="fixed bottom-0 inset-x-0 z-50 glass border-t border-white/5 lg:hidden pb-[env(safe-area-inset-bottom)]">
                <div className="grid grid-cols-5">
                    {NAV_PRIMARY.filter(n => NAV_MOBILE.includes(n.path)).map(n => {
                        const active = isActive(route, n.path);
                        return (
                            <a key={n.path} href={n.path} aria-current={active ? 'page' : undefined}
                               className={`relative flex flex-col items-center gap-1 py-2.5 text-[11px] font-medium transition ${active ? 'text-accent' : 'text-ink-muted'}`}>
                                {active && <span className="absolute top-0 h-0.5 w-8 rounded-full bg-accent" />}
                                <i className={`bi ${n.icon} text-lg leading-none`} />{n.short || n.label}
                            </a>
                        );
                    })}
                    <button onClick={() => setMoreOpen(true)} aria-expanded={moreOpen} aria-haspopup="dialog"
                            className={`relative flex flex-col items-center gap-1 py-2.5 text-[11px] font-medium transition ${moreActive ? 'text-accent' : 'text-ink-muted'}`}>
                        {moreActive && <span className="absolute top-0 h-0.5 w-8 rounded-full bg-accent" />}
                        <i className="bi bi-grid-3x3-gap text-lg leading-none" />More
                    </button>
                </div>
            </nav>

            {moreOpen && (
                <div className="fixed inset-0 z-[60] lg:hidden bg-black/60 backdrop-blur-sm fade-in" role="dialog" aria-modal="true" aria-label="More" onClick={() => setMoreOpen(false)}>
                    <div className="sheet-up absolute bottom-0 inset-x-0 menu-surface rounded-t-3xl p-5 pb-8" onClick={e => e.stopPropagation()}>
                        <div className="w-10 h-1 rounded-full bg-white/20 mx-auto mb-5" />
                        <div className="flex items-center gap-3 mb-5">
                            <Avatar user={user} size={44} />
                            <div className="min-w-0"><p className="font-medium truncate">{name}</p><p className="text-xs text-ink-muted truncate">{user && user.email}</p></div>
                        </div>
                        <div className="grid grid-cols-3 gap-3">
                            {NAV_MORE.map(n => (
                                <a key={n.path} href={n.path}
                                   className={`flex flex-col items-center gap-2 p-3 rounded-2xl text-xs text-center transition ${isActive(route, n.path) ? 'bg-accent/10 text-accent' : 'bg-white/5 text-ink hover:bg-white/10'}`}>
                                    <i className={`bi ${n.icon} text-xl`} />{n.label}
                                </a>
                            ))}
                        </div>
                        <div className="flex gap-3 mt-5">
                            <button onClick={() => setDark(d => !d)} className={btn('subtle') + ' flex-1'}>
                                <i className={`bi ${dark ? 'bi-sun' : 'bi-moon-stars'}`} />{dark ? 'Light mode' : 'Dark mode'}
                            </button>
                            <button onClick={onLogout} className={BTN_BASE + ' ' + BTN_SIZES.md + ' flex-1 bg-rose/10 text-rose font-medium hover:bg-rose/15'}>
                                <i className="bi bi-box-arrow-right" />Sign out
                            </button>
                        </div>
                    </div>
                </div>
            )}

            <main id="main" className="max-w-7xl mx-auto px-4 sm:px-6 py-6 md:py-8 pb-28 lg:pb-12">
                <div key={pageKey} className="page-enter">{children}</div>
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


// ─── Dashboard ─────────────────────────────────────────────────────────────────
const KIND_ICON = { exam: 'bi-mortarboard', quiz: 'bi-patch-question', project: 'bi-kanban', assignment: 'bi-journal-check', other: 'bi-flag' };

function DashboardPage({ user }) {
    const [state, setState] = useState({ loading: true });
    useEffect(() => {
        let alive = true;
        Promise.all([
            API.get('/dashboard/summary/').catch(() => null),
            getAll('/deadlines/').catch(() => []),
            getAll('/assignments/').catch(() => []),
            getAll('/courses/').catch(() => []),
            API.get('/dashboard/analytics/').catch(() => null),
        ]).then(([summary, deadlines, assignments, courses, analytics]) => {
            if (alive) setState({ loading: false, summary: summary || {}, deadlines, assignments, courses, mastery: ((analytics && analytics.courses) || []).filter(c => c.attempt_count > 0) });
        });
        return () => { alive = false; };
    }, []);

    if (state.loading) return <LoadingSkeleton />;
    const s = state.summary;
    const codeOf = Object.fromEntries(state.courses.map(c => [c.id, c.code]));
    const upcoming = [
        ...state.deadlines.filter(d => !d.completed).map(d => ({ key: 'd' + d.id, title: d.title, due: d.due_at, meta: [codeOf[d.course], cap(d.kind)], icon: KIND_ICON[d.kind] || 'bi-flag' })),
        ...state.assignments.filter(a => a.status === 'todo' || a.status === 'in_progress')
            .map(a => ({ key: 'a' + a.id, title: a.title, due: a.due_at, meta: [codeOf[a.course], a.status === 'in_progress' ? 'In progress' : 'Assignment'], icon: 'bi-journal-check' })),
    ].filter(x => x.due).sort((x, y) => new Date(x.due) - new Date(y.due)).slice(0, 5);
    const weekAhead = Date.now() + 7 * 86400000;
    const dueThisWeek = upcoming.filter(u => new Date(u.due).getTime() <= weekAhead).length;
    const cardsDue = s.flashcards_due || 0;
    const now = new Date();
    const hour = now.getHours();
    const greet = hour < 5 ? 'Good night' : hour < 12 ? 'Good morning' : hour < 18 ? 'Good afternoon' : 'Good evening';
    const name = firstName(user);
    const recent = [...state.courses].sort((a, b) => new Date(b.updated_at) - new Date(a.updated_at)).slice(0, 3);
    const summaryLine = (dueThisWeek || cardsDue)
        ? [dueThisWeek ? `${plural(dueThisWeek, 'item')} due this week` : null, cardsDue ? `${plural(cardsDue, 'flashcard')} to review` : null].filter(Boolean).join(' · ')
        : "You're all caught up.";

    return (
        <div className="space-y-6">
            <header className="flex flex-col md:flex-row md:items-end justify-between gap-4">
                <div>
                    <p className={EYEBROW}>{now.toLocaleDateString(undefined, { weekday: 'long', month: 'long', day: 'numeric' })}</p>
                    <h1 className={H1}>{greet}{name ? ', ' : ''}<span className="text-accent">{name}</span></h1>
                    <p className="text-ink-muted mt-2">{summaryLine}</p>
                </div>
                <div className="flex gap-3">
                    <a href="#/chat" className={btn('ai')}><i className="bi bi-stars" />Ask the tutor</a>
                    <a href="#/courses" className={btn('ghost')}><i className="bi bi-plus-lg" />New course</a>
                </div>
            </header>

            <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
                <section className="lg:col-span-2 glass rounded-3xl p-5 md:p-6" aria-labelledby="today-h">
                    <div className="flex items-center justify-between mb-4">
                        <h2 id="today-h" className="font-display text-xl font-semibold">Today</h2>
                        <a href="#/planner" className="text-sm text-ink-muted hover:text-ink">Planner <i className="bi bi-arrow-right" /></a>
                    </div>
                    <ul className="space-y-2 stagger">
                        {cardsDue > 0 && (
                            <li style={{ '--i': 0 }}>
                                <a href="#/review" className="flex items-center gap-4 p-4 rounded-2xl bg-violet/10 border border-violet/20 hover:border-violet/40 transition">
                                    <span className="w-11 h-11 shrink-0 rounded-xl bg-violet/20 text-violet flex items-center justify-center"><i className="bi bi-layers text-lg" /></span>
                                    <span className="flex-1 min-w-0">
                                        <span className="block font-medium">{plural(cardsDue, 'flashcard')} due for review</span>
                                        <span className="block text-xs text-ink-muted">About {Math.max(1, Math.round(cardsDue * 0.2))} min with spaced repetition</span>
                                    </span>
                                    <span className={btn('primary', 'sm')}>Review</span>
                                </a>
                            </li>
                        )}
                        {upcoming.map((u, i) => (
                            <li key={u.key} style={{ '--i': i + 1 }}>
                                <a href="#/planner" className="flex items-center gap-4 p-3 rounded-2xl hover:bg-white/5 transition">
                                    <span className="w-10 h-10 shrink-0 rounded-xl bg-white/5 text-ink-muted flex items-center justify-center"><i className={`bi ${u.icon}`} /></span>
                                    <span className="flex-1 min-w-0">
                                        <span className="block text-sm font-medium truncate">{u.title}</span>
                                        <span className="block text-xs text-ink-muted">{u.meta.filter(Boolean).join(' · ')}</span>
                                    </span>
                                    <DueChip iso={u.due} />
                                </a>
                            </li>
                        ))}
                        {cardsDue === 0 && upcoming.length === 0 && (
                            <li className="flex flex-col items-center text-center py-8">
                                <span className="w-12 h-12 rounded-2xl bg-emerald/10 text-emerald flex items-center justify-center mb-3 pop-in"><i className="bi bi-check2-all text-xl" /></span>
                                <p className="font-medium">Nothing due soon</p>
                                <p className="text-sm text-ink-muted mt-1 mb-4">Plan ahead or test yourself while it's quiet.</p>
                                <div className="flex gap-2"><a href="#/planner" className={btn('ghost', 'sm')}>Add a deadline</a><a href="#/quizzes" className={btn('primary', 'sm')}>Take a quiz</a></div>
                            </li>
                        )}
                    </ul>
                </section>

                <aside className="glass rounded-3xl p-5 md:p-6 flex flex-col gap-5" aria-labelledby="progress-h">
                    <h2 id="progress-h" className="font-display text-xl font-semibold">Your progress</h2>
                    <div className="flex items-center gap-5">
                        <ProgressRing value={s.average_score || 0} size={96} stroke={9} label={`Average quiz score ${Math.round(s.average_score || 0)} percent`}>
                            <span className="font-display text-2xl font-semibold"><CountUp value={s.average_score || 0} suffix="%" /></span>
                        </ProgressRing>
                        <div className="min-w-0">
                            <p className="text-sm font-medium">Average quiz score</p>
                            <p className="text-xs text-ink-muted mt-1">Best {Math.round(s.best_score || 0)}% · {plural(s.attempts || 0, 'attempt')}</p>
                            <a href="#/analytics" className="text-xs text-accent hover:underline mt-2 inline-block">View analytics</a>
                        </div>
                    </div>
                    <div className="grid grid-cols-3 gap-2 text-center">
                        {[['bi-fire', 'text-accent', s.streak_days, 'day streak'], ['bi-file-earmark-text', 'text-ink-muted', s.documents, 'documents'], ['bi-chat-dots', 'text-violet', s.questions_asked, 'questions']].map(([icon, tone, v, label]) => (
                            <div key={label} className="rounded-2xl bg-white/5 py-3">
                                <i className={`bi ${icon} ${tone}`} />
                                <p className="font-display text-2xl font-semibold mt-1"><CountUp value={v || 0} /></p>
                                <p className="text-[11px] text-ink-muted">{label}</p>
                            </div>
                        ))}
                    </div>
                    {state.mastery.length > 0 && (
                        <div className="pt-4 border-t border-white/5 space-y-3">
                            <p className="text-xs font-semibold text-ink-muted uppercase tracking-widest">Mastery by course</p>
                            {state.mastery.slice(0, 4).map(c => (
                                <a key={c.course_id} href={`#/courses/${c.course_id}`} className="block group">
                                    <div className="flex justify-between text-xs mb-1.5">
                                        <span className="font-mono text-ink-muted group-hover:text-accent transition">{c.course_code}</span>
                                        <span className="font-semibold">{Math.round(c.average_score || 0)}%</span>
                                    </div>
                                    <AnimatedBar value={c.average_score || 0} tone={c.average_score >= 80 ? 'emerald' : c.average_score >= 50 ? 'accent' : 'rose'} />
                                </a>
                            ))}
                        </div>
                    )}
                </aside>
            </div>

            <section aria-labelledby="continue-h">
                <div className="flex items-center justify-between mb-3">
                    <h2 id="continue-h" className="font-display text-xl font-semibold">Continue learning</h2>
                    <a href="#/courses" className="text-sm text-ink-muted hover:text-ink">All courses <i className="bi bi-arrow-right" /></a>
                </div>
                {recent.length === 0 ? (
                    <EmptyState icon="bi-journal-bookmark" title="No courses yet" desc="Create a course, upload your material, and the tutor and quizzes come with it."
                                action={<a href="#/courses" className={btn('primary')}><i className="bi bi-plus-lg" />Create a course</a>} />
                ) : (
                    <div className="grid grid-cols-1 md:grid-cols-3 gap-4 stagger">
                        {recent.map((c, i) => <CourseCard key={c.id} c={c} index={i} />)}
                    </div>
                )}
            </section>

            <nav aria-label="Shortcuts" className="flex flex-wrap gap-2">
                {[['#/documents/clip', 'bi-scissors', 'Clip a web page'], ['#/notes/new', 'bi-journal-plus', 'New note'], ['#/review', 'bi-layers', 'Flashcards'], ['#/knowledge-map', 'bi-diagram-3', 'Knowledge map']].map(([href, icon, label]) => (
                    <a key={href} href={href} className="inline-flex items-center gap-2 px-3.5 py-2 rounded-full bg-white/5 border border-white/5 text-sm text-ink-muted hover:text-ink hover:border-accent/30 transition">
                        <i className={`bi ${icon} text-accent`} />{label}
                    </a>
                ))}
            </nav>
        </div>
    );
}

function CourseCard({ c, index = 0 }) {
    return (
        <a href={`#/courses/${c.id}`} style={{ '--i': index }} className="glass rounded-3xl p-5 lift group block">
            <div className="flex items-center gap-3 mb-5">
                <span className="w-11 h-11 shrink-0 rounded-xl bg-gradient-to-br from-accent/25 to-violet/20 text-accent font-display font-semibold flex items-center justify-center">
                    {(c.code || '?').replace(/\s+/g, '').slice(0, 2).toUpperCase()}
                </span>
                <span className="min-w-0">
                    <span className="block font-mono text-xs text-accent">{c.code}</span>
                    <span className="block font-medium truncate">{c.title}</span>
                </span>
            </div>
            <div className="flex items-center justify-between text-xs text-ink-muted">
                <span>{plural(c.document_count || 0, 'document')} · {plural(c.quiz_count || 0, 'quiz', 'quizzes')}</span>
                <i className="bi bi-arrow-right transition group-hover:translate-x-1 group-hover:text-accent" />
            </div>
        </a>
    );
}


function LoadingSkeleton() {
    return (
        <div className="space-y-6 animate-pulse" aria-busy="true" aria-label="Loading">
            <div className="space-y-3">
                <div className="h-3 w-32 rounded bg-white/5" />
                <div className="h-10 w-72 max-w-full rounded-xl bg-white/5" />
            </div>
            <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
                <div className="lg:col-span-2 h-64 rounded-3xl bg-white/5" />
                <div className="h-64 rounded-3xl bg-white/5" />
            </div>
            <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
                <div className="h-28 rounded-3xl bg-white/5" /><div className="h-28 rounded-3xl bg-white/5" /><div className="h-28 rounded-3xl bg-white/5" />
            </div>
        </div>
    );
}

function EmptyState({ icon, title, desc, action }) {
    return (
        <div className="glass rounded-3xl text-center py-14 px-6 flex flex-col items-center">
            <span className="w-14 h-14 rounded-2xl bg-white/5 text-ink-muted flex items-center justify-center mb-4">
                <i className={`bi ${icon} text-2xl`} />
            </span>
            <h3 className="font-display text-2xl font-semibold mb-2">{title}</h3>
            {desc && <p className="text-ink-muted max-w-md">{desc}</p>}
            {action && <div className="mt-6 flex flex-wrap gap-3 justify-center">{action}</div>}
        </div>
    );
}

function NotFoundPage() {
    return <EmptyState icon="bi-signpost-split" title="Page not found" desc="That link doesn't lead anywhere." action={<a href="#/" className={btn('primary')}>Go to dashboard</a>} />;
}


// ─── Planner ───────────────────────────────────────────────────────────────────
const BOARD_COLUMNS = [
    { id: 'todo', label: 'To do', icon: 'bi-circle' },
    { id: 'in_progress', label: 'In progress', icon: 'bi-circle-half' },
    { id: 'done', label: 'Done', icon: 'bi-check-circle-fill' },
];
const columnOf = (a) => (a.status === 'todo' ? 'todo' : a.status === 'in_progress' ? 'in_progress' : 'done');
const STATUS_FOR_COLUMN = { todo: 'todo', in_progress: 'in_progress', done: 'submitted' };
const TODO_KEY = 'studymate_todos';

function loadTodos() {
    try {
        const raw = JSON.parse(localStorage.getItem(TODO_KEY) || '[]');
        // Older builds mirrored assignments into this list; assignments now
        // live on the board directly, so drop those copies.
        return Array.isArray(raw) ? raw.filter(t => !t.assignmentId) : [];
    } catch (e) { return []; }
}

function PlannerPage() {
    const [deadlines, setDeadlines] = useState([]);
    const [assignments, setAssignments] = useState([]);
    const [notes, setNotes] = useState([]);
    const [courses, setCourses] = useState([]);
    const [loading, setLoading] = useState(true);
    const [modal, setModal] = useState(null);
    const [todos, setTodos] = useState(loadTodos);
    const [newTodo, setNewTodo] = useState('');
    const [editing, setEditing] = useState(null); // { key, text }
    const [dragOver, setDragOver] = useState(null);

    const saveTodos = (next) => {
        setTodos(next);
        try { localStorage.setItem(TODO_KEY, JSON.stringify(next)); } catch (e) { /* storage full or disabled */ }
    };

    useEffect(() => {
        saveTodos(loadTodos());
        let alive = true;
        Promise.all([
            getAll('/deadlines/').catch(() => []),
            getAll('/assignments/').catch(() => []),
            getAll('/notes/').catch(() => []),
            getAll('/courses/').catch(() => []),
        ]).then(([d, a, n, c]) => {
            if (!alive) return;
            setDeadlines(d); setAssignments(a); setNotes(n); setCourses(c); setLoading(false);
        });
        return () => { alive = false; };
    }, []);

    const codeOf = Object.fromEntries(courses.map(c => [c.id, c.code]));
    const items = [
        ...assignments.map(a => ({ kind: 'assignment', key: 'a:' + a.id, id: a.id, title: a.title, col: columnOf(a), due: a.due_at, course: codeOf[a.course], graded: a.status === 'graded' })),
        ...todos.map(t => ({ kind: 'todo', key: 't:' + t.id, id: t.id, title: t.text, col: t.status || 'todo' })),
    ];

    const moveItem = async (item, col) => {
        if (!item || item.col === col) return;
        if (item.kind === 'todo') { saveTodos(todos.map(t => (t.id === item.id ? { ...t, status: col } : t))); return; }
        const before = assignments;
        const status = STATUS_FOR_COLUMN[col];
        setAssignments(prev => prev.map(a => (a.id === item.id ? { ...a, status } : a)));
        try { await API.patch(`/assignments/${item.id}/`, { status }); }
        catch (e) { setAssignments(before); ui.toast(e.message, 'error'); }
    };

    const removeItem = async (item) => {
        if (item.kind === 'todo') { saveTodos(todos.filter(t => t.id !== item.id)); return; }
        const ok = await ui.confirm({ title: 'Delete this assignment?', body: `"${item.title}" will be removed from your plan.`, confirmLabel: 'Delete', danger: true });
        if (!ok) return;
        try { await API.delete(`/assignments/${item.id}/`); setAssignments(prev => prev.filter(a => a.id !== item.id)); ui.toast('Assignment deleted.', 'success'); }
        catch (e) { ui.toast(e.message, 'error'); }
    };

    const saveEdit = async () => {
        if (!editing) return;
        const { key, text } = editing;
        setEditing(null);
        const title = text.trim();
        if (!title) return;
        const [kind, id] = [key.slice(0, key.indexOf(':')), key.slice(key.indexOf(':') + 1)];
        if (kind === 't') { saveTodos(todos.map(t => (String(t.id) === id ? { ...t, text: title } : t))); return; }
        const target = kind === 'a' ? 'assignments' : 'deadlines';
        const setter = kind === 'a' ? setAssignments : setDeadlines;
        setter(prev => prev.map(x => (String(x.id) === id ? { ...x, title } : x)));
        try { await API.patch(`/${target}/${id}/`, { title }); } catch (e) { ui.toast(e.message, 'error'); }
    };

    const addTodo = (e) => {
        e.preventDefault();
        if (!newTodo.trim()) return;
        saveTodos([...todos, { id: Date.now(), text: newTodo.trim(), status: 'todo' }]);
        setNewTodo('');
    };

    const toggleDeadline = async (d) => {
        setDeadlines(prev => prev.map(x => (x.id === d.id ? { ...x, completed: !d.completed } : x)));
        try { await API.patch(`/deadlines/${d.id}/`, { completed: !d.completed }); }
        catch (e) { setDeadlines(prev => prev.map(x => (x.id === d.id ? { ...x, completed: d.completed } : x))); ui.toast(e.message, 'error'); }
    };

    const removeDeadline = async (d) => {
        const ok = await ui.confirm({ title: 'Delete this deadline?', body: `"${d.title}"`, confirmLabel: 'Delete', danger: true });
        if (!ok) return;
        try { await API.delete(`/deadlines/${d.id}/`); setDeadlines(prev => prev.filter(x => x.id !== d.id)); }
        catch (e) { ui.toast(e.message, 'error'); }
    };

    const removeNote = async (n) => {
        const ok = await ui.confirm({ title: 'Delete this note?', body: `"${n.title}"`, confirmLabel: 'Delete', danger: true });
        if (!ok) return;
        try { await API.delete(`/notes/${n.id}/`); setNotes(prev => prev.filter(x => x.id !== n.id)); }
        catch (e) { ui.toast(e.message, 'error'); }
    };

    const onDrop = (e, col) => {
        e.preventDefault();
        setDragOver(null);
        const key = e.dataTransfer.getData('text/plain');
        moveItem(items.find(i => i.key === key), col);
    };

    if (loading) return <LoadingSkeleton />;

    const sortedDeadlines = [...deadlines].sort((a, b) => (a.completed - b.completed) || (new Date(a.due_at) - new Date(b.due_at)));
    const openCount = items.filter(i => i.col !== 'done').length;
    const editInput = (cls) => (
        <input value={editing.text} autoFocus aria-label="Edit title" onChange={e => setEditing({ ...editing, text: e.target.value })}
               onBlur={saveEdit} onKeyDown={e => { if (e.key === 'Enter') saveEdit(); if (e.key === 'Escape') { e.stopPropagation(); setEditing(null); } }}
               className={'w-full px-2 py-1 rounded-lg bg-white/5 border border-accent text-ink text-sm focus:outline-none ' + (cls || '')} />
    );

    return (
        <div className="space-y-6">
            <header className="flex flex-col md:flex-row md:items-end justify-between gap-4">
                <div>
                    <p className={EYEBROW}>Planner</p>
                    <h1 className={H1}>Your plan</h1>
                    <p className="text-ink-muted mt-2">{plural(openCount, 'open task')} · {plural(deadlines.filter(d => !d.completed).length, 'upcoming deadline')}</p>
                </div>
                <div className="flex flex-wrap gap-2">
                    <button onClick={() => setModal('deadline')} className={btn('ghost')}><i className="bi bi-calendar-plus" />Deadline</button>
                    <a href="#/notes/new" className={btn('ghost')}><i className="bi bi-journal-plus" />Note</a>
                    <button onClick={() => setModal('assignment')} className={btn('primary')}><i className="bi bi-plus-lg" />Assignment</button>
                </div>
            </header>

            <div className="grid grid-cols-1 xl:grid-cols-[minmax(0,1fr)_360px] gap-6 items-start">
                <section aria-label="Task board" className="grid grid-cols-1 md:grid-cols-3 gap-4">
                    {BOARD_COLUMNS.map((col, ci) => {
                        const colItems = items.filter(i => i.col === col.id);
                        return (
                            <div key={col.id} onDragOver={e => { e.preventDefault(); setDragOver(col.id); }} onDragLeave={() => setDragOver(null)} onDrop={e => onDrop(e, col.id)}
                                 className={`rounded-3xl border p-3 min-h-[220px] transition board-col ${dragOver === col.id ? 'border-accent/50 bg-accent/5' : 'border-white/5'}`}>
                                <h2 className="flex items-center gap-2 px-2 pt-1 pb-3 text-sm font-semibold">
                                    <i className={`bi ${col.icon} ${col.id === 'done' ? 'text-emerald' : col.id === 'in_progress' ? 'text-accent' : 'text-ink-muted'}`} />
                                    {col.label}<span className="ml-auto text-xs font-normal text-ink-muted">{colItems.length}</span>
                                </h2>
                                {col.id === 'todo' && (
                                    <form onSubmit={addTodo} className="mb-2">
                                        <input value={newTodo} onChange={e => setNewTodo(e.target.value)} placeholder="+ Add a personal task"
                                               aria-label="Add a personal task" className="w-full px-3 py-2 rounded-xl bg-transparent border border-dashed border-white/15 text-sm text-ink placeholder-ink-muted/60 focus:border-accent focus:outline-none transition" />
                                    </form>
                                )}
                                <div className="space-y-2 stagger">
                                    {colItems.map((item, i) => (
                                        <article key={item.key} draggable={!editing}
                                                 onDragStart={e => { e.dataTransfer.setData('text/plain', item.key); e.dataTransfer.effectAllowed = 'move'; }}
                                                 style={{ '--i': i }} className="board-card group rounded-2xl p-3.5 cursor-grab active:cursor-grabbing">
                                            <div className="flex items-start gap-2">
                                                <div className="flex-1 min-w-0">
                                                    {editing && editing.key === item.key ? editInput() : (
                                                        <p className={`text-sm font-medium break-words ${item.col === 'done' ? 'line-through text-ink-muted' : ''}`}>{item.title}</p>
                                                    )}
                                                </div>
                                            </div>
                                            <div className="flex items-center gap-2 mt-2 flex-wrap">
                                                {item.kind === 'assignment'
                                                    ? <span className="text-[11px] font-mono text-accent">{item.course || 'Assignment'}</span>
                                                    : <span className="text-[11px] text-ink-muted"><i className="bi bi-person mr-1" />Personal</span>}
                                                {item.due && item.col !== 'done' && <DueChip iso={item.due} />}
                                                {item.graded && <span className="text-[11px] px-1.5 py-0.5 rounded-md bg-emerald/10 text-emerald">Graded</span>}
                                                <div className="hover-reveal ml-auto flex items-center -mr-1">
                                                    {ci > 0 && <button onClick={() => moveItem(item, BOARD_COLUMNS[ci - 1].id)} aria-label={`Move to ${BOARD_COLUMNS[ci - 1].label}`} className={ICON_BTN}><i className="bi bi-arrow-left-short text-lg" /></button>}
                                                    {ci < BOARD_COLUMNS.length - 1 && <button onClick={() => moveItem(item, BOARD_COLUMNS[ci + 1].id)} aria-label={`Move to ${BOARD_COLUMNS[ci + 1].label}`} className={ICON_BTN}><i className="bi bi-arrow-right-short text-lg" /></button>}
                                                    <button onClick={() => setEditing({ key: item.key, text: item.title })} aria-label="Rename" className={ICON_BTN}><i className="bi bi-pencil" /></button>
                                                    <button onClick={() => removeItem(item)} aria-label="Delete" className={ICON_BTN_DANGER}><i className="bi bi-trash3" /></button>
                                                </div>
                                            </div>
                                        </article>
                                    ))}
                                    {colItems.length === 0 && <p className="text-xs text-ink-muted/70 text-center py-6">{col.id === 'done' ? 'Finished work lands here.' : 'Drop tasks here.'}</p>}
                                </div>
                            </div>
                        );
                    })}
                </section>

                <aside className="space-y-6">
                    <section className="glass rounded-3xl p-5" aria-labelledby="deadlines-h">
                        <div className="flex items-center justify-between mb-3">
                            <h2 id="deadlines-h" className="font-display text-lg font-semibold">Deadlines</h2>
                            <button onClick={() => setModal('deadline')} aria-label="Add deadline" className={ICON_BTN}><i className="bi bi-plus-lg" /></button>
                        </div>
                        {sortedDeadlines.length === 0 ? <p className="text-sm text-ink-muted py-2">No deadlines yet.</p> : (
                            <ul className="space-y-1">
                                {sortedDeadlines.map(d => (
                                    <li key={d.id} className={`group flex items-start gap-3 p-2 rounded-xl hover:bg-white/5 transition ${d.completed ? 'opacity-60' : ''}`}>
                                        <input type="checkbox" checked={!!d.completed} onChange={() => toggleDeadline(d)} aria-label={`Mark "${d.title}" ${d.completed ? 'not done' : 'done'}`} className="mt-1 w-4 h-4 rounded shrink-0 cursor-pointer" />
                                        <div className="flex-1 min-w-0">
                                            {editing && editing.key === 'd:' + d.id ? editInput() : (
                                                <p className={`text-sm font-medium truncate ${d.completed ? 'line-through text-ink-muted' : ''}`}>{d.title}</p>
                                            )}
                                            <div className="flex items-center gap-2 mt-1 flex-wrap">
                                                <span className="text-[11px] text-ink-muted">{[cap(d.kind), codeOf[d.course]].filter(Boolean).join(' · ')}</span>
                                                {!d.completed && <DueChip iso={d.due_at} />}
                                            </div>
                                        </div>
                                        <div className="hover-reveal flex shrink-0">
                                            <button onClick={() => setEditing({ key: 'd:' + d.id, text: d.title })} aria-label="Rename deadline" className={ICON_BTN}><i className="bi bi-pencil" /></button>
                                            <button onClick={() => removeDeadline(d)} aria-label="Delete deadline" className={ICON_BTN_DANGER}><i className="bi bi-trash3" /></button>
                                        </div>
                                    </li>
                                ))}
                            </ul>
                        )}
                    </section>

                    <section className="glass rounded-3xl p-5" aria-labelledby="focus-h">
                        <h2 id="focus-h" className="font-display text-lg font-semibold mb-4">Focus timer</h2>
                        <PomodoroTimer />
                    </section>

                    <section className="glass rounded-3xl p-5" aria-labelledby="notes-h">
                        <div className="flex items-center justify-between mb-3">
                            <h2 id="notes-h" className="font-display text-lg font-semibold">Notes</h2>
                            <a href="#/notes/new" aria-label="New note" className={ICON_BTN}><i className="bi bi-plus-lg" /></a>
                        </div>
                        {notes.length === 0 ? (
                            <p className="text-sm text-ink-muted py-2">No notes yet. <a href="#/notes/new" className="text-accent hover:underline">Write your first one</a>.</p>
                        ) : (
                            <ul className="space-y-1">
                                {notes.slice(0, 8).map(n => (
                                    <li key={n.id} className="group flex items-center gap-2 rounded-xl hover:bg-white/5 transition">
                                        <a href={`#/notes/${n.id}`} className="flex-1 min-w-0 p-2">
                                            <p className="text-sm font-medium truncate">{n.title || 'Untitled'}</p>
                                            <p className="text-xs text-ink-muted truncate">{[codeOf[n.course], fmtDate(n.updated_at)].filter(Boolean).join(' · ')}</p>
                                        </a>
                                        <button onClick={() => removeNote(n)} aria-label={`Delete note ${n.title}`} className={ICON_BTN_DANGER + ' hover-reveal mr-1'}><i className="bi bi-trash3" /></button>
                                    </li>
                                ))}
                            </ul>
                        )}
                    </section>
                </aside>
            </div>

            {modal === 'deadline' && (
                <Modal title="New deadline" onClose={() => setModal(null)}>
                    <DeadlineForm courses={courses} onCancel={() => setModal(null)}
                                  onCreated={(d) => { setDeadlines(prev => [...prev, d]); setModal(null); ui.toast('Deadline added.', 'success'); }} />
                </Modal>
            )}
            {modal === 'assignment' && (
                <Modal title="New assignment" onClose={() => setModal(null)}>
                    <AssignmentForm courses={courses} onCancel={() => setModal(null)}
                                    onCreated={(a) => { setAssignments(prev => [a, ...prev]); setModal(null); ui.toast('Assignment added to To do.', 'success'); }} />
                </Modal>
            )}
        </div>
    );
}


function PomodoroTimer() {
    const MODES = { focus: { label: 'Focus', minutes: 25, tone: 'accent' }, break: { label: 'Break', minutes: 5, tone: 'emerald' } };
    const [mode, setMode] = useState('focus');
    const total = MODES[mode].minutes * 60;
    const [secs, setSecs] = useState(total);
    const [running, setRunning] = useState(false);

    useEffect(() => {
        if (!running) return undefined;
        const iv = setInterval(() => setSecs(s => Math.max(0, s - 1)), 1000);
        return () => clearInterval(iv);
    }, [running]);

    useEffect(() => {
        if (secs > 0 || !running) return;
        setRunning(false);
        const next = mode === 'focus' ? 'break' : 'focus';
        ui.toast(mode === 'focus' ? 'Focus session done. Take a 5 minute break.' : 'Break over. Ready for another round?', 'success');
        setMode(next);
        setSecs(MODES[next].minutes * 60);
    }, [secs, running]);

    const switchMode = (m) => { setRunning(false); setMode(m); setSecs(MODES[m].minutes * 60); };
    const fmt = (s) => Math.floor(s / 60) + ':' + String(s % 60).padStart(2, '0');

    return (
        <div className="flex flex-col items-center">
            <div className="inline-flex p-1 rounded-xl bg-white/5 mb-5" role="group" aria-label="Timer mode">
                {Object.entries(MODES).map(([key, m]) => (
                    <button key={key} onClick={() => switchMode(key)} aria-pressed={mode === key}
                            className={`px-3 py-1 rounded-lg text-xs font-medium transition ${mode === key ? 'bg-accent/15 text-accent' : 'text-ink-muted hover:text-ink'}`}>
                        {m.label} {m.minutes}m
                    </button>
                ))}
            </div>
            <ProgressRing value={(1 - secs / total) * 100} size={156} stroke={10} tone={MODES[mode].tone} label={`${fmt(secs)} remaining`}>
                <div className="text-center">
                    <div className="font-display text-4xl font-semibold tabular-nums">{fmt(secs)}</div>
                    <div className="text-[11px] uppercase tracking-widest text-ink-muted mt-1">{running ? MODES[mode].label : 'Paused'}</div>
                </div>
            </ProgressRing>
            <div className="flex gap-2 mt-5">
                <button onClick={() => setRunning(r => !r)} className={btn('primary')}>
                    <i className={`bi ${running ? 'bi-pause-fill' : 'bi-play-fill'}`} />{running ? 'Pause' : 'Start'}
                </button>
                <button onClick={() => { setRunning(false); setSecs(total); }} className={btn('ghost')}><i className="bi bi-arrow-counterclockwise" />Reset</button>
            </div>
        </div>
    );
}


// ─── AI tutor (shared by the Tutor page and the course tutor panel) ────────────
async function streamAnswer({ sessionId, question, courseId, onToken }) {
    const headers = { 'Content-Type': 'application/json' };
    const csrf = API.getCsrf();
    if (csrf) headers['X-CSRFToken'] = csrf;
    const res = await fetch(API.base + '/chats/' + sessionId + '/ask_stream/', {
        method: 'POST', headers, credentials: 'include',
        body: JSON.stringify({ question, course: courseId }),
    });
    if (res.status === 401) { API.clearToken(); window.location.hash = '#/login'; return ''; }
    if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error((err.error && err.error.message) || err.detail || res.statusText);
    }
    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buffer = '';
    let content = '';
    for (;;) {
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
            if (evt.error) throw new Error((evt.error && evt.error.message) || 'The tutor could not answer.');
            const token = evt.token || evt.delta || (typeof evt.content === 'string' ? evt.content : '') || evt.text;
            if (token) { content += token; onToken(content); }
        }
    }
    return content;
}

function TypingDots() {
    return (
        <span className="inline-flex gap-1 py-1" role="status" aria-label="Tutor is typing">
            {[0, 1, 2].map(i => <span key={i} className="w-1.5 h-1.5 rounded-full bg-violet animate-bounce" style={{ animationDelay: i * 0.12 + 's' }} />)}
        </span>
    );
}

function ChatMessage({ m, streaming }) {
    if (m.role === 'user') {
        return (
            <div className="flex justify-end item-in">
                <div className="max-w-[85%] rounded-2xl rounded-br-md px-4 py-2.5 bg-accent/15 border border-accent/25 text-ink text-sm whitespace-pre-wrap break-words">{m.content}</div>
            </div>
        );
    }
    const raw = String(m.content || '');
    const offline = FALLBACK_PREFIX.test(raw);
    const text = raw.replace(FALLBACK_PREFIX, '');
    // One chip per document, listing its cited pages: "Notes.pdf · p.1, 3, 5".
    const byDoc = new Map();
    (m.citations || []).forEach(c => {
        const title = c.document_title || 'Source';
        if (!byDoc.has(title)) byDoc.set(title, new Set());
        if (c.page_number != null) byDoc.get(title).add(Number(c.page_number));
    });
    const cites = Array.from(byDoc.entries()).map(([title, pages]) => ({ title, pages: Array.from(pages).sort((a, b) => a - b) }));
    return (
        <div className="flex gap-3 item-in">
            <span className="w-8 h-8 shrink-0 rounded-xl bg-violet/15 text-violet flex items-center justify-center" aria-hidden="true"><i className="bi bi-stars" /></span>
            <div className="max-w-[88%] min-w-0 rounded-2xl rounded-tl-md px-4 py-3 bg-white/5 text-sm text-ink leading-relaxed break-words">
                {offline && (
                    <span className="inline-flex items-center gap-1.5 mb-2 px-2 py-0.5 rounded-md bg-violet/10 text-violet text-[11px] font-medium" title="No AI model is configured, so the tutor shows the most relevant passages from your material.">
                        <i className="bi bi-wifi-off" />Offline mode · matching passages
                    </span>
                )}
                {!text && streaming && <TypingDots />}
                {text && streaming && <p className="whitespace-pre-wrap">{text}<span className="stream-caret" aria-hidden="true" /></p>}
                {text && !streaming && <Markdown text={text} />}
                {cites.length > 0 && !streaming && (
                    <div className="mt-3 pt-3 border-t border-white/10 flex flex-wrap gap-1.5">
                        {cites.map(c => (
                            <span key={c.title} className="inline-flex items-center gap-1 px-2 py-1 rounded-lg bg-white/5 text-[11px] text-ink-muted max-w-full">
                                <i className="bi bi-file-earmark-text shrink-0" /><span className="truncate">{c.title}</span>
                                {c.pages.length > 0 && <span className="shrink-0">· p.{c.pages.join(', ')}</span>}
                            </span>
                        ))}
                    </div>
                )}
            </div>
        </div>
    );
}

function ChatThread({ session, courseId, placeholder = 'Ask a question…', suggestions = [], className = '' }) {
    const [messages, setMessages] = useState([]);
    const [question, setQuestion] = useState('');
    const [asking, setAsking] = useState(false);
    const [streamingId, setStreamingId] = useState(null);
    const [loading, setLoading] = useState(true);
    const mountedRef = useRef(true);
    const scrollRef = useRef(null);
    const sessionId = session && session.id;

    useEffect(() => () => { mountedRef.current = false; }, []);

    useEffect(() => {
        let alive = true;
        setMessages([]);
        if (!sessionId) { setLoading(!!session); return undefined; }
        setLoading(true);
        API.get('/chats/' + sessionId + '/')
            .then(d => { if (alive) { setMessages((d && d.messages) || []); setLoading(false); } })
            .catch(() => { if (alive) setLoading(false); });
        return () => { alive = false; };
    }, [sessionId]);

    useEffect(() => {
        const el = scrollRef.current;
        if (el) el.scrollTop = el.scrollHeight;
    }, [messages]);

    const ask = async (preset) => {
        const q = String(preset != null ? preset : question).trim();
        if (!q || !sessionId || asking) return;
        setAsking(true);
        setQuestion('');
        const userMsg = { id: 'u-' + Date.now(), role: 'user', content: q };
        const sid = 's-' + Date.now();
        setStreamingId(sid);
        setMessages(prev => [...prev, userMsg, { id: sid, role: 'assistant', content: '' }]);
        try {
            await streamAnswer({
                sessionId, question: q, courseId: courseId || session.course,
                onToken: (content) => { if (mountedRef.current) setMessages(prev => prev.map(m => (m.id === sid ? { ...m, content } : m))); },
            });
            const detail = await API.get('/chats/' + sessionId + '/');
            if (mountedRef.current && detail && detail.messages) setMessages(detail.messages);
        } catch (err) {
            if (mountedRef.current) {
                setMessages(prev => prev.filter(m => m.id !== sid && m.id !== userMsg.id));
                setQuestion(q);
                ui.toast(err.message || 'The tutor could not answer.', 'error');
            }
        } finally {
            if (mountedRef.current) { setAsking(false); setStreamingId(null); }
        }
    };

    return (
        <div className={'flex flex-col min-h-0 ' + className}>
            <div ref={scrollRef} className="flex-1 min-h-0 overflow-y-auto space-y-4 pr-1" aria-live="polite">
                {loading ? (
                    <div className="space-y-3 animate-pulse"><div className="h-10 w-2/3 rounded-2xl bg-white/5" /><div className="h-16 w-4/5 rounded-2xl bg-white/5 ml-auto" /></div>
                ) : messages.length === 0 ? (
                    <div className="h-full min-h-[240px] flex flex-col items-center justify-center text-center py-6">
                        <span className="w-12 h-12 rounded-2xl bg-violet/15 text-violet flex items-center justify-center mb-3"><i className="bi bi-stars text-xl" /></span>
                        <p className="font-medium mb-1">Ask about your material</p>
                        <p className="text-ink-muted text-sm mb-4 max-w-xs">Answers come only from this course's documents, with page citations.</p>
                        {suggestions.length > 0 && (
                            <div className="flex flex-wrap justify-center gap-2">
                                {suggestions.map(s => (
                                    <button key={s} onClick={() => ask(s)} disabled={!sessionId}
                                            className="px-3 py-1.5 rounded-full bg-white/5 border border-white/10 text-xs hover:border-violet/40 hover:text-violet transition">{s}</button>
                                ))}
                            </div>
                        )}
                    </div>
                ) : messages.map(m => <ChatMessage key={m.id} m={m} streaming={asking && m.id === streamingId} />)}
            </div>
            <form onSubmit={e => { e.preventDefault(); ask(); }} className="mt-4 flex gap-2">
                <input value={question} onChange={e => setQuestion(e.target.value)} placeholder={placeholder} aria-label="Your question"
                       className={FIELD} disabled={!sessionId} />
                <button type="submit" disabled={asking || !question.trim() || !sessionId} aria-label="Send question" className={btn('primary') + ' px-4'}>
                    {asking ? <span className="spinner" aria-hidden="true" /> : <i className="bi bi-arrow-up" />}
                </button>
            </form>
        </div>
    );
}

function CourseTutor({ courseId, courseCode, className = '' }) {
    const [session, setSession] = useState(null);
    const [failed, setFailed] = useState(false);
    useEffect(() => {
        let alive = true;
        setSession(null); setFailed(false);
        getAll('/chats/').then(async (list) => {
            let s = list.find(x => x.course === courseId);
            if (!s) s = await API.post('/chats/', { course: courseId, title: (courseCode || 'Course') + ' tutor' });
            if (alive) setSession(s);
        }).catch(() => { if (alive) setFailed(true); });
        return () => { alive = false; };
    }, [courseId]);

    return (
        <section className={'glass rounded-3xl p-5 flex flex-col ' + className} aria-label="Course tutor">
            <div className="flex items-center justify-between mb-4">
                <h2 className="font-display text-lg font-semibold flex items-center gap-2">
                    <span className="w-8 h-8 rounded-xl bg-violet/15 text-violet flex items-center justify-center"><i className="bi bi-stars" /></span>Course tutor
                </h2>
                <a href="#/chat" className="text-xs text-ink-muted hover:text-ink">All chats <i className="bi bi-arrow-up-right" /></a>
            </div>
            {failed ? (
                <p className="text-sm text-ink-muted">Couldn't start the tutor. Reload the page to try again.</p>
            ) : (
                <ChatThread session={session || { pending: true }} courseId={courseId} className="flex-1"
                            placeholder={`Ask about ${courseCode || 'this course'}…`}
                            suggestions={['Summarize the key ideas', 'What should I study first?', 'Explain the hardest concept simply']} />
            )}
        </section>
    );
}


function ChatPage() {
    const isWide = useMediaQuery('(min-width: 1024px)');
    const [sessions, setSessions] = useState([]);
    const [courses, setCourses] = useState([]);
    const [active, setActive] = useState(null);
    const [loading, setLoading] = useState(true);
    const [showNew, setShowNew] = useState(false);
    const [newCourseId, setNewCourseId] = useState('');
    const [newTitle, setNewTitle] = useState('');
    const [query, setQuery] = useState('');
    const [creating, setCreating] = useState(false);

    useEffect(() => {
        let alive = true;
        Promise.all([getAll('/chats/').catch(() => []), getAll('/courses/').catch(() => [])]).then(([s, c]) => {
            if (!alive) return;
            const sorted = [...s].sort((a, b) => new Date(b.updated_at) - new Date(a.updated_at));
            setSessions(sorted); setCourses(c); setNewCourseId(c[0] ? c[0].id : '');
            if (window.matchMedia && window.matchMedia('(min-width: 1024px)').matches && sorted[0]) setActive(sorted[0]);
            setLoading(false);
        });
        return () => { alive = false; };
    }, []);

    const createSession = async (e) => {
        e.preventDefault();
        if (!newCourseId) return;
        setCreating(true);
        try {
            const course = courses.find(c => c.id === newCourseId);
            const s = await API.post('/chats/', { course: newCourseId, title: newTitle.trim() || `${course ? course.code : 'New'} chat` });
            if (s) { setSessions(prev => [s, ...prev]); setActive(s); setShowNew(false); setNewTitle(''); }
        } catch (err) { ui.toast(err.message, 'error'); }
        finally { setCreating(false); }
    };

    const removeSession = async (s) => {
        const ok = await ui.confirm({ title: 'Delete this chat?', body: `"${s.title}" and its messages will be removed.`, confirmLabel: 'Delete', danger: true });
        if (!ok) return;
        try {
            await API.delete(`/chats/${s.id}/`);
            setSessions(prev => prev.filter(x => x.id !== s.id));
            if (active && active.id === s.id) setActive(null);
        } catch (err) { ui.toast(err.message, 'error'); }
    };

    if (loading) return <LoadingSkeleton />;

    const shown = sessions.filter(s => !query || (s.title + ' ' + (s.course_code || '')).toLowerCase().includes(query.toLowerCase()));
    const showList = isWide || !active;
    const showThread = isWide || !!active;

    return (
        <div className="space-y-6">
            <header className="flex flex-col md:flex-row md:items-end justify-between gap-4">
                <div>
                    <p className="text-violet font-mono text-xs uppercase tracking-widest mb-2">AI tutor</p>
                    <h1 className={H1}>Ask anything</h1>
                    <p className="text-ink-muted mt-2">Answers are grounded in your course material, with page citations.</p>
                </div>
                <button onClick={() => setShowNew(true)} disabled={courses.length === 0} className={btn('ai')}><i className="bi bi-plus-lg" />New chat</button>
            </header>

            {courses.length === 0 ? (
                <EmptyState icon="bi-stars" title="Create a course first" desc="The tutor answers from a course's uploaded material."
                            action={<a href="#/courses" className={btn('primary')}>Create a course</a>} />
            ) : (
                <div className="grid grid-cols-1 lg:grid-cols-[300px_minmax(0,1fr)] gap-6 items-start">
                    {showList && (
                        <aside className="glass rounded-3xl p-3 lg:sticky lg:top-24" aria-label="Chats">
                            <div className="relative mb-2">
                                <i className="bi bi-search absolute left-3 top-1/2 -translate-y-1/2 text-ink-muted text-sm" />
                                <input value={query} onChange={e => setQuery(e.target.value)} placeholder="Search chats" aria-label="Search chats"
                                       className="w-full pl-9 pr-3 py-2 rounded-xl bg-white/5 border border-white/5 text-sm focus:border-accent focus:outline-none" />
                            </div>
                            <ul className="space-y-1 max-h-[60vh] overflow-y-auto">
                                {shown.length === 0 && <li className="text-sm text-ink-muted px-3 py-4">No chats yet.</li>}
                                {shown.map(s => {
                                    const on = active && active.id === s.id;
                                    return (
                                        <li key={s.id} className={`group flex items-center rounded-xl transition ${on ? 'bg-violet/10' : 'hover:bg-white/5'}`}>
                                            <button onClick={() => setActive(s)} aria-current={on ? 'true' : undefined} className="flex-1 min-w-0 text-left px-3 py-2.5">
                                                <p className={`text-sm font-medium truncate ${on ? 'text-violet' : ''}`}>{s.title}</p>
                                                <p className="text-xs text-ink-muted truncate">{[s.course_code, plural(s.message_count || 0, 'message'), fmtDate(s.updated_at)].filter(Boolean).join(' · ')}</p>
                                            </button>
                                            <button onClick={() => removeSession(s)} aria-label={`Delete chat ${s.title}`} className={ICON_BTN_DANGER + ' hover-reveal mr-1'}><i className="bi bi-trash3" /></button>
                                        </li>
                                    );
                                })}
                            </ul>
                        </aside>
                    )}
                    {showThread && (
                        <section className="glass rounded-3xl p-5 flex flex-col h-[calc(100vh-15rem)] min-h-[460px]" aria-label="Conversation">
                            {active ? (
                                <>
                                    <div className="flex items-center gap-3 pb-4 mb-4 border-b border-white/5">
                                        {!isWide && <button onClick={() => setActive(null)} aria-label="Back to chats" className={ICON_BTN}><i className="bi bi-arrow-left" /></button>}
                                        <div className="min-w-0">
                                            <p className="font-medium truncate">{active.title}</p>
                                            <p className="text-xs text-ink-muted">{active.course_code}</p>
                                        </div>
                                    </div>
                                    <ChatThread key={active.id} session={active} courseId={active.course} className="flex-1"
                                                suggestions={['Summarize this course', 'Quiz me on the main concepts', 'What are the key definitions?']} />
                                </>
                            ) : (
                                <div className="flex-1 flex flex-col items-center justify-center text-center">
                                    <span className="w-14 h-14 rounded-2xl bg-violet/15 text-violet flex items-center justify-center mb-4"><i className="bi bi-stars text-2xl" /></span>
                                    <p className="font-display text-2xl font-semibold mb-1">Pick a chat</p>
                                    <p className="text-ink-muted text-sm">Or start a new one for any course.</p>
                                </div>
                            )}
                        </section>
                    )}
                </div>
            )}

            {showNew && (
                <Modal title="New chat" onClose={() => setShowNew(false)}>
                    <form onSubmit={createSession} className="space-y-4">
                        <div>
                            <label className={LABEL} htmlFor="chat-course">Course</label>
                            <select id="chat-course" value={newCourseId} onChange={e => setNewCourseId(e.target.value)} className={FIELD} required>
                                {courses.map(c => <option key={c.id} value={c.id}>{c.code} — {c.title}</option>)}
                            </select>
                        </div>
                        <div>
                            <label className={LABEL} htmlFor="chat-title">Title (optional)</label>
                            <input id="chat-title" value={newTitle} onChange={e => setNewTitle(e.target.value)} className={FIELD} placeholder="e.g. Exam revision" />
                        </div>
                        <div className="flex gap-3 pt-2">
                            <button type="button" onClick={() => setShowNew(false)} className={btn('ghost') + ' flex-1'}>Cancel</button>
                            <button type="submit" disabled={creating || !newCourseId} className={btn('primary') + ' flex-1'}>{creating ? 'Creating…' : 'Start chat'}</button>
                        </div>
                    </form>
                </Modal>
            )}
        </div>
    );
}


// ─── Courses ───────────────────────────────────────────────────────────────────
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
            if (course) { onCreated(course); onClose(); ui.toast(`${course.code} created.`, 'success'); }
        } catch (err) { setError(err.message); }
        finally { setLoading(false); }
    };

    return (
        <Modal title="New course" onClose={onClose} width="max-w-lg">
            {error && <div className="mb-4 px-4 py-3 rounded-xl bg-rose/10 border border-rose/20 text-rose text-sm" role="alert">{error}</div>}
            <form onSubmit={submit} className="space-y-4">
                <div className="grid grid-cols-2 gap-3">
                    <div><label className={LABEL} htmlFor="c-code">Code</label><input id="c-code" autoFocus value={form.code} onChange={e => set('code', e.target.value)} className={FIELD} placeholder="CSE 401" required /></div>
                    <div><label className={LABEL} htmlFor="c-sem">Semester</label><input id="c-sem" value={form.semester} onChange={e => set('semester', e.target.value)} className={FIELD} placeholder="Fall 2026" /></div>
                </div>
                <div><label className={LABEL} htmlFor="c-title">Title</label><input id="c-title" value={form.title} onChange={e => set('title', e.target.value)} className={FIELD} placeholder="Software Development IV" required /></div>
                <div><label className={LABEL} htmlFor="c-inst">Instructor</label><input id="c-inst" value={form.instructor} onChange={e => set('instructor', e.target.value)} className={FIELD} placeholder="Prof. Name" /></div>
                <div><label className={LABEL} htmlFor="c-desc">Description</label><textarea id="c-desc" value={form.description} onChange={e => set('description', e.target.value)} className={FIELD} rows={3} placeholder="What the course covers" /></div>
                <div className="flex gap-3 pt-2">
                    <button type="button" onClick={onClose} className={btn('ghost') + ' flex-1'}>Cancel</button>
                    <button type="submit" disabled={loading} className={btn('primary') + ' flex-1'}>{loading ? 'Creating…' : 'Create course'}</button>
                </div>
            </form>
        </Modal>
    );
}

function DocumentRow({ d, showCourse, onRemove, index = 0 }) {
    const icon = { pdf: 'bi-file-earmark-pdf', docx: 'bi-file-earmark-word', pptx: 'bi-file-earmark-slides', txt: 'bi-file-earmark-text', md: 'bi-markdown' }[d.file_type] || 'bi-file-earmark';
    const meta = [showCourse && d.course_code, d.page_count ? plural(d.page_count, 'page') : null, d.file_type_display || String(d.file_type || '').toUpperCase(), fmtDate(d.created_at)].filter(Boolean).join(' · ');
    return (
        <div style={{ '--i': index }} className="glass rounded-2xl p-4 flex items-start gap-4 group">
            <span className="w-11 h-11 shrink-0 rounded-xl bg-accent/10 text-accent flex items-center justify-center"><i className={`bi ${icon} text-lg`} /></span>
            <div className="flex-1 min-w-0">
                <div className="flex items-center gap-2 flex-wrap"><h3 className="font-medium truncate max-w-full">{d.title}</h3><DocStatus status={d.status} /></div>
                <p className="text-xs text-ink-muted mt-0.5">{meta}</p>
                {d.summary && <p className="text-sm text-ink-muted mt-2 line-clamp-2">{d.summary}</p>}
                {d.status === 'failed' && d.status_message && <p className="text-xs text-rose mt-2">{d.status_message}</p>}
            </div>
            <div className="flex items-center gap-1 shrink-0">
                {d.status === 'ready' && <a href={`/api/documents/${d.id}/download/`} target="_blank" rel="noopener" className={btn('subtle', 'sm')}><i className="bi bi-book" />Read</a>}
                {onRemove && <button onClick={() => onRemove(d)} aria-label={`Remove ${d.title}`} className={ICON_BTN_DANGER}><i className="bi bi-trash3" /></button>}
            </div>
        </div>
    );
}

function QuizCard({ q, onStart, onRemove, showCourse, index = 0 }) {
    const best = q.best_score;
    const tone = best >= 80 ? 'emerald' : best >= 50 ? 'accent' : 'rose';
    return (
        <div style={{ '--i': index }} className="glass rounded-3xl p-5 flex flex-col gap-4 lift group">
            <div className="flex items-start gap-4">
                {best != null ? (
                    <ProgressRing value={best} size={52} stroke={5} tone={tone} label={`Best score ${Math.round(best)} percent`}>
                        <span className="text-xs font-semibold">{Math.round(best)}%</span>
                    </ProgressRing>
                ) : (
                    <span className="w-[52px] h-[52px] shrink-0 rounded-full border border-dashed border-white/15 flex items-center justify-center text-ink-muted" title="Not attempted yet"><i className="bi bi-hourglass" /></span>
                )}
                <div className="flex-1 min-w-0">
                    <h3 className="font-display text-lg font-semibold leading-snug">{q.title}</h3>
                    <p className="text-xs text-ink-muted mt-1">{[showCourse && q.course_code, plural(q.question_count || 0, 'question'), cap(q.difficulty), fmtDate(q.created_at)].filter(Boolean).join(' · ')}</p>
                </div>
                {onRemove && <button onClick={() => onRemove(q)} aria-label={`Delete quiz ${q.title}`} className={ICON_BTN_DANGER + ' hover-reveal'}><i className="bi bi-trash3" /></button>}
            </div>
            <button onClick={() => onStart(q)} className={btn(best != null ? 'subtle' : 'primary', 'sm') + ' self-start'}>
                <i className={`bi ${best != null ? 'bi-arrow-repeat' : 'bi-play-fill'}`} />{best != null ? 'Retake' : 'Start quiz'}
            </button>
        </div>
    );
}

function QuizRunner({ quizId, onExit, exitLabel = 'Back' }) {
    const [quiz, setQuiz] = useState(null);
    const [answers, setAnswers] = useState({});
    const [result, setResult] = useState(null);
    const [submitting, setSubmitting] = useState(false);
    const [startedAt, setStartedAt] = useState(null);
    const [error, setError] = useState('');
    const mountedRef = useRef(true);

    const load = useCallback(() => {
        setQuiz(null); setResult(null); setAnswers({}); setError('');
        API.get('/quizzes/' + quizId + '/')
            .then(d => { if (mountedRef.current) { setQuiz(d); setStartedAt(Date.now()); } })
            .catch(e => { if (mountedRef.current) setError(e.message || 'Could not load the quiz.'); });
    }, [quizId]);
    useEffect(() => { mountedRef.current = true; load(); return () => { mountedRef.current = false; }; }, [load]);

    const questions = (quiz && quiz.questions) || [];
    const answered = questions.filter(q => answers[q.id] !== undefined).length;

    const submit = async () => {
        const missing = questions.length - answered;
        if (missing > 0) {
            const ok = await ui.confirm({ title: `Submit with ${plural(missing, 'unanswered question')}?`, body: 'Unanswered questions count as wrong.', confirmLabel: 'Submit anyway' });
            if (!ok) return;
        }
        setSubmitting(true);
        try {
            const elapsed = startedAt ? Math.round((Date.now() - startedAt) / 1000) : 0;
            const res = await API.post('/quizzes/' + quizId + '/submit/', { answers, time_taken_seconds: elapsed });
            if (mountedRef.current && res) { setResult(res); window.scrollTo({ top: 0, behavior: reducedMotion() ? 'auto' : 'smooth' }); }
        } catch (e) { ui.toast(e.message, 'error'); }
        finally { if (mountedRef.current) setSubmitting(false); }
    };

    const back = <button onClick={onExit} className="text-sm text-ink-muted hover:text-ink transition inline-flex items-center gap-2"><i className="bi bi-arrow-left" />{exitLabel}</button>;

    if (error) return <div className="space-y-4">{back}<EmptyState icon="bi-exclamation-circle" title="Couldn't open this quiz" desc={error} /></div>;
    if (!quiz) return <LoadingSkeleton />;

    if (result) {
        const a = result.attempt || result;
        const pct = Number(a.percentage != null ? a.percentage : 0);
        const tone = pct >= 80 ? 'emerald' : pct >= 50 ? 'accent' : 'rose';
        const verdict = pct >= 80 ? 'Excellent work' : pct >= 50 ? 'Good effort' : 'Keep practising';
        return (
            <div className="space-y-6">
                {back}
                <section className="glass rounded-3xl p-6 md:p-8 flex flex-col md:flex-row items-center gap-8" aria-labelledby="result-h">
                    <ProgressRing value={pct} size={148} stroke={12} tone={tone} label={`Score ${Math.round(pct)} percent`}>
                        <span className="font-display text-4xl font-semibold"><CountUp value={pct} suffix="%" /></span>
                    </ProgressRing>
                    <div className="text-center md:text-left">
                        <p className="font-mono text-xs uppercase tracking-widest text-ink-muted mb-1">{quiz.title}</p>
                        <h2 id="result-h" className="font-display text-3xl font-semibold mb-2">{verdict}</h2>
                        <p className="text-ink-muted">{a.correct_count} of {a.question_count} correct · {a.score} / {a.total_points} points</p>
                        {(result.incorrect_topics || []).length > 0 && <p className="text-sm text-ink-muted mt-2"><i className="bi bi-bookmark text-accent mr-1" />Revisit: {result.incorrect_topics.join(', ')}</p>}
                        <div className="flex gap-3 mt-5 justify-center md:justify-start">
                            <button onClick={load} className={btn('primary')}><i className="bi bi-arrow-repeat" />Retake</button>
                            <button onClick={onExit} className={btn('ghost')}>{exitLabel}</button>
                        </div>
                    </div>
                </section>
                <h3 className="font-display text-xl font-semibold">Review your answers</h3>
                <ol className="space-y-4 stagger">
                    {(result.results || []).map((r, i) => (
                        <li key={r.question_id} style={{ '--i': i }} className={`glass rounded-3xl p-5 border ${r.is_correct ? 'border-emerald/25' : 'border-rose/25'}`}>
                            <div className="flex items-start gap-3 mb-3">
                                <span className={`w-7 h-7 shrink-0 rounded-full flex items-center justify-center text-sm pop-in ${r.is_correct ? 'bg-emerald/15 text-emerald' : 'bg-rose/15 text-rose'}`}
                                      aria-label={r.is_correct ? 'Correct' : 'Incorrect'}><i className={`bi ${r.is_correct ? 'bi-check-lg' : 'bi-x-lg'}`} /></span>
                                <p className="font-medium">{r.question}</p>
                            </div>
                            <div className="space-y-2 sm:ml-10">
                                {(r.options || []).map((opt, oi) => {
                                    const isCorrect = oi === r.correct_index;
                                    const isChosen = r.chosen_index != null && Number(r.chosen_index) === oi;
                                    const cls = isCorrect ? 'bg-emerald/10 border-emerald/30 text-ink' : isChosen ? 'bg-rose/10 border-rose/30 text-ink shake' : 'border-transparent text-ink-muted';
                                    return (
                                        <div key={oi} className={`flex items-center gap-3 px-3 py-2 rounded-xl border text-sm ${cls}`}>
                                            <i className={`bi ${isCorrect ? 'bi-check-circle-fill text-emerald' : isChosen ? 'bi-x-circle-fill text-rose' : 'bi-circle opacity-30'}`} />
                                            <span className="flex-1">{opt}</span>
                                            {isChosen && <span className="text-[11px] text-ink-muted">Your answer</span>}
                                        </div>
                                    );
                                })}
                                {r.chosen_index == null && <p className="text-xs text-ink-muted">Not answered.</p>}
                            </div>
                            {r.explanation && <p className="sm:ml-10 mt-3 text-sm text-ink-muted"><i className="bi bi-lightbulb text-accent mr-1.5" />{r.explanation}</p>}
                            {r.source_citation && <p className="sm:ml-10 mt-1 text-xs text-ink-muted/80"><i className="bi bi-file-earmark-text mr-1" />{r.source_citation}</p>}
                        </li>
                    ))}
                </ol>
            </div>
        );
    }

    const progress = questions.length ? (answered / questions.length) * 100 : 0;
    return (
        <div className="space-y-6">
            {back}
            <header className="flex flex-col md:flex-row md:items-end justify-between gap-3">
                <div>
                    <p className={EYEBROW}>{[quiz.course_code, quiz.difficulty].filter(Boolean).join(' · ')}</p>
                    <h1 className="font-display text-3xl md:text-4xl font-semibold tracking-tight">{quiz.title}</h1>
                </div>
                <p className="text-sm text-ink-muted" aria-live="polite">{answered} of {plural(questions.length, 'question')} answered</p>
            </header>
            <AnimatedBar value={progress} />
            <div className="space-y-4 stagger">
                {questions.map((q, qi) => (
                    <fieldset key={q.id} style={{ '--i': qi }} className="glass rounded-3xl p-5 md:p-6">
                        <legend className="sr-only">Question {qi + 1}</legend>
                        <p className="font-medium mb-4"><span className="text-accent font-mono text-sm mr-2">{String(qi + 1).padStart(2, '0')}</span>{q.text}</p>
                        <div className="grid gap-2">
                            {(q.options || []).map((opt, oi) => {
                                const chosen = answers[q.id] === oi;
                                return (
                                    <label key={oi} className={`quiz-option flex items-center gap-3 p-3 rounded-xl cursor-pointer border transition ${chosen ? 'bg-accent/10 border-accent/40' : 'bg-white/5 border-transparent hover:bg-white/10'}`}>
                                        <input type="radio" name={'q-' + q.id} checked={chosen} onChange={() => setAnswers(a => ({ ...a, [q.id]: oi }))} className="sr-only" />
                                        <span className={`w-7 h-7 shrink-0 rounded-lg flex items-center justify-center text-xs font-semibold transition ${chosen ? 'bg-accent text-zinc-950 pop-in' : 'bg-white/10 text-ink-muted'}`}>{String.fromCharCode(65 + oi)}</span>
                                        <span className="text-sm">{opt}</span>
                                    </label>
                                );
                            })}
                        </div>
                    </fieldset>
                ))}
            </div>
            <button onClick={submit} disabled={submitting} className={btn('primary', 'lg') + ' w-full'}>{submitting ? 'Scoring…' : 'Submit answers'}</button>
        </div>
    );
}

function CourseDetailPage({ courseId }) {
    const isWide = useMediaQuery('(min-width: 1024px)');
    const [course, setCourse] = useState(null);
    const [docs, setDocs] = useState([]);
    const [quizzes, setQuizzes] = useState([]);
    const [loading, setLoading] = useState(true);
    const [tab, setTab] = useState('materials');
    const [activeQuizId, setActiveQuizId] = useState(null);
    const [generating, setGenerating] = useState(false);
    const [modal, setModal] = useState(null);
    const mountedRef = useRef(true);

    const loadQuizzes = useCallback(() => getAll('/quizzes/?course=' + courseId).then(q => { if (mountedRef.current) setQuizzes(q); }).catch(() => {}), [courseId]);

    useEffect(() => {
        mountedRef.current = true;
        setLoading(true);
        Promise.all([
            API.get('/courses/' + courseId + '/').catch(() => null),
            getAll('/documents/?course=' + courseId).catch(() => []),
            getAll('/quizzes/?course=' + courseId).catch(() => []),
        ]).then(([c, d, q]) => {
            if (!mountedRef.current) return;
            setCourse(c); setDocs(d); setQuizzes(q); setLoading(false);
        });
        return () => { mountedRef.current = false; };
    }, [courseId]);

    useDocPolling(docs, setDocs);
    useEffect(() => { if (isWide && tab === 'tutor') setTab('materials'); }, [isWide, tab]);

    const generateQuiz = async () => {
        if (!docs.some(d => d.status === 'ready')) { ui.toast('Add course material first. Quizzes are generated from it.', 'info'); setTab('materials'); return; }
        setGenerating(true);
        try {
            const quiz = await API.post('/generate/quiz/', { course: courseId, count: 5, difficulty: 'medium' });
            if (!mountedRef.current || !quiz) return;
            setQuizzes(prev => [quiz, ...prev]);
            setTab('quizzes');
            ui.toast(`"${quiz.title || 'New quiz'}" is ready.`, 'success');
        } catch (e) { if (mountedRef.current) ui.toast(e.message, 'error'); }
        finally { if (mountedRef.current) setGenerating(false); }
    };

    const removeDoc = async (d) => {
        const ok = await ui.confirm({ title: 'Remove this material?', body: `"${d.title}" will be deleted and the tutor will stop citing it.`, confirmLabel: 'Remove', danger: true });
        if (!ok) return;
        try { await API.delete('/documents/' + d.id + '/remove/'); setDocs(prev => prev.filter(x => x.id !== d.id)); ui.toast('Material removed.', 'success'); }
        catch (e) { ui.toast(e.message, 'error'); }
    };

    const removeQuiz = async (q) => {
        const ok = await ui.confirm({ title: 'Delete this quiz?', body: 'Its attempts and scores are deleted too.', confirmLabel: 'Delete', danger: true });
        if (!ok) return;
        try { await API.delete('/quizzes/' + q.id + '/'); setQuizzes(prev => prev.filter(x => x.id !== q.id)); ui.toast('Quiz deleted.', 'success'); }
        catch (e) { ui.toast(e.message, 'error'); }
    };

    if (loading) return <LoadingSkeleton />;
    if (!course) return <EmptyState icon="bi-journal-bookmark" title="Course not found" desc="It may have been deleted." action={<a href="#/courses" className={btn('primary')}>All courses</a>} />;
    if (activeQuizId) return <QuizRunner quizId={activeQuizId} exitLabel={`Back to ${course.code}`} onExit={() => { setActiveQuizId(null); setTab('quizzes'); loadQuizzes(); }} />;

    const meta = [course.description, course.semester, course.instructor].filter(Boolean).join(' · ');
    const tabs = [
        { id: 'materials', label: 'Materials', icon: 'bi-collection', count: docs.length },
        { id: 'quizzes', label: 'Quizzes', icon: 'bi-patch-question', count: quizzes.length },
    ].concat(isWide ? [] : [{ id: 'tutor', label: 'Tutor', icon: 'bi-stars' }]);
    const addItems = [
        { label: 'Upload a file', hint: 'PDF, DOCX, PPTX, TXT or Markdown', icon: 'bi-cloud-arrow-up', onSelect: () => setModal('upload') },
        { label: 'Clip a web page', hint: 'Save an article as course material', icon: 'bi-scissors', onSelect: () => setModal('clip') },
        { label: 'YouTube transcript', hint: 'Turn a lecture video into text', icon: 'bi-youtube', onSelect: () => setModal('youtube') },
    ];
    const handleAdded = (doc) => { if (doc) { setDocs(prev => [doc, ...prev]); setTab('materials'); ui.toast(`Added "${doc.title}". Processing…`, 'success'); } };

    return (
        <div className="space-y-6">
            <div>
                <a href="#/courses" className="text-sm text-ink-muted hover:text-ink transition inline-flex items-center gap-2 mb-4"><i className="bi bi-arrow-left" />Courses</a>
                <div className="flex flex-col md:flex-row md:items-end justify-between gap-4">
                    <div className="min-w-0">
                        <p className={EYEBROW}>{course.code}</p>
                        <h1 className={H1}>{course.title}</h1>
                        {meta && <p className="text-ink-muted mt-2">{meta}</p>}
                    </div>
                    <div className="flex flex-wrap gap-2 shrink-0">
                        <MenuButton label="Add material" icon="bi-plus-lg" items={addItems} />
                        <button onClick={generateQuiz} disabled={generating} className={btn('ai')}>
                            {generating ? <><span className="spinner" aria-hidden="true" />Generating…</> : <><i className="bi bi-stars" />Generate quiz</>}
                        </button>
                    </div>
                </div>
            </div>

            <div className="grid grid-cols-1 lg:grid-cols-[minmax(0,1fr)_380px] xl:grid-cols-[minmax(0,1fr)_420px] gap-6 items-start">
                <div className="min-w-0">
                    <Tabs tabs={tabs} value={tab} onChange={setTab} label="Course sections" />
                    <div key={tab} className="mt-5 fade-in" role="tabpanel">
                        {tab === 'materials' && (docs.length === 0 ? (
                            <EmptyState icon="bi-collection" title="No material yet" desc="Upload lecture notes or slides. The tutor and quiz generator work from them."
                                        action={<><button onClick={() => setModal('upload')} className={btn('primary')}><i className="bi bi-cloud-arrow-up" />Upload a file</button><button onClick={() => setModal('clip')} className={btn('ghost')}><i className="bi bi-scissors" />Clip a web page</button></>} />
                        ) : (
                            <div className="space-y-3 stagger">{docs.map((d, i) => <DocumentRow key={d.id} d={d} index={i} onRemove={removeDoc} />)}</div>
                        ))}
                        {tab === 'quizzes' && (quizzes.length === 0 ? (
                            <EmptyState icon="bi-patch-question" title="No quizzes yet" desc="Generate a quiz from this course's material and take it right here."
                                        action={<button onClick={generateQuiz} disabled={generating} className={btn('ai')}><i className="bi bi-stars" />Generate quiz</button>} />
                        ) : (
                            <div className="grid grid-cols-1 md:grid-cols-2 gap-4 stagger">
                                {quizzes.map((q, i) => <QuizCard key={q.id} q={q} index={i} onStart={x => setActiveQuizId(x.id)} onRemove={removeQuiz} />)}
                            </div>
                        ))}
                        {tab === 'tutor' && <CourseTutor courseId={courseId} courseCode={course.code} className="h-[70vh] min-h-[420px]" />}
                    </div>
                </div>
                {isWide && <CourseTutor courseId={courseId} courseCode={course.code} className="sticky top-24 h-[calc(100vh-8rem)] min-h-[480px]" />}
            </div>

            {modal === 'upload' && <DocumentUploadModal courses={[course]} onClose={() => setModal(null)} onUploaded={handleAdded} />}
            {modal === 'clip' && <ClipUrlModal courses={[course]} onClose={() => setModal(null)} onUploaded={handleAdded} />}
            {modal === 'youtube' && <YouTubeClipModal courses={[course]} onClose={() => setModal(null)} onUploaded={handleAdded} />}
        </div>
    );
}

function CoursesPage() {
    const [courses, setCourses] = useState([]);
    const [loading, setLoading] = useState(true);
    const [showCreate, setShowCreate] = useState(false);

    useEffect(() => {
        let alive = true;
        getAll('/courses/').then(d => { if (alive) { setCourses(d); setLoading(false); } }).catch(() => { if (alive) setLoading(false); });
        return () => { alive = false; };
    }, []);

    if (loading) return <LoadingSkeleton />;
    return (
        <div className="space-y-6">
            <header className="flex flex-col md:flex-row md:items-end justify-between gap-4">
                <div>
                    <p className={EYEBROW}>Courses</p>
                    <h1 className={H1}>Your courses</h1>
                    <p className="text-ink-muted mt-2">{plural(courses.length, 'course')}</p>
                </div>
                <button onClick={() => setShowCreate(true)} className={btn('primary')}><i className="bi bi-plus-lg" />New course</button>
            </header>
            {courses.length === 0 ? (
                <EmptyState icon="bi-journal-bookmark" title="No courses yet" desc="Create your first course, then add lecture material to it."
                            action={<button onClick={() => setShowCreate(true)} className={btn('primary')}><i className="bi bi-plus-lg" />Create a course</button>} />
            ) : (
                <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4 stagger">
                    {courses.map((c, i) => <CourseCard key={c.id} c={c} index={i} />)}
                </div>
            )}
            {showCreate && <CourseCreateModal onClose={() => setShowCreate(false)} onCreated={c => setCourses(prev => [c, ...prev])} />}
        </div>
    );
}

// ─── Adding material ──────────────────────────────────────────────────────────
function CourseSelect({ courses, value, onChange, id }) {
    if (courses.length === 1) return null;
    return (
        <div>
            <label className={LABEL} htmlFor={id}>Course</label>
            <select id={id} value={value} onChange={e => onChange(e.target.value)} className={FIELD} required>
                {courses.map(c => <option key={c.id} value={c.id}>{c.code} — {c.title}</option>)}
            </select>
        </div>
    );
}

function DocumentUploadModal({ courses, onClose, onUploaded }) {
    const [courseId, setCourseId] = useState(courses[0] ? courses[0].id : '');
    const [title, setTitle] = useState('');
    const [file, setFile] = useState(null);
    const [over, setOver] = useState(false);
    const [loading, setLoading] = useState(false);
    const [error, setError] = useState('');

    const submit = async (e) => {
        e.preventDefault();
        if (!file) { setError('Choose a file to upload.'); return; }
        setLoading(true); setError('');
        try {
            const fd = new FormData();
            fd.append('course', courseId);
            fd.append('file', file);
            if (title.trim()) fd.append('title', title.trim());
            const doc = await API.upload('/documents/upload/', fd);
            if (doc) { onUploaded(doc); onClose(); }
        } catch (err) { setError(err.message); }
        finally { setLoading(false); }
    };

    const pick = (f) => { if (f) { setFile(f); setError(''); } };
    return (
        <Modal title="Upload material" onClose={onClose} width="max-w-lg">
            {error && <div className="mb-4 px-4 py-3 rounded-xl bg-rose/10 border border-rose/20 text-rose text-sm" role="alert">{error}</div>}
            <form onSubmit={submit} className="space-y-4">
                <CourseSelect courses={courses} value={courseId} onChange={setCourseId} id="up-course" />
                <label onDragOver={e => { e.preventDefault(); setOver(true); }} onDragLeave={() => setOver(false)}
                       onDrop={e => { e.preventDefault(); setOver(false); pick(e.dataTransfer.files[0]); }}
                       className={`dropzone flex flex-col items-center justify-center text-center gap-2 p-8 rounded-2xl border-2 border-dashed cursor-pointer transition ${over ? 'border-accent bg-accent/5' : 'border-white/15 hover:border-white/30'}`}>
                    <input type="file" className="sr-only" accept=".pdf,.docx,.pptx,.txt,.md" onChange={e => pick(e.target.files[0])} />
                    <span className="w-12 h-12 rounded-2xl bg-accent/10 text-accent flex items-center justify-center"><i className={`bi ${file ? 'bi-file-earmark-check' : 'bi-cloud-arrow-up'} text-xl`} /></span>
                    {file ? (
                        <><span className="font-medium break-all">{file.name}</span><span className="text-xs text-ink-muted">{(file.size / 1024 / 1024).toFixed(2)} MB · click to change</span></>
                    ) : (
                        <><span className="font-medium">Drop a file or click to browse</span><span className="text-xs text-ink-muted">PDF, DOCX, PPTX, TXT or MD</span></>
                    )}
                </label>
                <div>
                    <label className={LABEL} htmlFor="up-title">Title (optional)</label>
                    <input id="up-title" value={title} onChange={e => setTitle(e.target.value)} className={FIELD} placeholder="Defaults to the file name" />
                </div>
                <div className="flex gap-3 pt-2">
                    <button type="button" onClick={onClose} className={btn('ghost') + ' flex-1'}>Cancel</button>
                    <button type="submit" disabled={loading || !file} className={btn('primary') + ' flex-1'}>{loading ? 'Uploading…' : 'Upload'}</button>
                </div>
            </form>
        </Modal>
    );
}

function UrlMaterialModal({ courses, onClose, onUploaded, title, endpoint, urlLabel, placeholder, help }) {
    const [courseId, setCourseId] = useState(courses[0] ? courses[0].id : '');
    const [url, setUrl] = useState('');
    const [docTitle, setDocTitle] = useState('');
    const [loading, setLoading] = useState(false);
    const [error, setError] = useState('');

    const submit = async (e) => {
        e.preventDefault();
        setLoading(true); setError('');
        try {
            const body = { course: courseId, url: url.trim() };
            if (docTitle.trim()) body.title = docTitle.trim();
            const doc = await API.post(endpoint, body);
            if (doc) { onUploaded(doc); onClose(); }
        } catch (err) { setError(err.message); }
        finally { setLoading(false); }
    };

    return (
        <Modal title={title} onClose={onClose} width="max-w-lg">
            {error && <div className="mb-4 px-4 py-3 rounded-xl bg-rose/10 border border-rose/20 text-rose text-sm" role="alert">{error}</div>}
            <form onSubmit={submit} className="space-y-4">
                <CourseSelect courses={courses} value={courseId} onChange={setCourseId} id="url-course" />
                <div>
                    <label className={LABEL} htmlFor="url-input">{urlLabel}</label>
                    <input id="url-input" type="url" autoFocus value={url} onChange={e => setUrl(e.target.value)} className={FIELD} placeholder={placeholder} required />
                    {help && <p className="text-xs text-ink-muted mt-2">{help}</p>}
                </div>
                {endpoint.includes('youtube') && (
                    <div>
                        <label className={LABEL} htmlFor="url-title">Title (optional)</label>
                        <input id="url-title" value={docTitle} onChange={e => setDocTitle(e.target.value)} className={FIELD} placeholder="e.g. Lecture 4 — Indexing" />
                    </div>
                )}
                <div className="flex gap-3 pt-2">
                    <button type="button" onClick={onClose} className={btn('ghost') + ' flex-1'}>Cancel</button>
                    <button type="submit" disabled={loading || !url.trim()} className={btn('primary') + ' flex-1'}>{loading ? 'Fetching…' : 'Add to course'}</button>
                </div>
            </form>
        </Modal>
    );
}

function ClipUrlModal(props) {
    return <UrlMaterialModal {...props} title="Clip a web page" endpoint="/documents/clip/" urlLabel="Page URL" placeholder="https://…"
                             help="The page's readable text is saved as a document. Private and local addresses are blocked." />;
}

function YouTubeClipModal(props) {
    return <UrlMaterialModal {...props} title="YouTube transcript" endpoint="/documents/youtube/" urlLabel="YouTube URL" placeholder="https://www.youtube.com/watch?v=…"
                             help="Works for videos with captions." />;
}

// ─── Library ───────────────────────────────────────────────────────────────────
function DocumentsPage({ initialModal }) {
    const [docs, setDocs] = useState([]);
    const [courses, setCourses] = useState([]);
    const [loading, setLoading] = useState(true);
    const [modal, setModal] = useState(initialModal || null);
    const [filter, setFilter] = useState('all');
    const [query, setQuery] = useState('');

    useEffect(() => {
        if (initialModal) window.history.replaceState(null, '', '#/documents');
        let alive = true;
        Promise.all([getAll('/documents/').catch(() => []), getAll('/courses/').catch(() => [])]).then(([d, c]) => {
            if (alive) { setDocs(d); setCourses(c); setLoading(false); }
        });
        return () => { alive = false; };
    }, []);

    useDocPolling(docs, setDocs);

    const removeDoc = async (d) => {
        const ok = await ui.confirm({ title: 'Remove this material?', body: `"${d.title}" will be deleted and the tutor will stop citing it.`, confirmLabel: 'Remove', danger: true });
        if (!ok) return;
        try { await API.delete('/documents/' + d.id + '/remove/'); setDocs(prev => prev.filter(x => x.id !== d.id)); ui.toast('Material removed.', 'success'); }
        catch (e) { ui.toast(e.message, 'error'); }
    };
    const handleAdded = (doc) => { if (doc) { setDocs(prev => [doc, ...prev]); ui.toast(`Added "${doc.title}". Processing…`, 'success'); } };

    if (loading) return <LoadingSkeleton />;
    const shown = docs.filter(d => (filter === 'all' || d.course === filter) && (!query || String(d.title).toLowerCase().includes(query.toLowerCase())));
    const noCourses = courses.length === 0;

    return (
        <div className="space-y-6">
            <header className="flex flex-col md:flex-row md:items-end justify-between gap-4">
                <div>
                    <p className={EYEBROW}>Library</p>
                    <h1 className={H1}>Your materials</h1>
                    <p className="text-ink-muted mt-2">{plural(docs.length, 'document')} across {plural(courses.length, 'course')}</p>
                </div>
                <div className="flex flex-wrap gap-2">
                    <button onClick={() => setModal('clip')} disabled={noCourses} className={btn('ghost')}><i className="bi bi-scissors" />Clip web page</button>
                    <button onClick={() => setModal('youtube')} disabled={noCourses} className={btn('ghost')}><i className="bi bi-youtube" />YouTube</button>
                    <button onClick={() => setModal('upload')} disabled={noCourses} className={btn('primary')}><i className="bi bi-cloud-arrow-up" />Upload</button>
                </div>
            </header>

            {noCourses ? (
                <EmptyState icon="bi-collection" title="Create a course first" desc="Material is organised by course." action={<a href="#/courses" className={btn('primary')}>Create a course</a>} />
            ) : (
                <>
                    <div className="flex flex-col sm:flex-row gap-3 sm:items-center">
                        <div className="relative sm:w-72">
                            <i className="bi bi-search absolute left-3.5 top-1/2 -translate-y-1/2 text-ink-muted text-sm" />
                            <input value={query} onChange={e => setQuery(e.target.value)} placeholder="Search materials" aria-label="Search materials"
                                   className="w-full pl-10 pr-3 py-2.5 rounded-xl bg-white/5 border border-white/10 text-sm focus:border-accent focus:outline-none" />
                        </div>
                        <FilterChips options={[{ id: 'all', label: 'All' }].concat(courses.map(c => ({ id: c.id, label: c.code })))} value={filter} onChange={setFilter} />
                    </div>
                    {shown.length === 0 ? (
                        <EmptyState icon="bi-file-earmark" title={docs.length ? 'No matches' : 'No documents yet'}
                                    desc={docs.length ? 'Try another search or course.' : 'Upload a PDF, DOCX or PPTX, or clip a web page.'}
                                    action={docs.length ? null : <button onClick={() => setModal('upload')} className={btn('primary')}><i className="bi bi-cloud-arrow-up" />Upload</button>} />
                    ) : (
                        <div className="space-y-3 stagger">{shown.map((d, i) => <DocumentRow key={d.id} d={d} index={i} showCourse onRemove={removeDoc} />)}</div>
                    )}
                </>
            )}

            {modal === 'upload' && <DocumentUploadModal courses={courses} onClose={() => setModal(null)} onUploaded={handleAdded} />}
            {modal === 'clip' && !noCourses && <ClipUrlModal courses={courses} onClose={() => setModal(null)} onUploaded={handleAdded} />}
            {modal === 'youtube' && <YouTubeClipModal courses={courses} onClose={() => setModal(null)} onUploaded={handleAdded} />}
        </div>
    );
}

function FilterChips({ options, value, onChange }) {
    return (
        <div className="flex flex-wrap gap-2" role="group" aria-label="Filter">
            {options.map(o => (
                <button key={o.id} onClick={() => onChange(o.id)} aria-pressed={value === o.id}
                        className={`px-3 py-1.5 rounded-full text-xs font-medium border transition ${value === o.id ? 'bg-accent/15 border-accent/40 text-accent' : 'bg-white/5 border-white/10 text-ink-muted hover:text-ink'}`}>
                    {o.label}
                </button>
            ))}
        </div>
    );
}

// ─── Quizzes ───────────────────────────────────────────────────────────────────
function QuizzesPage({ quizId }) {
    const [quizzes, setQuizzes] = useState([]);
    const [loading, setLoading] = useState(true);
    const [filter, setFilter] = useState('all');
    const [query, setQuery] = useState('');

    useEffect(() => {
        if (quizId) return undefined;
        let alive = true;
        getAll('/quizzes/').then(q => { if (alive) { setQuizzes(q); setLoading(false); } }).catch(() => { if (alive) setLoading(false); });
        return () => { alive = false; };
    }, [quizId]);

    if (quizId) return <QuizRunner quizId={quizId} exitLabel="All quizzes" onExit={() => { window.location.hash = '#/quizzes'; }} />;
    if (loading) return <LoadingSkeleton />;

    const removeQuiz = async (q) => {
        const ok = await ui.confirm({ title: 'Delete this quiz?', body: 'Its attempts and scores are deleted too.', confirmLabel: 'Delete', danger: true });
        if (!ok) return;
        try { await API.delete('/quizzes/' + q.id + '/'); setQuizzes(prev => prev.filter(x => x.id !== q.id)); ui.toast('Quiz deleted.', 'success'); }
        catch (e) { ui.toast(e.message, 'error'); }
    };

    const codes = Array.from(new Set(quizzes.map(q => q.course_code).filter(Boolean))).sort();
    const shown = quizzes.filter(q => (filter === 'all' || q.course_code === filter) && (!query || String(q.title).toLowerCase().includes(query.toLowerCase())));
    const groups = codes.filter(c => filter === 'all' || c === filter).map(code => ({ code, items: shown.filter(q => q.course_code === code) })).filter(g => g.items.length);
    const attempted = quizzes.filter(q => q.best_score != null);
    const avgBest = attempted.length ? attempted.reduce((s, q) => s + Number(q.best_score), 0) / attempted.length : 0;

    return (
        <div className="space-y-6">
            <header className="flex flex-col md:flex-row md:items-end justify-between gap-4">
                <div>
                    <p className={EYEBROW}>Quizzes</p>
                    <h1 className={H1}>Test yourself</h1>
                    <p className="text-ink-muted mt-2">{plural(quizzes.length, 'quiz', 'quizzes')} · {attempted.length} attempted{attempted.length ? ` · ${Math.round(avgBest)}% average best score` : ''}</p>
                </div>
                <a href="#/review" className={btn('ghost')}><i className="bi bi-layers" />Flashcard review</a>
            </header>
            {quizzes.length === 0 ? (
                <EmptyState icon="bi-patch-question" title="No quizzes yet" desc="Open a course and press Generate quiz. Quizzes are built from your material."
                            action={<a href="#/courses" className={btn('primary')}>Go to courses</a>} />
            ) : (
                <>
                    <div className="flex flex-col sm:flex-row gap-3 sm:items-center">
                        <div className="relative sm:w-72">
                            <i className="bi bi-search absolute left-3.5 top-1/2 -translate-y-1/2 text-ink-muted text-sm" />
                            <input value={query} onChange={e => setQuery(e.target.value)} placeholder="Search quizzes" aria-label="Search quizzes"
                                   className="w-full pl-10 pr-3 py-2.5 rounded-xl bg-white/5 border border-white/10 text-sm focus:border-accent focus:outline-none" />
                        </div>
                        <FilterChips options={[{ id: 'all', label: 'All courses' }].concat(codes.map(c => ({ id: c, label: c })))} value={filter} onChange={setFilter} />
                    </div>
                    {groups.length === 0 && <EmptyState icon="bi-search" title="No matches" desc="Try another search or course." />}
                    {groups.map(g => (
                        <section key={g.code} aria-labelledby={'qg-' + g.code}>
                            <h2 id={'qg-' + g.code} className="flex items-baseline gap-3 mb-3">
                                <span className="font-display text-xl font-semibold">{g.code}</span>
                                <span className="text-xs text-ink-muted">{plural(g.items.length, 'quiz', 'quizzes')}</span>
                            </h2>
                            <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4 stagger">
                                {g.items.map((q, i) => <QuizCard key={q.id} q={q} index={i} onRemove={removeQuiz} onStart={x => { window.location.hash = '#/quizzes/' + x.id; }} />)}
                            </div>
                        </section>
                    ))}
                </>
            )}
        </div>
    );
}

// ─── Flashcard review (spaced repetition) ─────────────────────────────────────
const RATINGS = [
    { quality: 1, label: 'Again', hint: 'Forgot', cls: 'bg-rose/10 text-rose border-rose/25 hover:bg-rose/20' },
    { quality: 3, label: 'Hard', hint: 'Struggled', cls: 'bg-accent/10 text-accent border-accent/25 hover:bg-accent/20' },
    { quality: 4, label: 'Good', hint: 'Recalled', cls: 'bg-emerald/10 text-emerald border-emerald/25 hover:bg-emerald/20' },
    { quality: 5, label: 'Easy', hint: 'Instant', cls: 'bg-violet/10 text-violet border-violet/25 hover:bg-violet/20' },
];

function DailyReviewPage() {
    const [decks, setDecks] = useState(null);
    const [run, setRun] = useState(null); // { cards, index, flipped, reviewed, again, busy }
    const [starting, setStarting] = useState(false);

    const loadDecks = () => getAll('/decks/').then(setDecks).catch(() => setDecks([]));
    useEffect(() => { loadDecks(); }, []);

    const start = async (list) => {
        setStarting(true);
        try {
            const due = list.filter(d => (d.due_count || 0) > 0);
            const batches = await Promise.all(due.map(d => API.get(`/decks/${d.id}/due/`)
                .then(cards => listOf(cards).map(c => ({ ...c, deckTitle: d.title, courseCode: d.course_code }))).catch(() => [])));
            const cards = [].concat(...batches).slice(0, 50);
            if (!cards.length) { ui.toast('No cards are due right now.', 'info'); return; }
            setRun({ cards, index: 0, flipped: false, reviewed: 0, again: 0, busy: false });
        } finally { setStarting(false); }
    };

    const rate = async (quality) => {
        if (!run || run.busy || !run.flipped) return;
        const card = run.cards[run.index];
        setRun(r => ({ ...r, busy: true }));
        try { await API.post(`/decks/${card.deck}/review/`, { card: card.id, quality }); }
        catch (e) { ui.toast(e.message, 'error'); setRun(r => ({ ...r, busy: false })); return; }
        setRun(r => ({ ...r, index: r.index + 1, flipped: false, busy: false, reviewed: r.reviewed + 1, again: r.again + (quality < 3 ? 1 : 0) }));
    };

    useEffect(() => {
        if (!run || run.index >= run.cards.length) return undefined;
        const onKey = (e) => {
            if (e.target && /INPUT|TEXTAREA|SELECT/.test(e.target.tagName)) return;
            if ((e.key === ' ' || e.key === 'Enter') && !run.flipped) { e.preventDefault(); setRun(r => ({ ...r, flipped: true })); }
            const idx = ['1', '2', '3', '4'].indexOf(e.key);
            if (idx >= 0 && run.flipped) rate(RATINGS[idx].quality);
        };
        window.addEventListener('keydown', onKey);
        return () => window.removeEventListener('keydown', onKey);
    }, [run]);

    if (!decks) return <LoadingSkeleton />;

    if (run && run.index >= run.cards.length) {
        return (
            <div className="max-w-xl mx-auto glass rounded-3xl p-10 text-center flex flex-col items-center">
                <ProgressRing value={100} size={120} stroke={10} tone="emerald" label="Session complete">
                    <i className="bi bi-check-lg text-4xl text-emerald pop-in" />
                </ProgressRing>
                <h1 className="font-display text-3xl font-semibold mt-6">Session complete</h1>
                <p className="text-ink-muted mt-2">You reviewed <span className="text-ink font-semibold"><CountUp value={run.reviewed} /></span> {run.reviewed === 1 ? 'card' : 'cards'}{run.again ? `, ${run.again} to see again soon` : ''}.</p>
                <div className="flex gap-3 mt-6">
                    <a href="#/" className={btn('ghost')}>Dashboard</a>
                    <button onClick={() => { setRun(null); loadDecks(); }} className={btn('primary')}>Back to decks</button>
                </div>
            </div>
        );
    }

    if (run) {
        const card = run.cards[run.index];
        return (
            <div className="max-w-2xl mx-auto space-y-5">
                <div className="flex items-center justify-between gap-4">
                    <button onClick={() => { setRun(null); loadDecks(); }} className="text-sm text-ink-muted hover:text-ink inline-flex items-center gap-2"><i className="bi bi-x-lg" />End session</button>
                    <span className="text-sm text-ink-muted tabular-nums" aria-live="polite">{run.index + 1} / {run.cards.length}</span>
                </div>
                <AnimatedBar value={(run.index / run.cards.length) * 100} tone="violet" />
                <div className="flip-scene">
                    <div className={`flip-card ${run.flipped ? 'is-flipped' : ''}`}>
                        <button type="button" onClick={() => setRun(r => ({ ...r, flipped: true }))} aria-label="Reveal the answer" tabIndex={run.flipped ? -1 : 0}
                                className="flip-face rounded-3xl p-8 flex flex-col text-left">
                            <span className="text-xs font-mono uppercase tracking-widest text-accent">{[card.courseCode, card.topic].filter(Boolean).join(' · ')}</span>
                            <span className="flex-1 flex items-center justify-center text-center font-display text-2xl md:text-3xl font-semibold leading-snug py-6">{card.front}</span>
                            <span className="text-xs text-ink-muted text-center">Tap or press Space to reveal</span>
                        </button>
                        <div className="flip-face flip-back rounded-3xl p-8 flex flex-col" aria-hidden={!run.flipped}>
                            <span className="text-xs font-mono uppercase tracking-widest text-emerald">Answer</span>
                            <div className="flex-1 flex items-center justify-center text-center text-lg md:text-xl leading-relaxed py-6">{card.back}</div>
                            {(card.source_citation || card.source_page) && <span className="text-xs text-ink-muted text-center"><i className="bi bi-file-earmark-text mr-1" />{card.source_citation || `Page ${card.source_page}`}</span>}
                        </div>
                    </div>
                </div>
                {run.flipped ? (
                    <div className="grid grid-cols-4 gap-2 fade-in" role="group" aria-label="How well did you remember?">
                        {RATINGS.map((r, i) => (
                            <button key={r.label} onClick={() => rate(r.quality)} disabled={run.busy} className={`rounded-2xl border py-3 transition disabled:opacity-50 ${r.cls}`}>
                                <span className="block font-semibold text-sm">{r.label}</span>
                                <span className="block text-[11px] opacity-80">{r.hint} · {i + 1}</span>
                            </button>
                        ))}
                    </div>
                ) : (
                    <button onClick={() => setRun(r => ({ ...r, flipped: true }))} className={btn('primary', 'lg') + ' w-full'}>Show answer</button>
                )}
            </div>
        );
    }

    const totalDue = decks.reduce((s, d) => s + (d.due_count || 0), 0);
    const withDue = decks.filter(d => (d.due_count || 0) > 0);
    return (
        <div className="space-y-6">
            <header className="flex flex-col md:flex-row md:items-end justify-between gap-4">
                <div>
                    <p className="text-violet font-mono text-xs uppercase tracking-widest mb-2">Spaced repetition</p>
                    <h1 className={H1}>Flashcard review</h1>
                    <p className="text-ink-muted mt-2">{totalDue ? `${plural(totalDue, 'card')} due across ${plural(withDue.length, 'deck')}` : 'Nothing due. Come back tomorrow.'}</p>
                </div>
                <button onClick={() => start(decks)} disabled={!totalDue || starting} className={btn('primary')}>
                    {starting ? <span className="spinner" aria-hidden="true" /> : <i className="bi bi-play-fill" />}Review all due
                </button>
            </header>
            {decks.length === 0 ? (
                <EmptyState icon="bi-layers" title="No flashcard decks" desc="Decks are generated from your course material." action={<a href="#/courses" className={btn('primary')}>Go to courses</a>} />
            ) : (
                <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4 stagger">
                    {decks.map((d, i) => {
                        const due = d.due_count || 0;
                        const total = d.card_count || 0;
                        return (
                            <div key={d.id} style={{ '--i': i }} className="glass rounded-3xl p-5 flex flex-col gap-4">
                                <div>
                                    <p className="font-mono text-xs text-accent">{d.course_code}</p>
                                    <h3 className="font-display text-lg font-semibold leading-snug">{d.title}</h3>
                                </div>
                                <div>
                                    <div className="flex justify-between text-xs text-ink-muted mb-1.5"><span>{due} due</span><span>{plural(total, 'card')}</span></div>
                                    <AnimatedBar value={total ? (due / total) * 100 : 0} tone="violet" />
                                </div>
                                <button onClick={() => start([d])} disabled={!due || starting} className={btn(due ? 'primary' : 'subtle', 'sm') + ' self-start'}>{due ? 'Review' : 'Up to date'}</button>
                            </div>
                        );
                    })}
                </div>
            )}
        </div>
    );
}


// ─── Planner forms ─────────────────────────────────────────────────────────────
function DueFields({ value, onChange, required, idPrefix }) {
    const date = value ? value.split('T')[0] : '';
    const time = value && value.includes('T') ? value.split('T')[1] : '';
    return (
        <div className="grid grid-cols-2 gap-3">
            <div>
                <label className={LABEL} htmlFor={idPrefix + '-date'}>Due date</label>
                <input id={idPrefix + '-date'} type="date" value={date} required={required} className={FIELD}
                       onChange={e => onChange(e.target.value ? e.target.value + 'T' + (time || '23:59') : '')} />
            </div>
            <div>
                <label className={LABEL} htmlFor={idPrefix + '-time'}>Time</label>
                <input id={idPrefix + '-time'} type="time" value={time} disabled={!date} className={FIELD}
                       onChange={e => onChange(date + 'T' + (e.target.value || '23:59'))} />
            </div>
        </div>
    );
}

function DeadlineForm({ courses, onCreated, onCancel }) {
    const [form, setForm] = useState({ title: '', kind: 'exam', due_at: '', notes: '', course: '' });
    const [loading, setLoading] = useState(false);
    const [error, setError] = useState('');
    const set = (k, v) => setForm(f => ({ ...f, [k]: v }));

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
            {error && <div className="px-4 py-3 rounded-xl bg-rose/10 border border-rose/20 text-rose text-sm" role="alert">{error}</div>}
            <div><label className={LABEL} htmlFor="dl-title">Title</label><input id="dl-title" autoFocus value={form.title} onChange={e => set('title', e.target.value)} className={FIELD} placeholder="e.g. Midterm exam" required /></div>
            <div>
                <span className={LABEL}>Type</span>
                <div className="flex flex-wrap gap-2" role="radiogroup" aria-label="Deadline type">
                    {['exam', 'quiz', 'assignment', 'project', 'other'].map(k => (
                        <button key={k} type="button" role="radio" aria-checked={form.kind === k} onClick={() => set('kind', k)}
                                className={`px-3 py-1.5 rounded-full text-xs font-medium border capitalize transition inline-flex items-center gap-1.5 ${form.kind === k ? 'bg-accent/15 border-accent/40 text-accent' : 'bg-white/5 border-white/10 text-ink-muted hover:text-ink'}`}>
                            <i className={`bi ${KIND_ICON[k]}`} />{k}
                        </button>
                    ))}
                </div>
            </div>
            <DueFields value={form.due_at} onChange={v => set('due_at', v)} required idPrefix="dl" />
            <div>
                <label className={LABEL} htmlFor="dl-course">Course</label>
                <select id="dl-course" value={form.course} onChange={e => set('course', e.target.value)} className={FIELD}>
                    <option value="">No course</option>
                    {courses.map(c => <option key={c.id} value={c.id}>{c.code} — {c.title}</option>)}
                </select>
            </div>
            <div className="flex gap-3 pt-2">
                <button type="button" onClick={onCancel} className={btn('ghost') + ' flex-1'}>Cancel</button>
                <button type="submit" disabled={loading} className={btn('primary') + ' flex-1'}>{loading ? 'Adding…' : 'Add deadline'}</button>
            </div>
        </form>
    );
}

function AssignmentForm({ courses, onCreated, onCancel }) {
    const [form, setForm] = useState({ title: '', description: '', status: 'todo', due_at: '', course: courses[0] ? courses[0].id : '' });
    const [loading, setLoading] = useState(false);
    const [error, setError] = useState('');
    const set = (k, v) => setForm(f => ({ ...f, [k]: v }));

    const submit = async (e) => {
        e.preventDefault();
        setLoading(true); setError('');
        try {
            const a = await API.post('/assignments/', { ...form, due_at: form.due_at || null });
            if (a) onCreated(a);
        } catch (err) { setError(err.message); }
        finally { setLoading(false); }
    };

    if (!courses.length) {
        return (
            <div className="text-center py-4">
                <p className="text-ink-muted mb-4">Assignments belong to a course. Create one first.</p>
                <a href="#/courses" className={btn('primary')}>Create a course</a>
            </div>
        );
    }
    return (
        <form onSubmit={submit} className="space-y-4">
            {error && <div className="px-4 py-3 rounded-xl bg-rose/10 border border-rose/20 text-rose text-sm" role="alert">{error}</div>}
            <div><label className={LABEL} htmlFor="as-title">Title</label><input id="as-title" autoFocus value={form.title} onChange={e => set('title', e.target.value)} className={FIELD} placeholder="e.g. Lab report 3" required /></div>
            <div>
                <label className={LABEL} htmlFor="as-course">Course</label>
                <select id="as-course" value={form.course} onChange={e => set('course', e.target.value)} className={FIELD} required>
                    {courses.map(c => <option key={c.id} value={c.id}>{c.code} — {c.title}</option>)}
                </select>
            </div>
            <DueFields value={form.due_at} onChange={v => set('due_at', v)} idPrefix="as" />
            <div className="flex gap-3 pt-2">
                <button type="button" onClick={onCancel} className={btn('ghost') + ' flex-1'}>Cancel</button>
                <button type="submit" disabled={loading} className={btn('primary') + ' flex-1'}>{loading ? 'Adding…' : 'Add assignment'}</button>
            </div>
        </form>
    );
}

// ─── Notes ─────────────────────────────────────────────────────────────────────
function NoteEditorPage({ noteId }) {
    const isNew = !noteId || noteId === 'new';
    const [courses, setCourses] = useState([]);
    const [note, setNote] = useState({ title: '', body: '', course: '' });
    const [loading, setLoading] = useState(true);
    const [saving, setSaving] = useState(false);
    const [dirty, setDirty] = useState(false);

    useEffect(() => {
        let alive = true;
        Promise.all([getAll('/courses/').catch(() => []), isNew ? Promise.resolve(null) : API.get('/notes/' + noteId + '/').catch(() => null)]).then(([c, n]) => {
            if (!alive) return;
            setCourses(c);
            if (n) setNote({ title: n.title || '', body: n.body || '', course: n.course });
            else if (isNew) setNote(prev => ({ ...prev, course: c[0] ? c[0].id : '' }));
            else setNote(null);
            setLoading(false);
        });
        return () => { alive = false; };
    }, [noteId]);

    const set = (k, v) => { setNote(n => ({ ...n, [k]: v })); setDirty(true); };

    const save = async (e) => {
        if (e) e.preventDefault();
        if (!note.title.trim()) { ui.toast('Give the note a title.', 'error'); return; }
        setSaving(true);
        try {
            const body = { title: note.title.trim(), body: note.body, course: note.course, kind: 'note' };
            const saved = isNew ? await API.post('/notes/', body) : await API.patch('/notes/' + noteId + '/', body);
            setDirty(false);
            ui.toast('Note saved.', 'success');
            if (isNew && saved) window.location.hash = '#/notes/' + saved.id;
        } catch (err) { ui.toast(err.message, 'error'); }
        finally { setSaving(false); }
    };

    const remove = async () => {
        const ok = await ui.confirm({ title: 'Delete this note?', body: 'This cannot be undone.', confirmLabel: 'Delete', danger: true });
        if (!ok) return;
        try { await API.delete('/notes/' + noteId + '/'); ui.toast('Note deleted.', 'success'); window.location.hash = '#/planner'; }
        catch (err) { ui.toast(err.message, 'error'); }
    };

    useEffect(() => {
        const onKey = (e) => { if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 's') { e.preventDefault(); save(); } };
        window.addEventListener('keydown', onKey);
        return () => window.removeEventListener('keydown', onKey);
    });

    if (loading) return <LoadingSkeleton />;
    if (!note) return <EmptyState icon="bi-journal-x" title="Note not found" desc="It may have been deleted." action={<a href="#/planner" className={btn('primary')}>Back to planner</a>} />;
    if (!courses.length) return <EmptyState icon="bi-journal-plus" title="Create a course first" desc="Notes are filed under a course." action={<a href="#/courses" className={btn('primary')}>Create a course</a>} />;

    const words = note.body.trim() ? note.body.trim().split(/\s+/).length : 0;
    return (
        <form onSubmit={save} className="max-w-3xl mx-auto space-y-5">
            <div className="flex items-center justify-between gap-3">
                <a href="#/planner" className="text-sm text-ink-muted hover:text-ink inline-flex items-center gap-2"><i className="bi bi-arrow-left" />Planner</a>
                <div className="flex items-center gap-2">
                    <span className="text-xs text-ink-muted hidden sm:inline">{dirty ? 'Unsaved changes' : (isNew ? '' : 'Saved')}</span>
                    {!isNew && <button type="button" onClick={remove} aria-label="Delete note" className={ICON_BTN_DANGER}><i className="bi bi-trash3" /></button>}
                    <button type="submit" disabled={saving} className={btn('primary')}>{saving ? 'Saving…' : 'Save'}</button>
                </div>
            </div>
            <div className="glass rounded-3xl p-6 md:p-8 space-y-4">
                <div className="flex flex-wrap items-center gap-3">
                    <label htmlFor="note-course" className="sr-only">Course</label>
                    <select id="note-course" value={note.course} onChange={e => set('course', e.target.value)}
                            className="px-3 py-1.5 rounded-full bg-accent/10 border border-accent/30 text-accent text-xs font-mono focus:outline-none">
                        {courses.map(c => <option key={c.id} value={c.id}>{c.code}</option>)}
                    </select>
                    <span className="text-xs text-ink-muted">{plural(words, 'word')}</span>
                </div>
                <input value={note.title} onChange={e => set('title', e.target.value)} placeholder="Untitled note" aria-label="Note title" autoFocus={isNew}
                       className="w-full bg-transparent font-display text-3xl md:text-4xl font-semibold tracking-tight placeholder-ink-muted/40 focus:outline-none" />
                <textarea value={note.body} onChange={e => set('body', e.target.value)} placeholder="Start writing…  (Ctrl+S saves)" aria-label="Note body"
                          className="w-full min-h-[50vh] bg-transparent text-ink leading-relaxed resize-y placeholder-ink-muted/40 focus:outline-none" />
            </div>
        </form>
    );
}

// ─── Analytics ─────────────────────────────────────────────────────────────────
function ActivityCalendar({ days }) {
    if (!days.length) return <p className="text-sm text-ink-muted">No activity recorded yet.</p>;
    const max = Math.max(1, ...days.map(d => d.count || 0));
    const level = (n) => (!n ? 0 : Math.min(4, Math.ceil((n / max) * 4)));
    const first = new Date(days[0].date + 'T00:00:00');
    const lead = (first.getDay() + 6) % 7; // Monday-first rows
    const cells = Array(lead).fill(null).concat(days);
    const active = days.filter(d => d.count > 0).length;
    const total = days.reduce((s, d) => s + (d.count || 0), 0);
    const best = days.reduce((b, d) => (d.count > (b ? b.count : 0) ? d : b), null);
    return (
        <div>
            <div className="flex gap-3 overflow-x-auto pb-1">
                <div className="cal-labels text-[10px] text-ink-muted" aria-hidden="true">
                    {['Mon', '', 'Wed', '', 'Fri', '', 'Sun'].map((d, i) => <span key={i}>{d}</span>)}
                </div>
                <div className="cal-grid" role="img" aria-label={`${active} active days in the last ${days.length} days`}>
                    {cells.map((d, i) => d ? (
                        <span key={i} className={`cal-cell cal-${level(d.count)}`} title={`${fmtDate(d.date, { weekday: 'short', month: 'short', day: 'numeric' })}: ${plural(d.count || 0, 'activity', 'activities')}`} />
                    ) : <span key={i} />)}
                </div>
            </div>
            <div className="flex flex-wrap items-center justify-between gap-3 mt-4 text-xs text-ink-muted">
                <span>{plural(active, 'active day')} · {plural(total, 'activity', 'activities')}{best ? ` · busiest ${fmtDate(best.date)}` : ''}</span>
                <span className="inline-flex items-center gap-1.5">Less{[0, 1, 2, 3, 4].map(l => <span key={l} className={`cal-cell cal-${l}`} />)}More</span>
            </div>
        </div>
    );
}

function StudyMix({ study }) {
    const quiz = Math.round((study.quiz_seconds || 0) / 60);
    const reading = Math.round((study.reading_seconds || 0) / 60);
    const total = quiz + reading;
    const quizPct = total ? (quiz / total) * 100 : 0;
    return (
        <section className="glass rounded-3xl p-5 md:p-6" aria-labelledby="mix-h">
            <h2 id="mix-h" className="font-display text-xl font-semibold mb-4">Study mix</h2>
            {total === 0 ? <p className="text-sm text-ink-muted">No study time recorded yet.</p> : (
                <div className="flex items-center gap-6">
                    <ProgressRing value={quizPct} size={120} stroke={12} tone="accent" label={`${Math.round(quizPct)} percent of study time spent on quizzes`}>
                        <div className="text-center"><p className="font-display text-2xl font-semibold"><CountUp value={total} suffix="m" /></p><p className="text-[10px] uppercase tracking-widest text-ink-muted">total</p></div>
                    </ProgressRing>
                    <ul className="space-y-3 text-sm">
                        <li className="flex items-center gap-2"><span className="w-2.5 h-2.5 rounded-full bg-accent" /><span className="text-ink-muted">Quizzes</span><span className="font-semibold ml-auto pl-4">{quiz} min</span></li>
                        <li className="flex items-center gap-2"><span className="w-2.5 h-2.5 rounded-full bg-white/20" /><span className="text-ink-muted">Reading</span><span className="font-semibold ml-auto pl-4">{reading} min</span></li>
                        <li className="text-xs text-ink-muted pt-1">Reading time is estimated from the words in your material.</li>
                    </ul>
                </div>
            )}
        </section>
    );
}

function AnalyticsPage() {
    const [data, setData] = useState(null);
    const [loading, setLoading] = useState(true);
    useEffect(() => {
        let alive = true;
        API.get('/dashboard/analytics/').then(d => { if (alive) { setData(d); setLoading(false); } }).catch(() => { if (alive) setLoading(false); });
        return () => { alive = false; };
    }, []);
    if (loading) return <LoadingSkeleton />;
    if (!data) return <EmptyState icon="bi-graph-up" title="Couldn't load analytics" desc="Try again in a moment." action={<button onClick={() => window.location.reload()} className={btn('primary')}>Reload</button>} />;

    const courses = data.courses || [];
    const activity = data.streak_calendar || [];
    const study = data.study_time || {};
    const docs = (data.document_counts && data.document_counts.total) || data.total_documents || 0;
    const attempted = courses.filter(c => (c.attempt_count || 0) > 0);
    const overall = attempted.length ? attempted.reduce((s, c) => s + (c.average_score || 0) * c.attempt_count, 0) / attempted.reduce((s, c) => s + c.attempt_count, 0) : 0;
    const maxMins = Math.max(1, ...courses.map(c => c.study_time_minutes || 0));
    const toneFor = (v) => (v >= 80 ? 'emerald' : v >= 50 ? 'accent' : 'rose');
    const weakest = attempted.slice().sort((a, b) => a.average_score - b.average_score)[0];

    return (
        <div className="space-y-6">
            <header>
                <p className={EYEBROW}>Analytics</p>
                <h1 className={H1}>How you're doing</h1>
                {weakest && weakest.average_score < 60 && (
                    <p className="text-ink-muted mt-2">Focus area: <a href={`#/courses/${weakest.course_id}`} className="text-accent hover:underline">{weakest.course_code}</a> averages {Math.round(weakest.average_score)}%.</p>
                )}
            </header>

            <div className="grid grid-cols-2 lg:grid-cols-4 gap-4 stagger">
                {[
                    ['bi-bullseye', 'bg-accent/10 text-accent', overall, '%', 'Average score'],
                    ['bi-clock-history', 'bg-violet/10 text-violet', study.total_minutes || 0, 'm', 'Study time'],
                    ['bi-fire', 'bg-accent/10 text-accent', data.streak_days || 0, '', 'Day streak'],
                    ['bi-file-earmark-text', 'bg-emerald/10 text-emerald', docs, '', 'Documents'],
                ].map(([icon, toneCls, v, suffix, label], i) => (
                    <div key={label} style={{ '--i': i }} className="glass rounded-3xl p-5">
                        <span className={`w-9 h-9 rounded-xl flex items-center justify-center mb-3 ${toneCls}`}><i className={`bi ${icon}`} /></span>
                        <p className="font-display text-3xl md:text-4xl font-semibold"><CountUp value={v} suffix={suffix} /></p>
                        <p className="text-xs text-ink-muted mt-1">{label}</p>
                    </div>
                ))}
            </div>

            <div className="grid grid-cols-1 lg:grid-cols-[minmax(0,1.4fr)_minmax(0,1fr)] gap-4">
                <section className="glass rounded-3xl p-5 md:p-6" aria-labelledby="act-h">
                    <h2 id="act-h" className="font-display text-xl font-semibold mb-4">Activity · last {activity.length || 30} days</h2>
                    <ActivityCalendar days={activity} />
                </section>
                <StudyMix study={study} />
            </div>

            <section className="glass rounded-3xl p-5 md:p-6" aria-labelledby="course-h">
                <h2 id="course-h" className="font-display text-xl font-semibold mb-5">By course</h2>
                {courses.length === 0 ? <p className="text-sm text-ink-muted">No courses yet.</p> : (
                    <div className="space-y-5">
                        {courses.map(c => {
                            const score = c.attempt_count ? (c.average_score || 0) : null;
                            return (
                                <a key={c.course_id} href={`#/courses/${c.course_id}`} className="grid grid-cols-1 md:grid-cols-[180px_minmax(0,1fr)_minmax(0,1fr)] gap-3 md:gap-6 items-center rounded-2xl -mx-2 px-2 py-2 hover:bg-white/5 transition">
                                    <div className="min-w-0">
                                        <p className="font-mono text-xs text-accent">{c.course_code}</p>
                                        <p className="text-sm font-medium truncate">{c.title}</p>
                                        <p className="text-[11px] text-ink-muted">{plural(c.document_count || 0, 'doc')} · {plural(c.quiz_count || 0, 'quiz', 'quizzes')}</p>
                                    </div>
                                    <div>
                                        <div className="flex justify-between text-xs mb-1.5"><span className="text-ink-muted">Mastery</span><span className="font-semibold">{score == null ? 'No attempts' : Math.round(score) + '%'}</span></div>
                                        <AnimatedBar value={score || 0} tone={score == null ? 'accent' : toneFor(score)} />
                                    </div>
                                    <div>
                                        <div className="flex justify-between text-xs mb-1.5"><span className="text-ink-muted">Study time</span><span className="font-semibold">{Math.round(c.study_time_minutes || 0)} min</span></div>
                                        <AnimatedBar value={((c.study_time_minutes || 0) / maxMins) * 100} tone="violet" />
                                    </div>
                                </a>
                            );
                        })}
                    </div>
                )}
            </section>
        </div>
    );
}

// ─── Knowledge map ─────────────────────────────────────────────────────────────
function KnowledgeMapPage() {
    const [data, setData] = useState(null);
    const [loading, setLoading] = useState(true);
    useEffect(() => {
        let alive = true;
        API.get('/dashboard/knowledge-map/').then(d => { if (alive) { setData(d); setLoading(false); } }).catch(() => { if (alive) setLoading(false); });
        return () => { alive = false; };
    }, []);
    if (loading) return <LoadingSkeleton />;
    if (!data) return <EmptyState icon="bi-diagram-3" title="Couldn't load the knowledge map" />;

    const nodes = data.nodes || [];
    const groups = [
        { key: 'course', label: 'Courses', icon: 'bi-journal-bookmark', cls: 'bg-accent/10 text-accent' },
        { key: 'topic', label: 'Topics', icon: 'bi-lightbulb', cls: 'bg-violet/10 text-violet' },
        { key: 'document', label: 'Documents', icon: 'bi-file-earmark-text', cls: 'bg-emerald/10 text-emerald' },
    ];
    return (
        <div className="space-y-6">
            <header>
                <p className={EYEBROW}>Knowledge map</p>
                <h1 className={H1}>What you're learning</h1>
                <p className="text-ink-muted mt-2">{plural((data.links || []).length, 'connection')} between your courses, topics and documents.</p>
            </header>
            {nodes.length === 0 ? <EmptyState icon="bi-diagram-3" title="Nothing mapped yet" desc="Upload material to a course and topics appear here." /> : (
                <div className="grid grid-cols-1 md:grid-cols-3 gap-4 stagger">
                    {groups.map((g, gi) => {
                        const items = nodes.filter(n => n.group === g.key);
                        return (
                            <section key={g.key} style={{ '--i': gi }} className="glass rounded-3xl p-5">
                                <h2 className="font-display text-lg font-semibold mb-4 flex items-center gap-2"><i className={`bi ${g.icon}`} />{g.label}<span className="text-xs text-ink-muted font-sans font-normal">{items.length}</span></h2>
                                <div className="flex flex-wrap gap-2">
                                    {items.map(n => <span key={n.id} className={`px-3 py-1.5 rounded-xl text-sm max-w-full truncate ${g.cls}`}>{n.label}</span>)}
                                    {items.length === 0 && <p className="text-sm text-ink-muted">None yet.</p>}
                                </div>
                            </section>
                        );
                    })}
                </div>
            )}
        </div>
    );
}

// ─── Error boundary ────────────────────────────────────────────────────────────
class ErrorBoundary extends React.Component {
    constructor(props) { super(props); this.state = { hasError: false, error: null }; }
    static getDerivedStateFromError(error) { return { hasError: true, error }; }
    componentDidCatch(error, info) { console.error('ErrorBoundary:', error, info); }
    render() {
        if (this.state.hasError) {
            return (
                <div className="min-h-[60vh] flex items-center justify-center px-4">
                    <div className="glass rounded-3xl p-8 text-center max-w-md">
                        <span className="w-14 h-14 rounded-2xl bg-rose/15 text-rose flex items-center justify-center mx-auto mb-4"><i className="bi bi-exclamation-triangle text-2xl" /></span>
                        <h2 className="font-display text-2xl font-semibold mb-2">This page hit a problem</h2>
                        <p className="text-ink-muted text-sm mb-6">{(this.state.error && this.state.error.message) || 'An unexpected error occurred.'}</p>
                        <div className="flex gap-3 justify-center">
                            <a href="#/" onClick={() => this.setState({ hasError: false, error: null })} className={btn('ghost')}>Dashboard</a>
                            <button onClick={() => window.location.reload()} className={btn('primary')}>Reload</button>
                        </div>
                    </div>
                </div>
            );
        }
        return this.props.children;
    }
}

// ─── Profile ───────────────────────────────────────────────────────────────────
const AVATAR_MAX_MB = 5;

function ProfilePage({ user, onUpdated }) {
    const [form, setForm] = useState({
        full_name: (user && user.full_name) || '',
        email: (user && user.email) || '',
        institution: (user && user.institution) || '',
        preferred_language: (user && user.preferred_language) || 'en',
    });
    const [avatarFile, setAvatarFile] = useState(null);
    const [avatarPreview, setAvatarPreview] = useState((user && user.avatar) || null);
    const [saving, setSaving] = useState(false);
    const [error, setError] = useState('');
    const set = (k, v) => setForm(f => ({ ...f, [k]: v }));

    const pickAvatar = (e) => {
        const file = e.target.files && e.target.files[0];
        if (!file) return;
        if (!/^image\/(png|jpe?g|gif|webp)$/.test(file.type)) { ui.toast('Use a PNG, JPG, GIF or WebP image.', 'error'); return; }
        if (file.size > AVATAR_MAX_MB * 1024 * 1024) { ui.toast(`Images must be under ${AVATAR_MAX_MB} MB.`, 'error'); return; }
        setAvatarFile(file);
        const reader = new FileReader();
        reader.onload = (ev) => setAvatarPreview(ev.target.result);
        reader.readAsDataURL(file);
    };

    const submit = async (e) => {
        e.preventDefault();
        setSaving(true); setError('');
        try {
            const fd = new FormData();
            Object.entries(form).forEach(([k, v]) => fd.append(k, v));
            if (avatarFile) fd.append('avatar', avatarFile);
            const updated = await API.patchForm('/auth/profile/', fd);
            if (updated) {
                const fresh = await API.get('/auth/profile/').catch(() => null);
                if (fresh && onUpdated) onUpdated(fresh);
                setAvatarFile(null);
                ui.toast('Profile saved.', 'success');
            }
        } catch (err) { setError(err.message); }
        finally { setSaving(false); }
    };

    return (
        <div className="max-w-3xl space-y-6">
            <header>
                <p className={EYEBROW}>Account</p>
                <h1 className={H1}>Your profile</h1>
            </header>
            {error && <div className="px-4 py-3 rounded-xl bg-rose/10 border border-rose/20 text-rose text-sm" role="alert">{error}</div>}
            <form onSubmit={submit} className="glass rounded-3xl p-6 md:p-8 space-y-6">
                <div className="flex flex-col sm:flex-row sm:items-center gap-5">
                    <label className="relative w-24 h-24 rounded-full overflow-hidden bg-white/5 border-2 border-white/10 flex items-center justify-center cursor-pointer group shrink-0">
                        {avatarPreview ? <img src={avatarPreview} alt="Your avatar" className="w-full h-full object-cover" /> : <Avatar user={user} size={92} />}
                        <span className="absolute inset-0 bg-black/50 opacity-0 group-hover:opacity-100 group-focus-within:opacity-100 transition flex items-center justify-center text-white"><i className="bi bi-camera text-xl" /></span>
                        <input type="file" accept="image/png,image/jpeg,image/gif,image/webp" onChange={pickAvatar} className="sr-only" aria-label="Change profile picture" />
                    </label>
                    <div>
                        <p className="font-display text-2xl font-semibold">{form.full_name || (user && user.username)}</p>
                        <p className="text-sm text-ink-muted">@{user && user.username}{user && user.date_joined ? ` · joined ${fmtDate(user.date_joined, { month: 'long', year: 'numeric' })}` : ''}</p>
                        <p className="text-xs text-ink-muted mt-1">Click the photo to change it. PNG, JPG, GIF or WebP, up to {AVATAR_MAX_MB} MB.</p>
                    </div>
                </div>
                <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                    <div><label className={LABEL} htmlFor="pf-name">Full name</label><input id="pf-name" value={form.full_name} onChange={e => set('full_name', e.target.value)} className={FIELD} placeholder="Your full name" /></div>
                    <div><label className={LABEL} htmlFor="pf-email">Email</label><input id="pf-email" type="email" value={form.email} onChange={e => set('email', e.target.value)} className={FIELD} placeholder="you@example.com" /></div>
                    <div><label className={LABEL} htmlFor="pf-inst">Institution</label><input id="pf-inst" value={form.institution} onChange={e => set('institution', e.target.value)} className={FIELD} placeholder="Your school or university" /></div>
                    <div>
                        <label className={LABEL} htmlFor="pf-lang">Tutor language</label>
                        <select id="pf-lang" value={form.preferred_language} onChange={e => set('preferred_language', e.target.value)} className={FIELD}>
                            <option value="en">English</option>
                            <option value="bn">Bangla</option>
                        </select>
                    </div>
                </div>
                <div className="flex justify-end"><button type="submit" disabled={saving} className={btn('primary')}>{saving ? 'Saving…' : 'Save changes'}</button></div>
            </form>
            <div className="grid grid-cols-3 gap-3">
                {[['bi-fire', user && user.streak_days, 'day streak'], ['bi-journal-bookmark', user && user.course_count, 'courses'], ['bi-person-badge', null, (user && user.role) || 'student']].map(([icon, v, label]) => (
                    <div key={label} className="glass rounded-2xl p-4 text-center">
                        <i className={`bi ${icon} text-accent`} />
                        {v != null && <p className="font-display text-2xl font-semibold mt-1">{v}</p>}
                        <p className={`text-xs text-ink-muted capitalize ${v == null ? 'mt-2 text-sm text-ink' : ''}`}>{label}</p>
                    </div>
                ))}
            </div>
        </div>
    );
}

// ─── App ───────────────────────────────────────────────────────────────────────
function App() {
    const { user, loading, login, register, logout, setUser } = useAuth();
    const { route } = useHashRoute();
    const { installable, setInstallable } = usePWAInstall();

    if (loading) {
        return (
            <div className="min-h-screen flex flex-col items-center justify-center gap-4">
                <Logo size={44} />
                <span className="spinner" aria-label="Loading" />
            </div>
        );
    }

    if (!user) {
        return (
            <>
                {route === '#/register' ? <RegisterPage onRegister={register} /> : <LoginPage onLogin={login} />}
                <UIHost />
            </>
        );
    }

    const r = (route.replace(/^#/, '') || '/').split('?')[0];
    const seg = r.split('/').filter(Boolean);
    let page;
    if (seg.length === 0) page = <DashboardPage user={user} />;
    else if (seg[0] === 'planner') page = <PlannerPage />;
    else if (seg[0] === 'courses') page = seg[1] ? <CourseDetailPage key={seg[1]} courseId={seg[1]} /> : <CoursesPage />;
    else if (seg[0] === 'documents') page = <DocumentsPage key={r} initialModal={seg[1] === 'clip' ? 'clip' : seg[1] === 'upload' ? 'upload' : null} />;
    else if (seg[0] === 'review' || (seg[0] === 'quizzes' && seg[1] === 'daily')) page = <DailyReviewPage />;
    else if (seg[0] === 'quizzes') page = <QuizzesPage key={seg[1] || 'list'} quizId={seg[1]} />;
    else if (seg[0] === 'chat') page = <ChatPage />;
    else if (seg[0] === 'notes') page = <NoteEditorPage key={seg[1] || 'new'} noteId={seg[1]} />;
    else if (seg[0] === 'knowledge-map') page = <KnowledgeMapPage />;
    else if (seg[0] === 'analytics' || seg[0] === 'progress') page = <AnalyticsPage />;
    else if (seg[0] === 'profile') page = <ProfilePage user={user} onUpdated={setUser} />;
    else page = <NotFoundPage />;

    return (
        <>
            <Shell user={user} onLogout={logout}>
                <ErrorBoundary key={r}>{page}</ErrorBoundary>
            </Shell>
            <InstallBanner
                installable={installable}
                onInstall={async () => { await install(); setInstallable(false); }}
                onDismiss={() => setInstallable(false)}
            />
            <UIHost />
        </>
    );
}

// ─── Mount ─────────────────────────────────────────────────────────────────────
ReactDOM.createRoot(document.getElementById('root')).render(
    <ErrorBoundary>
        <App />
    </ErrorBoundary>
);
