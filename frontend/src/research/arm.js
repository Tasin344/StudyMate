// The classmate study's arm switch (docs/research/protocol.md).
//
// GET /api/research/me/ says whether the signed-in student is studying in the
// 'repair' arm, the 'control' arm or neither (null: the normal app).  The
// value is fetched once per signed-in user and shared by every component;
// ``undefined`` means "not known yet", so arm-specific cards wait instead of
// flashing the wrong version.
import { useEffect, useState } from 'react';
import { setNavFlag } from '../components/navigation';
import { API } from '../lib/api';

let current;          // undefined until loaded, then 'repair' | 'control' | null
let pending = null;
const listeners = new Set();

function publish(arm) {
    current = arm;
    listeners.forEach(fn => fn(arm));
    return arm;
}

/** Fetch the arm (once; ``force`` asks the server again, e.g. after joining or leaving a study). */
export function loadStudyArm(force = false) {
    if (!pending || force) {
        pending = API.get('/research/me/').then(d => {
            setNavFlag('studies', d && d.open); // "Studies" in the menu only when there is one to see
            return (d && d.arm) || null;
        }, () => null).then(publish);
    }
    return pending;
}

export function resetStudyArm() {
    pending = null;
    setNavFlag('studies', false);
    publish(undefined);
}

/** The current student's arm: 'repair' | 'control' | null, or undefined while loading. */
export function useStudyArm() {
    const [arm, setArm] = useState(current);
    useEffect(() => {
        listeners.add(setArm);
        loadStudyArm().then(setArm);
        return () => { listeners.delete(setArm); };
    }, []);
    return arm;
}
