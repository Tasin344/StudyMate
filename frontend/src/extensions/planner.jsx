// Extension slot: Planner extras.
// The app shell merges these exports (see ./index.js):
//   routes:      [{ path: 'segment', render: ({ seg, user, setUser }) => <Page/> }]  -> #/segment/...
//   nav:         [{ path: '#/segment', icon: 'bi-…', label: '…', staffOnly?: bool }]  -> More sheet + account menu
//   headerItems: [Component]  rendered in the top bar (receives { user })
//   globals:     [Component]  rendered once inside the signed-in app (receives { user, setUser })
//   init():      optional, called once before the first render
import React from 'react';
import { ExamPrepPage } from '../planner/ExamPrep';
import { t } from '../lib/i18n';

export const routes = [
    { path: 'exam-prep', render: ({ seg }) => <ExamPrepPage key={seg[1] || 'list'} planId={seg[1]} /> },
];
export const nav = [
    { path: '#/exam-prep', icon: 'bi-mortarboard', get label() { return t('common.examPrep'); } },
];
export const headerItems = [];
export const globals = [];
export function init() {}
