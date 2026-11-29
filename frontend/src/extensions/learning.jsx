// Extension slot: Learning (reader, sharing, groups).
// The app shell merges these exports (see ./index.js):
//   routes:      [{ path: 'segment', render: ({ seg, user, setUser }) => <Page/> }]  -> #/segment/...
//   nav:         [{ path: '#/segment', icon: 'bi-…', label: '…', group?: 'learn'|'practise'|'plan', hint?, order?, staffOnly?: bool }]
//                -> Study tools panel + More sheet (with a group) or the account menu (without); see components/navigation.js
//   headerItems: [Component]  rendered in the top bar (receives { user })
//   globals:     [Component]  rendered once inside the signed-in app (receives { user, setUser })
//   init():      optional, called once before the first render
import React, { Suspense, lazy } from 'react';
import { LoadingSkeleton, NotFoundPage, ui } from '../components/ui';
import { OfflineReviewSync } from '../learning/offlineReview';
import { PendingShareRedirect, SharedPage } from '../learning/sharing';
import { GroupDetailPage, GroupsPage } from '../learning/groups';
import { RepairPage } from '../learner/Repair';
import { t } from '../lib/i18n';

// pdf.js is large: load the reader only when a document is opened.
const ReaderPage = lazy(() => import('../learning/Reader').then(m => ({ default: m.ReaderPage })));
// Teach-back mode (#/teach/<concept>) loads on first use.
const TeachBackPage = lazy(() => import('../teachback/TeachBack').then(m => ({ default: m.TeachBackPage })));
// The past-paper exam forecast (#/forecast/<course>) loads on first use.
const ForecastPage = lazy(() => import('../forecast/Forecast').then(m => ({ default: m.ForecastPage })));
// The viva simulator (#/viva, #/viva/<session>) loads on first use.
const VivaPage = lazy(() => import('../viva/Viva').then(m => ({ default: m.VivaPage })));
const WatchPlanPage = lazy(() => import('../watch/WatchPlan').then(m => ({ default: m.WatchPlanPage })));
const MarkingPage = lazy(() => import('../marking/Marking').then(m => ({ default: m.MarkingPage })));
const COURSE_ID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export const routes = [
    { path: 'read', render: ({ seg }) => (seg[1]
        ? <Suspense fallback={<LoadingSkeleton />}><ReaderPage key={seg[1]} docId={seg[1]} /></Suspense>
        : <NotFoundPage />) },
    // Public: the preview works signed out; signing in returns here to import.
    { path: 'shared', public: true, render: ({ seg, user }) => (seg[1] ? <SharedPage key={seg[1]} token={seg[1]} user={user} /> : <NotFoundPage />) },
    { path: 'groups', render: ({ seg }) => (seg[1] ? <GroupDetailPage key={seg[1]} groupId={seg[1]} /> : <GroupsPage />) },
    // A five-minute repair session on one concept of the learner model.
    { path: 'repair', render: ({ seg }) => (/^\d+$/.test(seg[1] || '') ? <RepairPage key={seg[1]} conceptId={seg[1]} /> : <NotFoundPage />) },
    // Teach-back: the student explains a concept, StudyMate checks the explanation.
    { path: 'teach', render: ({ seg }) => (/^\d+$/.test(seg[1] || '')
        ? <Suspense fallback={<LoadingSkeleton />}><TeachBackPage key={seg[1]} conceptId={seg[1]} /></Suspense>
        : <NotFoundPage />) },
    // Exam forecast: past papers -> concepts likely to cost marks (#/forecast picks a course).
    { path: 'forecast', render: ({ seg }) => (!seg[1] || COURSE_ID.test(seg[1])
        ? <Suspense fallback={<LoadingSkeleton />}><ForecastPage key={seg[1] || 'any'} courseId={seg[1] || ''} /></Suspense>
        : <NotFoundPage />) },
    // Viva simulator: a rehearsed oral exam (#/viva sets one up, #/viva/<session> is the exam room).
    { path: 'viva', render: ({ seg }) => (!seg[1] || /^\d+$/.test(seg[1])
        ? <Suspense fallback={<LoadingSkeleton />}><VivaPage key={seg[1] || 'setup'} sessionId={seg[1] || ''} /></Suspense>
        : <NotFoundPage />) },
    // Watch plan: a few videos for what costs the student marks (#/watch picks a course).
    { path: 'watch', render: ({ seg }) => (!seg[1] || COURSE_ID.test(seg[1])
        ? <Suspense fallback={<LoadingSkeleton />}><WatchPlanPage key={seg[1] || 'any'} courseId={seg[1] || ''} /></Suspense>
        : <NotFoundPage />) },
    // Answer marking: a written answer (photo or typed) marked out of its question's marks (#/mark picks a course).
    { path: 'mark', render: ({ seg }) => (!seg[1] || COURSE_ID.test(seg[1])
        ? <Suspense fallback={<LoadingSkeleton />}><MarkingPage key={seg[1] || 'any'} courseId={seg[1] || ''} /></Suspense>
        : <NotFoundPage />) },
];
export const nav = [
    { group: 'practise', order: 4, path: '#/groups', icon: 'bi-people', get label() { return t('common.studyGroups'); }, get hint() { return t('nav.hint.groups'); } },
    { group: 'plan', order: 3, path: '#/forecast', icon: 'bi-graph-up-arrow', get label() { return t('forecast.nav'); }, get hint() { return t('nav.hint.forecast'); } },
    // Course tools: reached from the course page's tool tiles, not from the menus.
    { group: 'practise', order: 2.5, within: '#/courses', path: '#/mark', icon: 'bi-pen', get label() { return t('marking.nav'); }, get hint() { return t('nav.hint.marking'); } },
    { group: 'practise', order: 3, path: '#/viva', icon: 'bi-mic', get label() { return t('viva.nav'); }, get hint() { return t('nav.hint.viva'); } },
    { group: 'learn', order: 5, within: '#/courses', path: '#/watch', icon: 'bi-play-btn', get label() { return t('watch.nav'); }, get hint() { return t('nav.hint.watch'); } },
];
export const headerItems = [];
const announceSynced = (n) => ui.toast(t('nav.syncedCountOfflineReviews', { count: n }), 'success');
function OfflineReviewGlobal({ user }) { return <OfflineReviewSync user={user} notifySynced={announceSynced} />; }
export const globals = [OfflineReviewGlobal, PendingShareRedirect];
// lib/api.js sends every 401 to #/login, and a signed-out visitor's first
// request (the auth probe) answers 401.  A share link must stay on its public
// preview, so that one redirect right after loading is undone (the same guard
// the account and unsubscribe pages use).
export function init() {
    const initial = window.location.hash;
    if (initial.replace(/^#\/?/, '').split(/[/?]/)[0] !== 'shared') return;
    const loadedAt = Date.now();
    const onChange = () => {
        window.removeEventListener('hashchange', onChange);
        if (window.location.hash === '#/login' && Date.now() - loadedAt < 15000) {
            window.history.replaceState(null, '', initial);
            window.dispatchEvent(new HashChangeEvent('hashchange'));
        }
    };
    window.addEventListener('hashchange', onChange);
}
