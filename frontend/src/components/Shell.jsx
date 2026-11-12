import { extensionHeaderItems, extensionNav } from '../extensions';
import React, { useState, useEffect, useRef } from 'react';
import { Avatar, BTN_BASE, BTN_SIZES, Logo, btn } from './ui';
import { useHashRoute } from '../lib/hooks';

export const NAV_PRIMARY = [
    { path: '#/', icon: 'bi-grid-1x2', label: 'Dashboard', short: 'Home' },
    { path: '#/courses', icon: 'bi-journal-bookmark', label: 'Courses' },
    { path: '#/quizzes', icon: 'bi-patch-question', label: 'Quizzes' },
    { path: '#/chat', icon: 'bi-stars', label: 'Tutor' },
    { path: '#/planner', icon: 'bi-calendar-check', label: 'Planner' },
    { path: '#/documents', icon: 'bi-collection', label: 'Library' },
    { path: '#/analytics', icon: 'bi-graph-up', label: 'Analytics' },
];

export const NAV_MOBILE = ['#/', '#/courses', '#/chat', '#/planner'];

export const NAV_MORE = [
    { path: '#/quizzes', icon: 'bi-patch-question', label: 'Quizzes' },
    { path: '#/review', icon: 'bi-layers', label: 'Flashcards' },
    { path: '#/documents', icon: 'bi-collection', label: 'Library' },
    { path: '#/analytics', icon: 'bi-graph-up', label: 'Analytics' },
    { path: '#/knowledge-map', icon: 'bi-diagram-3', label: 'Knowledge map' },
    { path: '#/profile', icon: 'bi-person-circle', label: 'Profile' },
];

export const isActive = (route, path) => (path === '#/' ? (route === '#/' || route === '#' || route === '') : (route === path || route.startsWith(path + '/')));

export function Shell({ user, onLogout, children }) {
    const { route } = useHashRoute();
    const [dark, setDark] = useState(() => localStorage.getItem('sm_theme') !== 'light');
    const [menuOpen, setMenuOpen] = useState(false);
    const [moreOpen, setMoreOpen] = useState(false);
    const menuRef = useRef(null);

    useEffect(() => {
        document.documentElement.classList.toggle('dark', dark);
        document.documentElement.classList.toggle('light', !dark);
        localStorage.setItem('sm_theme', dark ? 'dark' : 'light');
        // Page colours come from styles.css (`body` / `.light body`), never inline styles.
        document.body.style.removeProperty('background');
        document.body.style.removeProperty('color');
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
    const extNav = extensionNav.filter(n => !n.staffOnly || (user && user.is_staff));
    const moreItems = NAV_MORE.concat(extNav);
    const moreActive = moreItems.some(n => isActive(route, n.path)) && !NAV_MOBILE.some(p => isActive(route, p));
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
                        {extensionHeaderItems.map((H, i) => <H key={i} user={user} />)}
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
                                    {[['#/profile', 'bi-person-circle', 'Profile'], ['#/review', 'bi-layers', 'Flashcard review'], ['#/knowledge-map', 'bi-diagram-3', 'Knowledge map']].concat(extNav.map(n => [n.path, n.icon, n.label])).map(([href, icon, label]) => (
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
            <nav aria-label="Primary" className="bottom-nav fixed bottom-0 inset-x-0 z-50 glass border-t border-white/5 lg:hidden pb-[env(safe-area-inset-bottom)]">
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
                            {moreItems.map(n => (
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
