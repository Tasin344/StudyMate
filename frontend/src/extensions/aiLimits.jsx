// Extension slot: AI usage / quotas.
// The app shell merges these exports (see ./index.js):
//   routes:      [{ path: 'segment', render: ({ seg, user, setUser }) => <Page/> }]  -> #/segment/...
//   nav:         [{ path: '#/segment', icon: 'bi-…', label: '…', group?: 'learn'|'practise'|'plan', hint?, order?, staffOnly?: bool }]
//                -> Study tools panel + More sheet (with a group) or the account menu (without); see components/navigation.js
//   headerItems: [Component]  rendered in the top bar (receives { user })
//   globals:     [Component]  rendered once inside the signed-in app (receives { user, setUser })
//   init():      optional, called once before the first render
import React from 'react';

export const routes = [];
export const nav = [];
export const headerItems = [];
export const globals = [];
export function init() {}
