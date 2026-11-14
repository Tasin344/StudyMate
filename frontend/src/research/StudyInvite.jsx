// Dashboard banner of the classmate study: an invitation while a study is
// recruiting and the student is eligible, or a reminder when their pre-test
// is unfinished or their post-test is due.  "Not now" hides an invitation on
// this device.
import React, { useEffect, useState } from 'react';
import { EYEBROW, ICON_BTN, btn } from '../components/ui';
import { API } from '../lib/api';
import { t } from '../lib/i18n';

const DISMISSED = 'sm_study_dismissed';

function dismissed() {
    try { return JSON.parse(window.localStorage.getItem(DISMISSED) || '[]'); } catch { return []; }
}

function pick(rows) {
    for (const study of rows) {
        const state = study.enrollment && study.enrollment.state;
        if (state === 'posttest') return { study, kind: 'post' };
        if (state === 'pretest') return { study, kind: 'pre' };
    }
    const hidden = dismissed();
    const open = rows.find(s => !s.enrollment && s.eligible && !hidden.includes(s.id));
    return open ? { study: open, kind: 'invite' } : null;
}

export function StudyInvite() {
    const [item, setItem] = useState(null);
    useEffect(() => {
        let alive = true;
        API.get('/research/studies/active/').then(d => { if (alive) setItem(pick(d.results || [])); }).catch(() => {});
        return () => { alive = false; };
    }, []);
    if (!item) return null;
    const { study, kind } = item;
    const hide = () => {
        window.localStorage.setItem(DISMISSED, JSON.stringify([...dismissed(), study.id]));
        setItem(null);
    };
    const title = kind === 'invite' ? t('research.invite.title', { title: study.title })
        : kind === 'pre' ? t('research.invite.preTitle') : t('research.invite.postTitle');
    const text = kind === 'invite' ? t('research.invite.text', { count: study.duration_days })
        : kind === 'pre' ? t('research.invite.preText') : t('research.invite.postText');
    return (
        <section className="glass rounded-3xl p-5 md:p-6 border border-accent/25 fade-in" aria-labelledby="study-invite-h">
            <div className="flex items-start gap-4">
                <span className="w-11 h-11 shrink-0 rounded-xl bg-accent/15 text-accent flex items-center justify-center"><i className="bi bi-clipboard2-pulse text-lg" aria-hidden="true" /></span>
                <div className="min-w-0 flex-1">
                    <p className={EYEBROW}>{t('research.eyebrow')}</p>
                    <h2 id="study-invite-h" className="font-display text-xl font-semibold mt-0.5">{title}</h2>
                    <p className="text-sm text-ink-muted mt-1">{text}</p>
                    <div className="flex flex-wrap gap-2 mt-4">
                        <a href={`#/study/${study.id}`} className={btn('primary', 'sm')}>
                            {kind === 'invite' ? t('research.invite.readMore') : kind === 'pre' ? t('research.invite.finishPre') : t('research.invite.takePost')}
                        </a>
                        {kind === 'invite' && <button type="button" className={btn('ghost', 'sm')} onClick={hide}>{t('research.notNow')}</button>}
                    </div>
                </div>
                {kind === 'invite' && (
                    <button type="button" className={ICON_BTN} onClick={hide} aria-label={t('research.invite.dismiss')}><i className="bi bi-x-lg" aria-hidden="true" /></button>
                )}
            </div>
        </section>
    );
}
