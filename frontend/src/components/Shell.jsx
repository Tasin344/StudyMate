import { extensionHeaderItems, extensionNav } from '../extensions';
import React, { useState, useEffect, useRef } from 'react';
import { LanguageMenuItems, LanguageToggle } from './LanguageSwitcher';
import { ADMIN_SECTIONS, DAILY, isCurrent, navFor, parentOf, useNavBadges, useNavFlags } from './navigation';
import { Avatar, BTN_BASE, BTN_SIZES, Logo, btn } from './ui';
import { install } from '../lib/hooks';
import { applyProjector, useProjector } from '../lib/projector';
import { t } from '../lib/i18n';

export const isActive = (route, path) => (path === '#/' ? (route === '#/' || route === '#' || route === '') : (route === path || route.startsWith(path + '/')));

// An attention count on an admin section (open tickets, failed uploads): visible pill + spoken text.
function NavBadge({ count, className = '' }) {
    if (!count) return null;
    return (
        <>
            <span aria-hidden="true" className={`min-w-[18px] h-[18px] px-1 rounded-full bg-accent text-zinc-950 text-[10px] font-bold leading-[18px] text-center tabular-nums ${className}`}>{count > 99 ? '99+' : count}</span>
            <span className="sr-only">{t('nav.admin.attention', { count })}</span>
        </>
    );
}

// `route` comes from App: one copy of the address for the page and the frame. With its own
// hashchange listener the Shell re-rendered separately after App, its container key (pageKey)
// changed one render later and every page mounted twice (double fetches, two repair quizzes).
export function Shell({ user, onLogout, route, children }) {
    const [dark, setDark] = useState(() => localStorage.getItem('sm_theme') !== 'light');
    const [menuOpen, setMenuOpen] = useState(false);
    const [moreOpen, setMoreOpen] = useState(false);
    const [toolsOpen, setToolsOpen] = useState(false);
    const menuRef = useRef(null);
    const toolsRef = useRef(null);

    const [projector, setProjectorMode] = useProjector();
    useEffect(() => {
        localStorage.setItem('sm_theme', dark ? 'dark' : 'light');
        applyProjector(projector);  // sets light/dark (projector mode is always light)
        // Page colours come from styles.css (`body` / `.light body`), never inline styles.
        document.body.style.removeProperty('background');
        document.body.style.removeProperty('color');
    }, [dark, projector]);

    // Close menus and start each page at the top.
    useEffect(() => { setMenuOpen(false); setMoreOpen(false); setToolsOpen(false); window.scrollTo(0, 0); }, [route]);

    useEffect(() => {
        const handler = (e) => {
            if (e.key !== 'Escape') return;
            setMenuOpen(false);
            setToolsOpen(open => {
                if (open && toolsRef.current) window.requestAnimationFrame(() => { const b = toolsRef.current && toolsRef.current.querySelector('button'); if (b) b.focus(); });
                return false;
            });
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

    useEffect(() => {
        if (!toolsOpen) return undefined;
        const onDown = (e) => { if (toolsRef.current && !toolsRef.current.contains(e.target)) setToolsOpen(false); };
        document.addEventListener('mousedown', onDown);
        return () => document.removeEventListener('mousedown', onDown);
    }, [toolsOpen]);

    const name = (user && (user.full_name || user.username)) || '';
    const navFlags = useNavFlags();
    const badges = useNavBadges();
    // Staff run the platform: the admin console's sections replace the study app's destinations.
    const staff = !!(user && user.is_staff);
    const { groups: studyGroups, account, within } = navFor(user, extensionNav, navFlags);
    // A page reached from inside a daily destination (a course tool, a study plan) lights that destination up.
    const parent = staff ? null : parentOf(route, within);
    const groups = staff ? [] : studyGroups;
    const primary = staff ? ADMIN_SECTIONS : DAILY;
    const bar = staff ? ADMIN_SECTIONS.filter(s => s.bar) : DAILY;
    const barPaths = bar.map(n => n.path);
    // The phone's More sheet: every group without the bottom-bar destinations, then the account.
    const sheetGroups = staff
        ? [{ key: 'admin', icon: 'bi-shield-lock', label: t('nav.adminConsole'), items: ADMIN_SECTIONS.filter(s => !s.bar) }]
        : groups.map(g => ({ ...g, items: g.items.filter(n => !barPaths.includes(n.path)) })).filter(g => g.items.length);
    const toolsActive = groups.some(g => g.items.some(n => isActive(route, n.path))) && !DAILY.some(n => isActive(route, n.path));
    const moreActive = !parent && !bar.some(n => isCurrent(route, n))
        && (toolsActive || sheetGroups.some(g => g.items.some(n => isCurrent(route, n))) || account.some(n => isActive(route, n.path)));
    const pageKey = route.split('?')[0];

    return (
        <div className="min-h-screen">
            <div className="mesh-bg" />
            <a href="#main" className="sr-only focus:not-sr-only focus:fixed focus:top-3 focus:left-3 focus:z-[90] focus:px-4 focus:py-2 focus:rounded-xl focus:bg-accent focus:text-zinc-950">{t('shell.skipToContent')}</a>

            <header className="sticky top-0 z-50 glass border-b border-white/5">
                <div className="max-w-7xl mx-auto px-4 sm:px-6 h-16 flex items-center justify-between gap-4">
                    <a href={staff ? '#/admin' : '#/'} className="flex items-center gap-2.5 no-underline shrink-0">
                        <Logo size={32} />
                        <span className="font-display font-semibold text-lg tracking-tight">StudyMate<span className="text-accent">{t('common.ai')}</span></span>
                    </a>
                    <nav aria-label={staff ? t('nav.adminConsole') : t('shell.primary')} className="hidden lg:flex items-center gap-1 relative">
                        {primary.map(n => {
                            const exact = isCurrent(route, n);
                            const active = exact || n.path === parent;
                            return (
                                <a key={n.path} href={n.path} aria-current={exact ? 'page' : active ? 'true' : undefined} title={n.label}
                                   className={`relative px-3 py-2 rounded-lg text-sm font-medium transition inline-flex items-center gap-1.5 ${active ? 'text-accent bg-accent/10' : 'text-ink-muted hover:text-ink hover:bg-white/5'}`}>
                                    <i className={`bi ${n.icon}`} aria-hidden="true" /><span className="hidden xl:inline">{n.label}</span>
                                    {staff && <NavBadge count={badges[n.id]} className="absolute -top-1 -right-1 xl:static" />}
                                </a>
                            );
                        })}
                        {!staff && <div ref={toolsRef}>
                            <button type="button" onClick={() => setToolsOpen(o => !o)} aria-expanded={toolsOpen} aria-controls="study-tools" aria-label={t('nav.tools')} title={t('nav.tools')}
                                    className={`px-3 py-2 rounded-lg text-sm font-medium transition inline-flex items-center gap-1.5 ${toolsActive || toolsOpen ? 'text-accent bg-accent/10' : 'text-ink-muted hover:text-ink hover:bg-white/5'}`}>
                                <i className="bi bi-grid-3x3-gap" aria-hidden="true" /><span className="hidden xl:inline">{t('nav.tools')}</span><i className={`bi bi-chevron-down text-[10px] transition-transform ${toolsOpen ? 'rotate-180' : ''}`} aria-hidden="true" />
                            </button>
                            {toolsOpen && (
                                <div className="absolute left-1/2 -translate-x-1/2 top-full mt-3 w-[min(760px,calc(100vw-2rem))]">
                                <div id="study-tools" className="zoom-in origin-top menu-surface rounded-3xl p-3 shadow-2xl grid grid-cols-3 gap-1">
                                    {groups.map(g => (
                                        <div key={g.key} className="p-2">
                                            <p id={`tools-${g.key}`} className="px-2 pb-2 text-[11px] font-mono uppercase tracking-widest text-ink-muted flex items-center gap-1.5"><i className={`bi ${g.icon}`} aria-hidden="true" />{g.label}</p>
                                            <ul aria-labelledby={`tools-${g.key}`} className="space-y-0.5">
                                                {g.items.map(n => {
                                                    const active = isActive(route, n.path);
                                                    return (
                                                        <li key={n.path}>
                                                            <a href={n.path} aria-current={active ? 'page' : undefined}
                                                               className={`flex items-start gap-3 px-2 py-2 rounded-xl transition ${active ? 'bg-accent/10' : 'hover:bg-white/5'}`}>
                                                                <span className={`w-8 h-8 shrink-0 rounded-lg flex items-center justify-center ${active ? 'bg-accent/15 text-accent' : 'bg-white/5 text-ink-muted'}`} aria-hidden="true"><i className={`bi ${n.icon}`} /></span>
                                                                <span className="min-w-0">
                                                                    <span className={`block text-sm font-medium ${active ? 'text-accent' : 'text-ink'}`}>{n.label}</span>
                                                                    {n.hint && <span className="block text-xs text-ink-muted leading-snug">{n.hint}</span>}
                                                                </span>
                                                            </a>
                                                        </li>
                                                    );
                                                })}
                                            </ul>
                                        </div>
                                    ))}
                                </div>
                                </div>
                            )}
                        </div>}
                    </nav>
                    <div className="flex items-center gap-2">
                        {extensionHeaderItems.map((H, i) => <H key={i} user={user} />)}
                        <button onClick={() => setDark(d => !d)} disabled={projector} aria-label={dark ? t('shell.switchToLightTheme') : t('shell.switchToDarkTheme')}
                                className="w-9 h-9 rounded-lg flex items-center justify-center text-ink-muted hover:text-ink hover:bg-white/5 transition">
                            <i className={`bi ${dark ? 'bi-moon-stars' : 'bi-sun'}`} />
                        </button>
                        <div className="relative hidden lg:block" ref={menuRef}>
                            <button onClick={() => setMenuOpen(o => !o)} aria-haspopup="menu" aria-expanded={menuOpen} aria-label={t('shell.accountMenu')}
                                    className="rounded-full ring-2 ring-transparent hover:ring-accent/40 focus-visible:ring-accent transition">
                                <Avatar user={user} size={36} />
                            </button>
                            {menuOpen && (
                                <div role="menu" className="zoom-in origin-top-right absolute right-0 top-full mt-2 w-64 menu-surface rounded-2xl p-1.5 shadow-2xl">
                                    <div className="flex items-center gap-3 px-3 py-3 mb-1 border-b border-white/5">
                                        <Avatar user={user} size={40} />
                                        <div className="min-w-0"><p className="text-sm font-medium truncate">{name}</p><p className="text-xs text-ink-muted truncate">{user && user.email}</p></div>
                                    </div>
                                    {staff && <p className="px-3 pt-1 pb-2 text-[11px] font-mono uppercase tracking-widest text-accent flex items-center gap-1.5"><i className="bi bi-shield-lock" aria-hidden="true" />{user.is_superuser ? t('nav.admin.superuser') : t('nav.admin.staff')}</p>}
                                    {account.map(n => [n.path, n.icon, n.label]).map(([href, icon, label]) => (
                                        <a key={href} href={href} role="menuitem" className="flex items-center gap-3 px-3 py-2 rounded-xl text-sm text-ink-muted hover:text-ink hover:bg-white/5">
                                            <i className={`bi ${icon}`} />{label}
                                        </a>
                                    ))}
                                    {typeof window !== 'undefined' && window.__deferredInstallPrompt && (
                                        <button type="button" role="menuitem" onClick={() => { setMenuOpen(false); install(); }} className="w-full flex items-center gap-3 px-3 py-2 rounded-xl text-sm text-ink-muted hover:text-ink hover:bg-white/5">
                                            <i className="bi bi-download" aria-hidden="true" />{t('shell.installApp')}
                                        </button>
                                    )}
                                    <div className="border-t border-white/5 mt-1 pt-1"><LanguageMenuItems /></div>
                                    <button type="button" role="menuitemcheckbox" aria-checked={projector} onClick={() => setProjectorMode(!projector)} data-testid="projector-toggle"
                                            title={t('shell.projectorHint')} className="w-full flex items-center gap-3 px-3 py-2 rounded-xl text-sm text-ink-muted hover:text-ink hover:bg-white/5">
                                        <i className="bi bi-easel" aria-hidden="true" /><span className="flex-1 text-left">{t('shell.projector')}</span>
                                        <i className={`bi ${projector ? 'bi-toggle-on text-accent' : 'bi-toggle-off'} text-lg`} aria-hidden="true" />
                                    </button>
                                    <button onClick={onLogout} role="menuitem" className="w-full flex items-center gap-3 px-3 py-2 rounded-xl text-sm text-rose hover:bg-rose/10">
                                        <i className="bi bi-box-arrow-right" />{t('shell.signOut')}
                                    </button>
                                </div>
                            )}
                        </div>
                    </div>
                </div>
            </header>

            {/* Mobile / tablet bottom navigation: 4 destinations + More */}
            <nav aria-label={staff ? t('nav.adminConsole') : t('shell.primary')} className="bottom-nav fixed bottom-0 inset-x-0 z-50 glass border-t border-white/5 lg:hidden pb-[env(safe-area-inset-bottom)]">
                <div className="grid grid-cols-5">
                    {bar.map(n => {
                        const exact = isCurrent(route, n);
                        const active = exact || n.path === parent;
                        return (
                            <a key={n.path} href={n.path} aria-current={exact ? 'page' : active ? 'true' : undefined}
                               className={`relative flex flex-col items-center gap-1 py-2.5 text-[11px] font-medium transition ${active ? 'text-accent' : 'text-ink-muted'}`}>
                                {active && <span className="absolute top-0 h-0.5 w-8 rounded-full bg-accent" />}
                                <i className={`bi ${n.icon} text-lg leading-none`} aria-hidden="true" />{n.short || n.label}
                                {staff && <NavBadge count={badges[n.id]} className="absolute top-1 left-1/2 ml-2" />}
                            </a>
                        );
                    })}
                    <button onClick={() => setMoreOpen(true)} aria-expanded={moreOpen} aria-haspopup="dialog"
                            className={`relative flex flex-col items-center gap-1 py-2.5 text-[11px] font-medium transition ${moreActive ? 'text-accent' : 'text-ink-muted'}`}>
                        {moreActive && <span className="absolute top-0 h-0.5 w-8 rounded-full bg-accent" />}
                        <i className="bi bi-grid-3x3-gap text-lg leading-none" />{t('common.more')}
                    </button>
                </div>
            </nav>

            {moreOpen && (
                <div className="fixed inset-0 z-[60] lg:hidden bg-black/60 backdrop-blur-sm fade-in" role="dialog" aria-modal="true" aria-label={t('common.more')} onClick={() => setMoreOpen(false)}>
                    <div className="sheet-up absolute bottom-0 inset-x-0 menu-surface rounded-t-3xl p-5 pb-8" onClick={e => e.stopPropagation()}>
                        <div className="w-10 h-1 rounded-full bg-white/20 mx-auto mb-5" />
                        <div className="flex items-center gap-3 mb-5">
                            <Avatar user={user} size={44} />
                            <div className="min-w-0"><p className="font-medium truncate">{name}</p><p className="text-xs text-ink-muted truncate">{user && user.email}</p></div>
                        </div>
                        <div className="max-h-[56vh] overflow-y-auto -mx-1 px-1 space-y-4">
                            {sheetGroups.concat([{ key: 'account', icon: 'bi-person', label: t('nav.group.account'), items: account }]).map(g => (
                                <section key={g.key} aria-labelledby={`more-${g.key}`}>
                                    <h2 id={`more-${g.key}`} className="text-[11px] font-mono uppercase tracking-widest text-ink-muted mb-2 flex items-center gap-1.5"><i className={`bi ${g.icon}`} aria-hidden="true" />{g.label}</h2>
                                    <div className="grid grid-cols-3 gap-2">
                                        {g.items.map(n => (
                                            <a key={n.path} href={n.path} aria-current={isCurrent(route, n) ? 'page' : undefined}
                                               className={`flex flex-col items-center gap-1.5 p-3 rounded-2xl text-xs text-center transition ${isCurrent(route, n) ? 'bg-accent/10 text-accent' : 'bg-white/5 text-ink hover:bg-white/10'}`}>
                                                <i className={`bi ${n.icon} text-xl`} aria-hidden="true" />{n.label}
                                            </a>
                                        ))}
                                    </div>
                                </section>
                            ))}
                        </div>
                        <div className="flex items-center justify-between gap-3 mt-5">
                            <span className="text-sm text-ink-muted"><i className="bi bi-translate mr-2" aria-hidden="true" />{t('language.title')}</span>
                            <LanguageToggle />
                        </div>
                        <button type="button" role="switch" aria-checked={projector} onClick={() => setProjectorMode(!projector)}
                                className={btn('subtle') + ' w-full mt-4 justify-between'}>
                            <span className="inline-flex items-center gap-2"><i className="bi bi-easel" aria-hidden="true" />{t('shell.projector')}</span>
                            <i className={`bi ${projector ? 'bi-toggle-on text-accent' : 'bi-toggle-off'} text-lg`} aria-hidden="true" />
                        </button>
                        <div className="flex gap-3 mt-4">
                            <button onClick={() => setDark(d => !d)} disabled={projector} className={btn('subtle') + ' flex-1'}>
                                <i className={`bi ${dark ? 'bi-sun' : 'bi-moon-stars'}`} />{dark ? t('shell.lightMode') : t('shell.darkMode')}
                            </button>
                            <button onClick={onLogout} className={BTN_BASE + ' ' + BTN_SIZES.md + ' flex-1 bg-rose/10 text-rose font-medium hover:bg-rose/15'}>
                                <i className="bi bi-box-arrow-right" />{t('shell.signOut')}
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
