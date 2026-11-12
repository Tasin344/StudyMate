import React from 'react';
import { createRoot } from 'react-dom/client';
import './styles.css';
import { App, ErrorBoundary } from './App';
import { initExtensions } from './extensions';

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

initExtensions();

// ─── Mount ─────────────────────────────────────────────────────────────────────
createRoot(document.getElementById('root')).render(
    <ErrorBoundary>
        <App />
    </ErrorBoundary>
);
