// Extension slot: the classmate study (apps/research, docs/research/protocol.md).
// The app shell merges these exports (see ./index.js):
//   routes:  #/study (studies the student can join or takes part in), #/study/<id> (consent, tests, status)
//   nav:     "Studies" in the More sheet / account menu, only while a study is open to the student
//   globals: keeps the study arm (repair / control / none) in step with the signed-in user
import React, { Suspense, lazy, useEffect } from 'react';
import { LoadingSkeleton } from '../components/ui';
import { t } from '../lib/i18n';
import { loadStudyArm, resetStudyArm } from '../research/arm';

const StudyPage = lazy(() => import('../research/StudyPage').then(m => ({ default: m.StudyPage })));
const StudyListPage = lazy(() => import('../research/StudyPage').then(m => ({ default: m.StudyListPage })));

export const routes = [
    { path: 'study', render: ({ seg }) => (
        <Suspense fallback={<LoadingSkeleton />}>
            {/^\d+$/.test(seg[1] || '') ? <StudyPage key={seg[1]} studyId={seg[1]} /> : <StudyListPage />}
        </Suspense>
    ) },
];
export const nav = [{ flag: 'studies', path: '#/study', icon: 'bi-clipboard2-pulse', get label() { return t('research.navLabel'); } }];
export const headerItems = [];

/** Reload the arm whenever a different user signs in (the arm is per student). */
function StudyArmSync({ user }) {
    const id = user && user.id;
    useEffect(() => {
        resetStudyArm();
        if (id) loadStudyArm(true);
    }, [id]);
    return null;
}
export const globals = [StudyArmSync];
