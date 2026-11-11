import React from 'react';
import { createRoot } from 'react-dom/client';
import './styles.css';
import { App, ErrorBoundary } from './App';
import { initExtensions } from './extensions';

// Capture the install prompt before React mounts; the shell shows the banner.
window.__deferredInstallPrompt = window.__deferredInstallPrompt || null;
window.addEventListener('beforeinstallprompt', (e) => { e.preventDefault(); window.__deferredInstallPrompt = e; });
window.addEventListener('appinstalled', () => { window.__deferredInstallPrompt = null; });

initExtensions();

// ─── Mount ─────────────────────────────────────────────────────────────────────
createRoot(document.getElementById('root')).render(
    <ErrorBoundary>
        <App />
    </ErrorBoundary>
);
