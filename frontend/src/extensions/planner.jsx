// Extension slot: Planner extras.
// The app shell merges these exports (see ./index.js):
//   routes:      [{ path: 'segment', render: ({ seg, user, setUser }) => <Page/> }]  -> #/segment/...
//   nav:         [{ path: '#/segment', icon: 'bi-…', label: '…', group?: 'learn'|'practise'|'plan', hint?, order?, staffOnly?: bool }]
//                -> Study tools panel + More sheet (with a group) or the account menu (without); see components/navigation.js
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
    // Study plans live in the planner (its "Today's study" card), not in the menus.
    { group: 'plan', order: 2, within: '#/planner', path: '#/exam-prep', icon: 'bi-mortarboard', get label() { return t('common.examPrep'); }, get hint() { return t('nav.hint.examPrep'); } },
];
export const headerItems = [];
export const globals = [];
export function init() {}
