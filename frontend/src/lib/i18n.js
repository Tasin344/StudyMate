// ─── i18n ──────────────────────────────────────────────────────────────────────
// Tiny dependency-free translation layer.
//
//   t('dashboard.title')                      -> string from the active catalog
//   t('quizzes.cardsDue', { count: 3 })       -> "{count}" interpolation; numbers are
//                                                formatted for the active locale
//   en.json: { "one": "{count} card", "other": "{count} cards" }  -> plural forms
//                                                (Intl.PluralRules picks the form)
//   t('auth.accept', { terms: <a/> })          -> React elements as placeholder values
//                                                return a fragment (rich text)
//
// English is bundled; Bangla is loaded on demand (its own chunk).  Components that
// render translated text re-render on a language change because <App> subscribes
// with useLanguage(); memoised or detached components can call useT() themselves.
import React, { useSyncExternalStore } from 'react';
import en from '../locales/en.json';
import { API } from './api';

export const LANGUAGES = [
    { code: 'en', label: 'English', short: 'EN' },
    { code: 'bn', label: 'বাংলা', short: 'বাং' },
];
const SUPPORTED = new Set(LANGUAGES.map(l => l.code));
const STORAGE_KEY = 'sm_lang';
// Set when the visitor picks a language while signed out, so signing in keeps that choice.
const EXPLICIT_KEY = 'sm_lang_explicit';

const loaders = { bn: () => import('../locales/bn.json') };
const catalogs = { en };
let current = 'en';
let profileSink = null; // (user) => void, set by the signed-in app
const listeners = new Set();

const storage = {
    get(store, key) { try { return window[store].getItem(key); } catch { return null; } },
    set(store, key, value) { try { if (value === null) window[store].removeItem(key); else window[store].setItem(key, value); } catch { /* storage blocked */ } },
};

export const getLanguage = () => current;

/** BCP 47 locale for Intl: Bangla (Bangladesh) or the browser's English variant. */
export function locale(lang = current) {
    if (lang === 'bn') return 'bn-BD';
    const nav = (typeof navigator !== 'undefined' && navigator.language) || 'en';
    return /^en\b/i.test(nav) ? nav : 'en';
}

function lookup(catalog, key) {
    let node = catalog;
    for (const part of key.split('.')) {
        if (node === null || typeof node !== 'object') return undefined;
        node = node[part];
    }
    return node;
}

const PLURAL_FORMS = new Set(['zero', 'one', 'two', 'few', 'many', 'other']);
const isPlural = (v) => v && typeof v === 'object' && 'other' in v && Object.keys(v).every(k => PLURAL_FORMS.has(k));

const cache = new Map();
function cached(kind, loc, opts, make) {
    const id = kind + loc + JSON.stringify(opts || {});
    if (!cache.has(id)) cache.set(id, make());
    return cache.get(id);
}

/** Locale-aware number (Bengali digits in Bangla). */
export function fmtNum(n, opts) {
    const num = Number(n);
    if (n === null || n === undefined || n === '' || Number.isNaN(num)) return n === null || n === undefined ? '' : String(n);
    const options = opts || { maximumFractionDigits: 2, useGrouping: Math.abs(num) >= 10000 };
    return cached('n', locale(), options, () => new Intl.NumberFormat(locale(), options)).format(num);
}

function formatValue(v) {
    if (typeof v === 'number') return fmtNum(v);
    if (v === null || v === undefined) return '';
    return v;
}

/** Translate ``key``; ``vars`` fill ``{name}`` placeholders (``count`` also picks the plural form). */
export function t(key, vars) {
    let msg = lookup(catalogs[current], key);
    if (msg === undefined || (typeof msg === 'object' && !isPlural(msg))) msg = lookup(en, key);
    if (msg === undefined) {
        if (import.meta.env && import.meta.env.DEV) console.warn('i18n: missing key', key);
        return key;
    }
    if (isPlural(msg)) {
        const count = Number(vars && vars.count);
        const form = cached('p', locale(), null, () => new Intl.PluralRules(locale())).select(Number.isNaN(count) ? 0 : count);
        msg = msg[form] !== undefined ? msg[form] : msg.other;
    }
    if (!vars) return msg;
    let rich = false;
    const parts = msg.split(/(\{\w+\})/g).map((part) => {
        const m = /^\{(\w+)\}$/.exec(part);
        if (!m || !(m[1] in vars)) return part;
        const value = formatValue(vars[m[1]]);
        if (React.isValidElement(value)) rich = true;
        return value;
    });
    return rich ? React.createElement(React.Fragment, null, ...parts.filter(p => p !== '')) : parts.join('');
}

/** Translate a server enum value (``group.value``), falling back to the capitalised raw value. */
export function tEnum(group, value) {
    if (value === null || value === undefined || value === '') return '';
    const msg = lookup(catalogs[current], `enums.${group}.${value}`) ?? lookup(en, `enums.${group}.${value}`);
    if (typeof msg === 'string') return msg;
    const s = String(value).replace(/_/g, ' ');
    return s.charAt(0).toUpperCase() + s.slice(1);
}

function apply(lang) {
    current = lang;
    const root = document.documentElement;
    root.lang = lang === 'bn' ? 'bn' : 'en';
    root.dir = 'ltr';
    listeners.forEach(fn => fn());
}

async function ensureCatalog(lang) {
    if (catalogs[lang]) return catalogs[lang];
    const mod = await loaders[lang]();
    catalogs[lang] = mod.default || mod;
    return catalogs[lang];
}

/** Initial language before first render: saved choice, else the browser language. */
export async function initI18n() {
    const saved = storage.get('localStorage', STORAGE_KEY);
    const nav = (typeof navigator !== 'undefined' && navigator.language) || '';
    const lang = SUPPORTED.has(saved) ? saved : (/^bn\b/i.test(nav) ? 'bn' : 'en');
    try { await ensureCatalog(lang); apply(lang); } catch { apply('en'); }
}

/**
 * Switch the interface language now (no reload).  Persists to localStorage and,
 * when signed in, to the profile (``preferred_language`` also steers the tutor).
 */
export async function setLanguage(lang, { remote = true } = {}) {
    if (!SUPPORTED.has(lang)) return;
    await ensureCatalog(lang);
    storage.set('localStorage', STORAGE_KEY, lang);
    if (!profileSink) storage.set('sessionStorage', EXPLICIT_KEY, '1');
    if (lang !== current) apply(lang);
    if (remote && profileSink) {
        const sink = profileSink;
        const user = await API.patch('/auth/profile/', { preferred_language: lang });
        if (user) sink(user);
    }
}

/**
 * Called by the signed-in app with the profile.  The profile's language wins,
 * unless the visitor explicitly picked one on the sign-in screens in this tab:
 * then that choice is saved to the profile instead.
 */
export function bindProfile(user, setUser) {
    profileSink = user ? setUser : null;
    if (!user) return;
    const explicit = storage.get('sessionStorage', EXPLICIT_KEY);
    storage.set('sessionStorage', EXPLICIT_KEY, null);
    const pref = SUPPORTED.has(user.preferred_language) ? user.preferred_language : null;
    if (explicit && pref !== current) {
        setLanguage(current).catch(() => { /* kept locally; the profile is retried on the next switch */ });
    } else if (pref && pref !== current) {
        setLanguage(pref, { remote: false }).catch(() => { /* stays in the current language */ });
    }
}

function subscribe(fn) { listeners.add(fn); return () => listeners.delete(fn); }

/** Current language; re-renders the caller when it changes. */
export function useLanguage() {
    return useSyncExternalStore(subscribe, getLanguage, getLanguage);
}

/** ``t`` bound to a subscription, for components that do not re-render with <App>. */
export function useT() {
    useLanguage();
    return t;
}
