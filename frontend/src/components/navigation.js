// The app's destinations, grouped - one source for the desktop header, the
// "Study tools" panel, the account menu and the phone's bottom bar + More sheet.
//
//   DAILY    one click everywhere: the header (desktop) and the bottom bar (phones).
//   GROUPS   every study destination by what the student is doing - Learn, Practise,
//            Plan & exams. Desktop: the "Study tools" panel (the whole map, daily ones
//            included); phones: sections of the More sheet (without the bottom-bar ones).
//   account  everything about the account: the avatar menu and the sheet's last section.
//
//   ADMIN    staff accounts run the platform instead of studying: their header and bottom bar
//            list the admin console's sections (ADMIN_SECTIONS), and #/ opens the console.
//
// Extension nav entries (src/extensions/*.jsx) name their group with `group`; without
// one they belong to the account. `staffOnly` entries are only shown to staff, `studentOnly`
// ones only to students; entries with a `flag` only while that flag is on (setNavFlag, e.g.
// 'studies' from research/arm.js).
// Entries with `within` (a daily destination's path) are pages reached from inside that page -
// course tools from the course page's tool tiles, study plans from the planner: they stay out of
// the menus (a short Study tools panel), and the page they live in shows as current while open.
import { useEffect, useState } from 'react';
import { t } from '../lib/i18n';

const flags = {};
const listeners = new Set();

/** Turn a nav flag on or off (every Shell re-renders its menus). */
export function setNavFlag(key, value) {
    if (flags[key] === !!value) return;
    flags[key] = !!value;
    listeners.forEach(fn => fn({ ...flags }));
}

export function useNavFlags() {
    const [current, setCurrent] = useState(() => ({ ...flags }));
    useEffect(() => {
        listeners.add(setCurrent);
        setCurrent({ ...flags });
        return () => { listeners.delete(setCurrent); };
    }, []);
    return current;
}

// Counts on admin sections that need someone (open tickets, failed uploads), set by the console.
let badges = {};
const badgeListeners = new Set();

/** Set the admin sections' attention counts, e.g. { support: 3, documents: 0 }. */
export function setNavBadges(next) {
    badges = { ...next };
    badgeListeners.forEach(fn => fn(badges));
}

export function useNavBadges() {
    const [current, setCurrent] = useState(badges);
    useEffect(() => {
        badgeListeners.add(setCurrent);
        setCurrent(badges);
        return () => { badgeListeners.delete(setCurrent); };
    }, []);
    return current;
}

const adminPath = (id) => (id === 'overview' ? '#/admin' : `#/admin/${id}`);

/** The admin console's sections: the staff header, bottom bar (`bar`) and More sheet. */
export const ADMIN_SECTIONS = [
    { id: 'overview', icon: 'bi-speedometer2', bar: true, get label() { return t('nav.admin.overview'); } },
    { id: 'users', icon: 'bi-people', bar: true, get label() { return t('nav.admin.users'); } },
    { id: 'support', icon: 'bi-life-preserver', bar: true, get label() { return t('nav.admin.support'); } },
    { id: 'documents', icon: 'bi-file-earmark-text', bar: true, get label() { return t('nav.admin.documents'); } },
    { id: 'announcements', icon: 'bi-megaphone', get label() { return t('nav.admin.announcements'); } },
    { id: 'audit', icon: 'bi-journal-check', get label() { return t('nav.admin.audit'); } },
    { id: 'study', icon: 'bi-clipboard2-data', get label() { return t('research.staff.tab'); } },
].map(s => ({ ...s, path: adminPath(s.id) }));

/** Whether a nav entry is the current page (the console's overview also answers to #/admin/overview). */
export function isCurrent(route, n) {
    const r = route.split('?')[0];
    if (n.id === 'overview' && n.path === '#/admin') return r === '#/admin' || r === '#/admin/' || r === '#/admin/overview';
    if (n.path === '#/') return r === '#/' || r === '#' || r === '';
    return r === n.path || r.startsWith(n.path + '/');
}

export const GROUPS = [
    { key: 'learn', icon: 'bi-book', get label() { return t('nav.group.learn'); } },
    { key: 'practise', icon: 'bi-lightning-charge', get label() { return t('nav.group.practise'); } },
    { key: 'plan', icon: 'bi-calendar2-check', get label() { return t('nav.group.plan'); } },
];

export const DAILY = [
    { path: '#/', icon: 'bi-grid-1x2', get label() { return t('common.dashboard'); }, get short() { return t('shell.home'); } },
    { group: 'learn', order: 1, path: '#/courses', icon: 'bi-journal-bookmark', get label() { return t('common.courses'); }, get hint() { return t('nav.hint.courses'); } },
    { group: 'learn', order: 2, path: '#/chat', icon: 'bi-stars', get label() { return t('common.tutor'); }, get hint() { return t('nav.hint.tutor'); } },
    { group: 'plan', order: 1, path: '#/planner', icon: 'bi-calendar-check', get label() { return t('common.planner'); }, get hint() { return t('nav.hint.planner'); } },
];

const CORE = [
    { group: 'learn', order: 3, path: '#/documents', icon: 'bi-collection', get label() { return t('common.library'); }, get hint() { return t('nav.hint.library'); } },
    { group: 'learn', order: 4, path: '#/knowledge-map', icon: 'bi-diagram-3', get label() { return t('common.knowledgeMap'); }, get hint() { return t('nav.hint.map'); } },
    { group: 'practise', order: 1, path: '#/quizzes', icon: 'bi-patch-question', get label() { return t('common.quizzes'); }, get hint() { return t('nav.hint.quizzes'); } },
    { group: 'practise', order: 2, path: '#/review', icon: 'bi-layers', get label() { return t('common.flashcards'); }, get hint() { return t('nav.hint.flashcards'); } },
    { group: 'plan', order: 4, path: '#/analytics', icon: 'bi-graph-up', get label() { return t('common.analytics'); }, get hint() { return t('nav.hint.analytics'); } },
    { path: '#/profile', icon: 'bi-person-circle', get label() { return t('shell.profile'); } },
];

/** Items of a group sort by `order` (then as listed); account items keep their order. */
export function navFor(user, extensionNav, on = {}) {
    const staff = !!(user && user.is_staff);
    const all = DAILY.slice(1).concat(CORE, extensionNav)
        .filter(n => (!n.staffOnly || staff) && (!n.studentOnly || !staff) && (!n.flag || on[n.flag]))
        .map((n, i) => ({ n, i })).sort((a, b) => ((a.n.order ?? 99) - (b.n.order ?? 99)) || (a.i - b.i)).map(x => x.n);
    const items = all.filter(n => !n.within);
    const known = new Set(GROUPS.map(g => g.key));
    return {
        groups: GROUPS.map(g => ({ ...g, items: items.filter(n => n.group === g.key) })).filter(g => g.items.length),
        account: items.filter(n => !known.has(n.group)),
        within: all.filter(n => n.within),
    };
}

/** The daily destination a page lives in (e.g. '#/courses' on #/watch/<id>), or null. */
export function parentOf(route, within) {
    const hit = (within || []).find(n => isCurrent(route, n));
    return hit ? hit.within : null;
}
