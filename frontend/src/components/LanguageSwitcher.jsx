// Language switchers: a segmented radio group (Settings), a compact toggle (public
// pages, mobile sheet) and menu radios (desktop account menu).  Switching is instant;
// signed in, the choice is also saved to the profile (it steers tutor answers too).
import React from 'react';
import { LABEL, ui } from './ui';
import { LANGUAGES, setLanguage, t, useLanguage } from '../lib/i18n';

async function change(code) {
    try {
        await setLanguage(code);
    } catch {
        ui.toast(t('language.saveFailed'), 'error');
    }
}

/** Settings: an accessible segmented control built from native radio inputs. */
export function LanguageSwitcher({ name = 'sm-language', hideLegend = false }) {
    const lang = useLanguage();
    return (
        <fieldset>
            <legend className={hideLegend ? 'sr-only' : LABEL}>{t('language.title')}</legend>
            <div className="inline-flex flex-wrap gap-1 p-1 rounded-xl bg-white/5 border border-white/10">
                {LANGUAGES.map(l => (
                    <label key={l.code}
                           className={`cursor-pointer px-4 py-2 rounded-lg text-sm font-medium transition has-[:focus-visible]:ring-2 has-[:focus-visible]:ring-accent/60 ${lang === l.code ? 'bg-accent text-zinc-950' : 'text-ink-muted hover:text-ink hover:bg-white/5'}`}>
                        <input type="radio" name={name} value={l.code} checked={lang === l.code} onChange={() => change(l.code)} className="sr-only" />
                        <span lang={l.code}>{l.label}</span>
                    </label>
                ))}
            </div>
        </fieldset>
    );
}

/** Compact two-button toggle for the sign-in screens and the mobile sheet. */
export function LanguageToggle({ className = '' }) {
    const lang = useLanguage();
    return (
        <div role="group" aria-label={t('language.title')} className={`inline-flex items-center gap-0.5 p-0.5 rounded-lg bg-white/5 border border-white/10 ${className}`}>
            {LANGUAGES.map(l => (
                <button key={l.code} type="button" onClick={() => change(l.code)} aria-pressed={lang === l.code} lang={l.code}
                        className={`px-2.5 py-1 rounded-md text-xs font-medium transition ${lang === l.code ? 'bg-white/10 text-ink' : 'text-ink-muted hover:text-ink'}`}>
                    {l.label}
                </button>
            ))}
        </div>
    );
}

/** Menu radios for the desktop account menu (inside role="menu"). */
export function LanguageMenuItems() {
    const lang = useLanguage();
    return (
        <div role="group" aria-label={t('language.title')} className="flex items-center gap-2 px-3 py-2">
            <i className="bi bi-translate text-ink-muted" aria-hidden="true" />
            <div className="flex gap-1 p-0.5 rounded-lg bg-white/5">
                {LANGUAGES.map(l => (
                    <button key={l.code} type="button" role="menuitemradio" aria-checked={lang === l.code} onClick={() => change(l.code)} lang={l.code}
                            className={`px-2.5 py-1 rounded-md text-xs font-medium transition ${lang === l.code ? 'bg-white/10 text-ink' : 'text-ink-muted hover:text-ink'}`}>
                        {l.label}
                    </button>
                ))}
            </div>
        </div>
    );
}
