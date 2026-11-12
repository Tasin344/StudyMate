// Extension slot: Learning (reader, sharing, groups).
// The app shell merges these exports (see ./index.js):
//   routes:      [{ path: 'segment', render: ({ seg, user, setUser }) => <Page/> }]  -> #/segment/...
//   nav:         [{ path: '#/segment', icon: 'bi-…', label: '…', staffOnly?: bool }]  -> More sheet + account menu
//   headerItems: [Component]  rendered in the top bar (receives { user })
//   globals:     [Component]  rendered once inside the signed-in app (receives { user, setUser })
//   init():      optional, called once before the first render
import React, { Suspense, lazy } from 'react';
import { LoadingSkeleton, NotFoundPage } from '../components/ui';

// pdf.js is large: load the reader only when a document is opened.
const ReaderPage = lazy(() => import('../learning/Reader').then(m => ({ default: m.ReaderPage })));

export const routes = [
    { path: 'read', render: ({ seg }) => (seg[1]
        ? <Suspense fallback={<LoadingSkeleton />}><ReaderPage key={seg[1]} docId={seg[1]} /></Suspense>
        : <NotFoundPage />) },
];
export const nav = [];
export const headerItems = [];
export const globals = [];
export function init() {}
