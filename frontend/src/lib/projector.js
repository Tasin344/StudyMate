// Projector mode: the light theme with stronger colours, no see-through panels and 12.5% larger
// text, for presenting on a projector in a lit room (where a dark page's contrast collapses: see
// docs/superpowers/plans/2026-11-21-design-pass.md). Kept in localStorage; `?projector=1` (or 0)
// in the address switches it, and Alt+Shift+P toggles it while presenting.
import { useEffect, useState } from 'react';

const KEY = 'sm_projector';
const listeners = new Set();

export function projectorOn() {
    try { return window.localStorage.getItem(KEY) === '1'; } catch { return false; }
}

export function applyProjector(on = projectorOn()) {
    document.documentElement.classList.toggle('projector', on);
    if (on) { document.documentElement.classList.add('light'); document.documentElement.classList.remove('dark'); }
    else {
        let light = false;
        try { light = window.localStorage.getItem('sm_theme') === 'light'; } catch { /* keep dark */ }
        document.documentElement.classList.toggle('light', light);
        document.documentElement.classList.toggle('dark', !light);
    }
}

export function setProjector(on) {
    try { window.localStorage.setItem(KEY, on ? '1' : '0'); } catch { /* private mode: this page only */ }
    applyProjector(on);
    listeners.forEach(fn => fn(on));
}

/** Before the first render: the address may switch it (?projector=1 / 0), and the shortcut. */
export function initProjector() {
    const match = /[?&]projector=([01])\b/.exec(window.location.hash + window.location.search);
    if (match) { try { window.localStorage.setItem(KEY, match[1]); } catch { /* ignore */ } }
    applyProjector();
    window.addEventListener('keydown', (e) => {
        if (e.altKey && e.shiftKey && (e.key === 'P' || e.key === 'p' || e.code === 'KeyP')) { e.preventDefault(); setProjector(!projectorOn()); }
    });
}

export function useProjector() {
    const [on, setOn] = useState(projectorOn);
    useEffect(() => { listeners.add(setOn); return () => listeners.delete(setOn); }, []);
    return [on, setProjector];
}
