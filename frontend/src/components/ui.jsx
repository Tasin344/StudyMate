import React, { useState, useEffect, useRef } from 'react';
import { createPortal } from 'react-dom';
import { fmtNum, locale, t } from '../lib/i18n';
import { mathText } from '../lib/mathText.js';

const DOCK_ID = 'bottom-dock';

/**
 * Bottom-of-screen banners (install, email verification, ...) render into one
 * shared stack above the mobile bottom nav, so they never cover each other or
 * the nav. It sits under sheets and dialogs (z-60+) and toasts (z-70).
 */
export function BottomDock({ children }) {
    const [host, setHost] = useState(null);
    useEffect(() => {
        let el = document.getElementById(DOCK_ID);
        if (!el) {
            el = document.createElement('div');
            el.id = DOCK_ID;
            el.className = 'fixed inset-x-0 bottom-24 lg:bottom-6 z-[55] px-4 lg:px-6 flex flex-col items-center lg:items-start gap-3 pointer-events-none';
            document.body.appendChild(el);
        }
        setHost(el);
    }, []);
    return host ? createPortal(children, host) : null;
}

export function InstallBanner({ installable, onInstall, onDismiss }) {
    if (!installable) return null;
    return (
        <BottomDock>
            <aside aria-label={t('ui.installStudymateForOneTap')} className="toast-in pointer-events-auto flex items-center gap-3 pl-3 pr-2 py-2 rounded-2xl menu-surface border border-white/10 shadow-xl w-full max-w-sm">
                <Logo size={24} />
                <span className="text-sm flex-1 min-w-0">{t('ui.installStudymateForOneTap')}</span>
                <button onClick={onInstall} className={btn('primary', 'sm')}>{t('ui.install')}</button>
                <button onClick={onDismiss} aria-label={t('ui.dismiss')} className={ICON_BTN}><i className="bi bi-x-lg" /></button>
            </aside>
        </BottomDock>
    );
}

// ─── Components ────────────────────────────────────────────────────────────────

export function Logo({ size = 28 }) {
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
export const BTN_BASE = 'inline-flex items-center justify-center gap-2 rounded-xl transition active:scale-[0.98] disabled:opacity-50 disabled:cursor-not-allowed whitespace-nowrap';

export const BTN_SIZES = { sm: 'px-3.5 py-2 text-sm', md: 'px-5 py-2.5 text-sm', lg: 'px-6 py-3.5 text-base' };

export const BTN_KINDS = {
    primary: 'btn-solid bg-accent text-zinc-950 font-semibold hover:bg-accent/90 shadow-lg shadow-accent/20',
    ghost: 'glass text-ink font-medium hover:bg-white/10',
    ai: 'btn-solid bg-violet/15 text-violet border border-violet/30 font-semibold hover:bg-violet/25 shadow-lg shadow-violet/10 hover:shadow-violet/25',
    danger: 'bg-[#e11d48] text-white font-semibold hover:bg-[#be123c]',
    subtle: 'bg-white/5 text-ink font-medium hover:bg-white/10',
};

export const btn = (kind = 'primary', size = 'md') => `${BTN_BASE} ${BTN_KINDS[kind] || BTN_KINDS.primary} ${BTN_SIZES[size] || BTN_SIZES.md}`;

export const ICON_BTN = 'w-8 h-8 shrink-0 inline-flex items-center justify-center rounded-lg text-ink-muted hover:text-ink hover:bg-white/10 transition';

export const ICON_BTN_DANGER = 'w-8 h-8 shrink-0 inline-flex items-center justify-center rounded-lg text-ink-muted hover:text-rose hover:bg-rose/10 transition';

export const FIELD = 'w-full px-4 py-3 rounded-xl bg-white/5 border border-white/10 text-ink placeholder-ink-muted/50 focus:border-accent focus:ring-2 focus:ring-accent/20 focus:outline-none transition';

export const LABEL = 'block text-xs font-semibold text-ink-muted uppercase tracking-widest mb-2';

export const EYEBROW = 'text-accent font-mono text-xs uppercase tracking-widest mb-2';

export const H1 = 'font-display text-4xl md:text-5xl font-semibold tracking-tight leading-[1.05]';

/** A page panel: one surface, padding and header (PanelHeader) for every card of a page. */
export const PANEL = 'glass rounded-3xl p-5';
/** A text link in a panel header ("Exam prep >"), next to or instead of an icon button. */
export const PANEL_LINK = 'inline-flex items-center gap-0.5 shrink-0 rounded-lg px-2 py-1.5 text-xs font-medium text-ink-muted hover:text-accent hover:bg-white/5 transition';

/**
 * The header of a panel: icon tile, title (h2), optional count and one action
 * (an ICON_BTN or a PANEL_LINK) - the same on every panel of a page.
 */
export function PanelHeader({ id, icon, tone = 'text-accent', title, count, action, className = 'mb-4' }) {
    return (
        <div className={`flex items-center gap-3 min-h-8 ${className}`}>
            {icon && (
                <span className="w-8 h-8 shrink-0 rounded-xl bg-white/5 border border-white/5 flex items-center justify-center" aria-hidden="true">
                    <i className={`bi ${icon} ${tone}`} />
                </span>
            )}
            <h2 id={id} className="font-display text-lg font-semibold leading-tight min-w-0 flex-1 break-words">
                {title}{count != null && <span className="sr-only">, {count}</span>}
            </h2>
            {count != null && <span className="shrink-0 text-xs tabular-nums px-2 py-0.5 rounded-full bg-white/5 text-ink-muted" aria-hidden="true">{count}</span>}
            {action}
        </div>
    );
}

// Module-level handles so any component can raise a toast or a confirm
// dialog without prop drilling.  <UIHost /> (mounted once in App) fills them.
export const ui = {
    toast: (message) => { console.warn(message); },
    confirm: async () => false,
};

export const cap = (s) => (s ? String(s).charAt(0).toUpperCase() + String(s).slice(1) : s);

// Prefer t('ns.key', { count }) with plural forms in the catalogs; this stays for callers that pass words.
export const plural = (n, word, many) => `${fmtNum(n)} ${Number(n) === 1 ? word : (many || word + 's')}`;

export const reducedMotion = () => !!(window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches);

export const firstName = (user) => ((user && user.full_name) || '').trim().split(/\s+/)[0] || (user && user.username) || '';

export const fmtDate = (iso, opts) => {
    if (!iso) return '';
    const d = /^\d{4}-\d{2}-\d{2}$/.test(iso) ? new Date(iso + 'T00:00:00') : new Date(iso);
    return d.toLocaleDateString(locale(), opts || { month: 'short', day: 'numeric' });
};

export function dueInfo(iso) {
    if (!iso) return null;
    const due = new Date(iso);
    const now = new Date();
    const today = new Date(); today.setHours(0, 0, 0, 0);
    const dueDay = new Date(due); dueDay.setHours(0, 0, 0, 0);
    const days = Math.round((dueDay - today) / 86400000);
    if (due < now) return { tone: 'rose', label: days < 0 ? t('ui.overdueValueD', { value: -days }) : t('ui.overdue') };
    if (days === 0) return { tone: 'accent', label: t('ui.todayAt', { time: due.toLocaleTimeString(locale(), { hour: 'numeric', minute: '2-digit' }) }) };
    if (days === 1) return { tone: 'accent', label: t('common.tomorrow') };
    if (days < 7) return { tone: 'muted', label: t('ui.inDaysDays', { days }) };
    return { tone: 'muted', label: fmtDate(iso) };
}

export function DueChip({ iso }) {
    const d = dueInfo(iso);
    if (!d) return null;
    const tone = { rose: 'bg-rose/10 text-rose-soft', accent: 'bg-accent/10 text-accent', muted: 'bg-white/5 text-ink-muted' }[d.tone];
    return (
        <span className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-md text-[11px] font-medium whitespace-nowrap ${tone}`}>
            <i className="bi bi-clock" />{d.label}
        </span>
    );
}

export function UIHost() {
    const [toasts, setToasts] = useState([]);
    const [dialog, setDialog] = useState(null);
    const confirmRef = useRef(null);
    const dialogRef = useRef(null);
    dialogRef.current = dialog;

    useEffect(() => {
        ui.toast = (message, kind = 'info') => {
            const id = Date.now() + Math.random();
            setToasts(list => [...list.slice(-2), { id, kind, message: String(message || t('common.somethingWentWrong')) }]);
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
                {toasts.map(toast => (
                    <div key={toast.id} role={toast.kind === 'error' ? 'alert' : 'status'}
                         className={`toast-in pointer-events-auto glass rounded-2xl px-4 py-3 flex items-start gap-3 border shadow-2xl ${toneBorder[toast.kind] || toneBorder.info}`}>
                        <i className={`bi ${toneIcon[toast.kind] || toneIcon.info} mt-0.5`} />
                        <p className="text-sm flex-1">{toast.message}</p>
                        <button onClick={() => setToasts(list => list.filter(x => x.id !== toast.id))} aria-label={t('ui.dismiss')} className="text-ink-muted hover:text-ink">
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
                        <h2 id="ui-confirm-title" className="font-display text-xl font-semibold">{dialog.title || t('ui.areYouSure')}</h2>
                        {dialog.body && <p className="text-sm text-ink-muted mt-1">{dialog.body}</p>}
                        <div className="flex gap-3 mt-6">
                            <button onClick={() => close(false)} className={btn('ghost') + ' flex-1'}>{dialog.cancelLabel || t('common.cancel')}</button>
                            <button ref={confirmRef} onClick={() => close(true)} className={btn(dialog.danger ? 'danger' : 'primary') + ' flex-1'}>
                                {dialog.confirmLabel || t('ui.confirm')}
                            </button>
                        </div>
                    </div>
                </div>
            )}
        </>
    );
}

export function Modal({ title, onClose, children, width = 'max-w-md' }) {
    return (
        <div className="fixed inset-0 z-50 flex items-end sm:items-center justify-center bg-black/60 backdrop-blur-sm fade-in"
             onClick={onClose} role="dialog" aria-modal="true" aria-label={title}>
            <div className={`modal-in glass modal-panel rounded-t-3xl sm:rounded-3xl p-6 sm:p-8 w-full ${width} max-h-[90vh] overflow-y-auto`} onClick={e => e.stopPropagation()}>
                <div className="flex items-center justify-between gap-4 mb-6">
                    <h2 className="font-display text-2xl font-semibold">{title}</h2>
                    <button onClick={onClose} aria-label={t('ui.close')} className={ICON_BTN}><i className="bi bi-x-lg" /></button>
                </div>
                {children}
            </div>
        </div>
    );
}

export function CountUp({ value, decimals = 0, suffix = '', duration = 900 }) {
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
    return <span className="tabular-nums">{fmtNum(shown, { minimumFractionDigits: decimals, maximumFractionDigits: decimals, useGrouping: false })}{suffix}</span>;
}

export const TONE_HEX = { accent: '#f97316', violet: '#8b5cf6', emerald: '#10b981', rose: '#f43f5e' };

export function ProgressRing({ value = 0, size = 72, stroke = 7, tone = 'accent', label, children }) {
    const pct = Math.max(0, Math.min(100, Number(value) || 0));
    const r = (size - stroke) / 2;
    const c = 2 * Math.PI * r;
    const [drawn, setDrawn] = useState(() => (reducedMotion() ? pct : 0));
    useEffect(() => { const t = setTimeout(() => setDrawn(pct), 40); return () => clearTimeout(t); }, [pct]);
    return (
        <div className="relative inline-flex items-center justify-center shrink-0" style={{ width: size, height: size }}
             role="img" aria-label={label || fmtNum(Math.round(pct) / 100, { style: 'percent' })}>
            <svg width={size} height={size} className="-rotate-90" aria-hidden="true">
                <circle cx={size / 2} cy={size / 2} r={r} fill="none" strokeWidth={stroke} className="ring-track" />
                <circle cx={size / 2} cy={size / 2} r={r} fill="none" stroke={TONE_HEX[tone] || tone} strokeWidth={stroke}
                        strokeLinecap="round" strokeDasharray={c} strokeDashoffset={c * (1 - drawn / 100)} className="ring-value" />
            </svg>
            <div className="absolute inset-0 flex items-center justify-center" aria-hidden="true">{children}</div>
        </div>
    );
}

export function AnimatedBar({ value = 0, tone = 'accent' }) {
    const pct = Math.max(0, Math.min(100, Number(value) || 0));
    const [w, setW] = useState(() => (reducedMotion() ? pct : 0));
    useEffect(() => { const t = setTimeout(() => setW(pct), 40); return () => clearTimeout(t); }, [pct]);
    const bg = { accent: 'bg-accent', violet: 'bg-violet', emerald: 'bg-emerald', rose: 'bg-rose', neutral: 'bar-neutral' }[tone] || 'bg-accent';
    return (
        <div className="h-2 rounded-full bg-white/5 overflow-hidden">
            <div className={`h-full rounded-full ${bg} bar-fill`} style={{ width: w + '%' }} />
        </div>
    );
}

// Safe Markdown subset rendered to React elements (never innerHTML):
// paragraphs, #-headings, -/*/• and 1. lists, **bold**, `code`, [n] citations.
export const FALLBACK_PREFIX = /^\s*\[Local fallback mode\]\s*/i;

export function renderInline(text, keyBase) {
    return String(text).split(/(\*\*[^*]+\*\*|`[^`]+`|\[\d+\])/g).filter(p => p !== '').map((p, i) => {
        const k = keyBase + '-' + i;
        if (/^\*\*[^*]+\*\*$/.test(p)) return <strong key={k} className="font-semibold text-ink">{p.slice(2, -2)}</strong>;
        if (/^`[^`]+`$/.test(p)) return <code key={k} className="px-1.5 py-0.5 rounded bg-white/10 font-mono text-[0.85em]">{p.slice(1, -1)}</code>;
        if (/^\[\d+\]$/.test(p)) return <sup key={k} className="cite-badge">{p.slice(1, -1)}</sup>;
        return <React.Fragment key={k}>{p}</React.Fragment>;
    });
}

export function Markdown({ text, className = '' }) {
    const blocks = [];
    let list = null;
    let para = [];
    const flushPara = () => { if (para.length) { blocks.push({ type: 'p', text: para.join(' ') }); para = []; } };
    const flushList = () => { if (list) { blocks.push(list); list = null; } };
    // A fenced code block (```python ... ```) keeps its lines exactly as written: indentation,
    // no maths conversion, no joining into a paragraph (live QA run: pasted and written code was
    // shown as one run-on paragraph).
    let fence = null;
    String(text || '').replace(/\r\n/g, '\n').split('\n').forEach(raw => {
        const fenceMark = raw.match(/^\s*```\s*([\w+#.-]*)\s*$/);
        if (fence) {
            if (fenceMark && !fenceMark[1]) { blocks.push(fence); fence = null; } else fence.lines.push(raw);
            return;
        }
        if (fenceMark) { flushPara(); flushList(); fence = { type: 'code', lang: fenceMark[1] || '', lines: [] }; return; }
        // Formulas the model wrote in LaTeX read as a textbook prints them ("\frac{a}{b}" -> "a/b").
        const line = mathText(raw).replace(/\s+$/, '');
        if (!line.trim()) { flushPara(); flushList(); return; }
        if (/^\s*(?:-{3,}|\*{3,}|_{3,})\s*$/.test(line)) { flushPara(); flushList(); return; }  // a rule: the block break is enough
        const heading = line.match(/^(#{1,6})\s+(.*)$/);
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
    if (fence) blocks.push(fence);  // still streaming, or never closed
    return (
        <div className={'md ' + className}>
            {blocks.map((b, i) => {
                if (b.type === 'code') return (
                    <pre key={i} tabIndex={0} data-testid="code-block"
                         aria-label={b.lang ? t('ui.codeIn', { lang: b.lang }) : t('ui.code')}
                         className="my-2 p-3 rounded-xl bg-white/5 border border-white/10 overflow-x-auto text-[12.5px] leading-relaxed">
                        <code className="font-mono whitespace-pre text-ink">{b.lines.join('\n')}</code>
                    </pre>
                );
                if (b.type === 'h') return <p key={i} className="font-semibold text-ink">{renderInline(b.text, 'h' + i)}</p>;
                if (b.type === 'ul') return <ul key={i}>{b.items.map((it, j) => <li key={j}>{renderInline(it, `u${i}-${j}`)}</li>)}</ul>;
                if (b.type === 'ol') return <ol key={i}>{b.items.map((it, j) => <li key={j}>{renderInline(it, `o${i}-${j}`)}</li>)}</ol>;
                return <p key={i}>{renderInline(b.text, 'p' + i)}</p>;
            })}
        </div>
    );
}

export function Tabs({ tabs, value, onChange, label = t('ui.sections'), stretch = false }) {
    const refs = useRef({});
    const onKey = (e, i) => {
        if (e.key !== 'ArrowRight' && e.key !== 'ArrowLeft') return;
        e.preventDefault();
        const next = tabs[(i + (e.key === 'ArrowRight' ? 1 : tabs.length - 1)) % tabs.length];
        onChange(next.id);
        if (refs.current[next.id]) refs.current[next.id].focus();
    };
    return (
        <div role="tablist" aria-label={label} className={`${stretch ? 'flex w-full' : 'inline-flex max-w-full overflow-x-auto'} p-1 rounded-2xl bg-white/5 border border-white/5 gap-1`}>
            {tabs.map((t, i) => {
                const active = value === t.id;
                return (
                    <button key={t.id} ref={el => { refs.current[t.id] = el; }} type="button" role="tab" aria-selected={active} tabIndex={active ? 0 : -1}
                            id={t.tabId} aria-controls={t.controls}
                            onClick={() => onChange(t.id)} onKeyDown={e => onKey(e, i)}
                            className={`${stretch ? 'flex-1 justify-center px-2' : 'px-4'} py-2 rounded-xl text-sm font-medium transition inline-flex items-center gap-2 whitespace-nowrap ${active ? 'bg-accent/15 text-accent' : 'text-ink-muted hover:text-ink'}`}>
                        <i className={`bi ${t.icon}`} aria-hidden="true" />{t.label}
                        {t.count != null && <span className={`text-[11px] px-1.5 rounded-md ${active ? 'bg-accent/20 text-ink' : 'bg-white/10'}`}>{t.count}</span>}
                    </button>
                );
            })}
        </div>
    );
}

/** A button that opens a menu of actions. ``iconOnly``: the label becomes the accessible name.
 *  Items: {label, icon, hint?, onSelect | href (+ download?), testId?, danger?}. Arrow keys move, Escape closes
 *  and returns focus. ``triggerClassName`` replaces the button look (e.g. ICON_BTN for a quiet per-row menu);
 *  ``title`` is the trigger's tooltip when the accessible label is long. */
export function MenuButton({ label, icon, items, kind = 'ghost', align = 'right', iconOnly = false, testId, triggerClassName, title }) {
    const [open, setOpen] = useState(false);
    const ref = useRef(null);
    const triggerRef = useRef(null);
    const close = (refocus) => { setOpen(false); if (refocus && triggerRef.current) triggerRef.current.focus(); };
    useEffect(() => {
        if (!open) return undefined;
        const onDown = (e) => { if (ref.current && !ref.current.contains(e.target)) setOpen(false); };
        const onKey = (e) => {
            if (e.key === 'Escape') { e.stopPropagation(); close(true); return; }
            if (e.key !== 'ArrowDown' && e.key !== 'ArrowUp' && e.key !== 'Home' && e.key !== 'End') return;
            const entries = ref.current ? [...ref.current.querySelectorAll('[role="menuitem"]')] : [];
            if (!entries.length) return;
            e.preventDefault();
            const at = entries.indexOf(document.activeElement);
            const next = e.key === 'Home' ? 0 : e.key === 'End' ? entries.length - 1
                : e.key === 'ArrowDown' ? (at + 1) % entries.length : (at - 1 + entries.length) % entries.length;
            entries[next].focus();
        };
        document.addEventListener('mousedown', onDown);
        document.addEventListener('keydown', onKey);
        const first = ref.current && ref.current.querySelector('[role="menuitem"]');
        if (first) first.focus({ preventScroll: true });
        return () => { document.removeEventListener('mousedown', onDown); document.removeEventListener('keydown', onKey); };
    }, [open]);
    return (
        <div className="relative" ref={ref}>
            <button ref={triggerRef} type="button" onClick={() => setOpen(o => !o)} aria-haspopup="menu" aria-expanded={open}
                    aria-label={iconOnly ? label : undefined} title={iconOnly ? (title || label) : undefined} data-testid={testId}
                    className={triggerClassName || (btn(kind) + (iconOnly ? ' !px-3' : ''))}>
                <i className={`bi ${icon}`} aria-hidden="true" />{!iconOnly && label}
                {!iconOnly && <i className={`bi bi-chevron-down text-xs transition ${open ? 'rotate-180' : ''}`} aria-hidden="true" />}
            </button>
            {open && (
                <div role="menu" aria-label={label} className={`zoom-in absolute ${align === 'right' ? 'right-0 origin-top-right' : 'left-0 origin-top-left'} mt-2 w-64 max-w-[calc(100vw-2rem)] menu-surface rounded-2xl p-1.5 z-40 shadow-2xl`}>
                    {items.map(it => {
                        const cls = `w-full flex items-start gap-3 px-3 py-2.5 rounded-xl text-sm text-left hover:bg-white/10 focus-visible:bg-white/10 transition ${it.danger ? 'text-rose' : ''}`;
                        const body = (
                            <>
                                <i className={`bi ${it.icon} ${it.danger ? '' : 'text-ink-muted'} mt-0.5`} aria-hidden="true" />
                                <span className="flex-1"><span className="block font-medium">{it.label}</span>{it.hint && <span className="block text-xs text-ink-muted">{it.hint}</span>}</span>
                            </>
                        );
                        // Navigation and downloads stay real links (open in a new tab, save as...).
                        return it.href ? (
                            <a key={it.label} href={it.href} download={it.download} role="menuitem" data-testid={it.testId}
                               onClick={() => { close(false); if (it.onSelect) it.onSelect(); }} className={cls}>{body}</a>
                        ) : (
                            <button key={it.label} type="button" role="menuitem" data-testid={it.testId} onClick={() => { close(false); it.onSelect(); }}
                                    className={cls}>{body}</button>
                        );
                    })}
                </div>
            )}
        </div>
    );
}

export function DocStatus({ status }) {
    const map = {
        ready: ['bg-emerald/10 text-emerald', t('ui.ready')],
        failed: ['bg-rose/10 text-rose', t('ui.failed')],
        processing: ['bg-accent/10 text-accent', t('ui.processing')],
        pending: ['bg-white/5 text-ink-muted', t('ui.queued')],
    };
    const [cls, label] = map[status] || map.pending;
    return (
        <span className={`inline-flex items-center gap-1.5 px-2 py-0.5 rounded-md text-[11px] font-medium ${cls}`}>
            {(status === 'processing' || status === 'pending') && <span className="spinner spinner-xs" aria-hidden="true" />}{label}
        </span>
    );
}

export function Avatar({ user, size = 36 }) {
    const initial = ((((user && (user.full_name || user.username)) || '').trim()[0]) || '?').toUpperCase();
    // The URL whose image failed to load: fall back to the initial instead of a broken image.
    const [failedSrc, setFailedSrc] = useState(null);
    if (user && user.avatar && user.avatar !== failedSrc) {
        return <img src={user.avatar} alt="" onError={() => setFailedSrc(user.avatar)} className="rounded-full object-cover border border-white/10" style={{ width: size, height: size }} />;
    }
    return (
        <span className="rounded-full bg-accent/20 text-accent font-semibold flex items-center justify-center" style={{ width: size, height: size, fontSize: size * 0.4 }}>
            {initial}
        </span>
    );
}

// ─── Dashboard ─────────────────────────────────────────────────────────────────
export const KIND_ICON = { exam: 'bi-mortarboard', quiz: 'bi-patch-question', project: 'bi-kanban', assignment: 'bi-journal-check', other: 'bi-flag' };

export function LoadingSkeleton() {
    return (
        <div className="space-y-6 animate-pulse" aria-busy="true" aria-label={t('common.loading')}>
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

// `as`: the heading level - "h1" when the empty state is the whole page (e.g. not found), so the
// page still has its one top-level heading for screen readers.
export function EmptyState({ icon, title, desc, action, as: Heading = 'h3' }) {
    return (
        <div className="glass rounded-3xl text-center py-14 px-6 flex flex-col items-center">
            <span className="w-14 h-14 rounded-2xl bg-white/5 text-ink-muted flex items-center justify-center mb-4" aria-hidden="true">
                <i className={`bi ${icon} text-2xl`} />
            </span>
            <Heading className="font-display text-2xl font-semibold mb-2">{title}</Heading>
            {desc && <p className="text-ink-muted max-w-md">{desc}</p>}
            {action && <div className="mt-6 flex flex-wrap gap-3 justify-center">{action}</div>}
        </div>
    );
}

export function NotFoundPage() {
    return <EmptyState as="h1" icon="bi-signpost-split" title={t('ui.pageNotFound')} desc={t('ui.thatLinkDoesnTLead')} action={<a href="#/" className={btn('primary')}>{t('common.goToDashboard')}</a>} />;
}

export function FilterChips({ options, value, onChange }) {
    return (
        <div className="flex flex-wrap gap-2" role="group" aria-label={t('ui.filter')}>
            {options.map(o => (
                <button key={o.id} type="button" onClick={() => onChange(o.id)} aria-pressed={value === o.id}
                        className={`px-3 py-1.5 rounded-full text-xs font-medium border transition ${value === o.id ? 'bg-accent/15 border-accent/40 text-accent' : 'bg-white/5 border-white/10 text-ink-muted hover:text-ink'}`}>
                    {o.label}
                </button>
            ))}
        </div>
    );
}
