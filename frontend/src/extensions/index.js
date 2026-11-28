// Merges the extension slots of every feature area.
import * as accounts from './accounts';
import * as staff from './staff';
import * as aiLimits from './aiLimits';
import * as planner from './planner';
import * as notifications from './notifications';
import * as learning from './learning';
import * as infra from './infra';
import * as research from './research';
import * as leaderboard from './leaderboard';

const all = [accounts, staff, aiLimits, planner, notifications, learning, infra, research, leaderboard];
const pick = (key) => all.flatMap((m) => m[key] || []);

export const extensionRoutes = pick('routes');
export const extensionNav = pick('nav');
export const extensionHeaderItems = pick('headerItems');
export const extensionGlobals = pick('globals');
export function initExtensions() {
    for (const m of all) {
        try { if (typeof m.init === 'function') m.init(); } catch (e) { console.error('extension init failed', e); }
    }
}
