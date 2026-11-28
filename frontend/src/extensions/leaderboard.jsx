// Extension slot: the global leaderboard (#/leaderboard) - overall and per course.
// The app shell merges these exports (see ./index.js); the page loads on first use.
import React, { Suspense, lazy } from 'react';
import { LoadingSkeleton } from '../components/ui';
import { t } from '../lib/i18n';

const LeaderboardPage = lazy(() => import('../leaderboard/Leaderboard').then(m => ({ default: m.LeaderboardPage })));

export const routes = [
    { path: 'leaderboard', render: () => <Suspense fallback={<LoadingSkeleton />}><LeaderboardPage /></Suspense> },
];
export const nav = [
    { group: 'practise', order: 5, path: '#/leaderboard', icon: 'bi-trophy', studentOnly: true,
      get label() { return t('leaderboard.nav'); }, get hint() { return t('nav.hint.leaderboard'); } },
];
