import React from 'react';
import { createRoot } from 'react-dom/client';
import './styles.css';
import { App, ErrorBoundary } from './App';
import { initExtensions } from './extensions';
import { initI18n } from './lib/i18n';
import { initProjector } from './lib/projector';

// Capture the install prompt before React mounts; the shell shows the banner.
window.__deferredInstallPrompt = window.__deferredInstallPrompt || null;
window.addEventListener('beforeinstallprompt', (e) => { e.preventDefault(); window.__deferredInstallPrompt = e; });
window.addEventListener('appinstalled', () => { window.__deferredInstallPrompt = null; });

// Apply the saved theme before the first paint (the shell keeps it in sync later),
// so light-mode users never see a dark flash and nothing is drawn with the wrong colours.
try {
    const light = localStorage.getItem('sm_theme') === 'light';
    document.documentElement.classList.toggle('light', light);
    document.documentElement.classList.toggle('dark', !light);
} catch { /* storage blocked: keep the default dark theme */ }
initProjector();  // after the theme: projector mode wins

// A tab opened before a new release asks for code files the release replaced ("Failed to fetch
// dynamically imported module"). Reload once to get the new release; never loop.
window.addEventListener('vite:preloadError', (event) => {
    try {
        const last = Number(sessionStorage.getItem('sm_chunk_reload')) || 0;
        if (Date.now() - last < 60000) return;  // reloaded a moment ago: let the error page show
        sessionStorage.setItem('sm_chunk_reload', String(Date.now()));
    } catch { /* storage blocked: still reload once */ }
    event.preventDefault();
    window.location.reload();
});

initExtensions();

// ─── Mount ─────────────────────────────────────────────────────────────────────
// The language (and its catalog) is settled before the first render, like the theme,
// so a Bangla user never sees English flash first; <html lang> is set by initI18n.
initI18n().finally(() => {
    createRoot(document.getElementById('root')).render(
        <ErrorBoundary>
            <App />
        </ErrorBoundary>
    );
});
