// Classmate study, student side (#/study and #/study/<id>): the consent page,
// the pre-test, the status page (days left, post-test when due, withdraw).
import React, { useCallback, useEffect, useState } from 'react';
import { EYEBROW, EmptyState, H1, LoadingSkeleton, Markdown, btn, ui } from '../components/ui';
import { API } from '../lib/api';
import { fmtNum, getLanguage, locale, t } from '../lib/i18n';
import { loadStudyArm } from './arm';
import { TestRunner } from './TestRunner';

const consentText = (study) => (study.consent_text && (study.consent_text[getLanguage()] || study.consent_text.en)) || '';

function Header({ study }) {
    return (
        <header>
            <p className={EYEBROW}>{t('research.eyebrow')}</p>
            <h1 className={H1}>{study ? study.title : t('research.listTitle')}</h1>
            <p className="text-ink-muted mt-2">{study && study.description ? study.description : t('research.intro')}</p>
        </header>
    );
}

function Facts({ study }) {
    return (
        <ul className="flex flex-wrap gap-2 text-sm" aria-label={t('research.factsLabel')}>
            <li className="px-3 py-1.5 rounded-full bg-white/5 border border-white/10"><i className="bi bi-calendar-week mr-1.5 text-accent" aria-hidden="true" />{t('research.factDays', { count: study.duration_days })}</li>
            <li className="px-3 py-1.5 rounded-full bg-white/5 border border-white/10"><i className="bi bi-ui-checks mr-1.5 text-accent" aria-hidden="true" />{t('research.factTests', { count: study.test_size })}</li>
            <li className="px-3 py-1.5 rounded-full bg-white/5 border border-white/10"><i className="bi bi-shield-lock mr-1.5 text-accent" aria-hidden="true" />{t('research.factPrivate')}</li>
        </ul>
    );
}

function ConsentView({ study, onJoined }) {
    const [agreed, setAgreed] = useState(false);
    const [busy, setBusy] = useState(false);
    const blocked = !study.eligible;
    const reason = !study.accepting ? 'closed' : study.ineligible_reason;

    const join = async () => {
        setBusy(true);
        try {
            const result = await API.post('/research/enroll/', { study: study.id, consent: true });
            ui.toast(t('research.joined'), 'success');
            onJoined(result);
        } catch {
            ui.toast(t('research.joinFailed'), 'error');
            setBusy(false);
        }
    };

    return (
        <div className="space-y-5">
            <Facts study={study} />
            <section className="glass rounded-3xl p-5 md:p-6" aria-labelledby="consent-h">
                <h2 id="consent-h" className="font-display text-xl font-semibold">{t('research.consentTitle')}</h2>
                <p className="text-xs text-ink-muted mt-1">{t('research.consentVersion', { version: study.consent_version })}</p>
                <div className="mt-4 max-h-[28rem] overflow-y-auto pr-1 text-sm leading-relaxed" tabIndex={0} aria-label={t('research.consentTitle')}>
                    <Markdown text={consentText(study)} />
                </div>
            </section>
            {blocked ? (
                <div role="status" className="glass rounded-3xl p-5 border border-white/10">
                    <p className="font-medium"><i className="bi bi-info-circle mr-2 text-accent" aria-hidden="true" />{t(`research.ineligible.${reason || 'closed'}`)}</p>
                    {reason === 'no_course' && <a href="#/courses" className={`${btn('ghost', 'sm')} mt-3`}>{t('research.goToCourses')}</a>}
                </div>
            ) : (
                <div className="glass rounded-3xl p-5 space-y-4">
                    <label htmlFor="study-consent" className="flex items-start gap-3 cursor-pointer">
                        <input id="study-consent" type="checkbox" className="mt-1 w-4 h-4 shrink-0 accent-accent" checked={agreed} onChange={e => setAgreed(e.target.checked)} />
                        <span>{t('research.consentCheckbox')}</span>
                    </label>
                    <div className="flex flex-wrap gap-3">
                        <button type="button" className={btn('primary')} disabled={!agreed || busy} onClick={join}>
                            <i className="bi bi-person-check" aria-hidden="true" />{busy ? t('research.joining') : t('research.join')}
                        </button>
                        <a href="#/" className={btn('ghost')}>{t('research.notNow')}</a>
                    </div>
                </div>
            )}
        </div>
    );
}

function StatusCard({ icon, tone = 'accent', title, children }) {
    return (
        <section className="glass rounded-3xl p-5 md:p-6 fade-in" aria-labelledby="study-status-h">
            <div className="flex items-start gap-4">
                <span className={`w-12 h-12 shrink-0 rounded-2xl flex items-center justify-center ${tone === 'emerald' ? 'bg-emerald/15 text-emerald' : 'bg-accent/15 text-accent'}`}>
                    <i className={`bi ${icon} text-xl`} aria-hidden="true" />
                </span>
                <div className="min-w-0 flex-1">
                    <h2 id="study-status-h" className="font-display text-xl md:text-2xl font-semibold">{title}</h2>
                    <div className="text-ink-muted mt-1 space-y-3">{children}</div>
                </div>
            </div>
        </section>
    );
}

function EnrolledView({ study, onChanged }) {
    const enrollment = study.enrollment;
    const [test, setTest] = useState(null);
    const [busy, setBusy] = useState(false);
    const state = enrollment.state;
    const testId = state === 'pretest' ? enrollment.pre_assessment : state === 'posttest' ? enrollment.post_assessment : null;

    useEffect(() => {
        let alive = true;
        setTest(null);
        if (testId) API.get(`/research/assessments/${testId}/`).then(d => { if (alive) setTest(d); }).catch(() => {});
        return () => { alive = false; };
    }, [testId]);

    const startPost = async () => {
        setBusy(true);
        try { setTest(await API.post(`/research/studies/${study.id}/post-test/`, {})); } catch { ui.toast(t('research.postFailed'), 'error'); }
        setBusy(false);
    };

    const submitted = (result) => {
        ui.toast(result.kind === 'pre' ? t('research.preDone') : t('research.postDone'), 'success');
        setTest(null);
        loadStudyArm(true);
        onChanged(result.study);
        window.scrollTo({ top: 0 });
    };

    const withdraw = async () => {
        const ok = await ui.confirm({ title: t('research.withdrawTitle'), body: t('research.withdrawBody'), confirmLabel: t('research.withdrawConfirm'), danger: true });
        if (!ok) return;
        try {
            const updated = await API.post('/research/withdraw/', { study: study.id });
            ui.toast(t('research.withdrawn'), 'success');
            loadStudyArm(true);
            onChanged(updated);
        } catch {
            ui.toast(t('research.withdrawFailed'), 'error');
        }
    };

    const leave = ['pretest', 'active', 'posttest'].includes(state) && (
        <button type="button" className={btn('danger', 'sm')} onClick={withdraw}><i className="bi bi-box-arrow-left" aria-hidden="true" />{t('research.withdraw')}</button>
    );

    let body;
    if (test && test.items && test.items.length) {
        body = (
            <div className="space-y-4">
                <StatusCard icon="bi-ui-checks" title={test.kind === 'pre' ? t('research.preTitle') : t('research.postTitle')}>
                    <p>{t('research.testIntro')}</p>
                </StatusCard>
                <TestRunner test={test} onSubmitted={submitted} />
            </div>
        );
    } else if (state === 'pretest' || (state === 'posttest' && testId)) {
        body = <LoadingSkeleton />;
    } else if (state === 'active') {
        body = (
            <StatusCard icon="bi-hourglass-split" title={t('research.activeTitle')}>
                <p>{t('research.activeText', { count: enrollment.days_left || 0 })}</p>
                {enrollment.post_due_at && <p className="text-sm">{t('research.postDueOn', { date: new Date(enrollment.post_due_at).toLocaleDateString(locale(), { dateStyle: 'medium' }) })}</p>}
                <p className="text-sm">{t('research.preScore', { score: fmtNum(Math.round(enrollment.pre_score || 0)) })}</p>
            </StatusCard>
        );
    } else if (state === 'posttest') {
        body = (
            <StatusCard icon="bi-flag" title={t('research.postReadyTitle')}>
                <p>{t('research.postReadyText')}</p>
                <button type="button" className={btn('primary')} onClick={startPost} disabled={busy}><i className="bi bi-play-fill" aria-hidden="true" />{t('research.startPost')}</button>
            </StatusCard>
        );
    } else if (state === 'completed') {
        body = (
            <StatusCard icon="bi-patch-check" tone="emerald" title={t('research.completedTitle')}>
                <p>{t('research.completedText')}</p>
                <p className="text-sm">{t('research.bothScores', { pre: fmtNum(Math.round(enrollment.pre_score || 0)), post: fmtNum(Math.round(enrollment.post_score || 0)) })}</p>
            </StatusCard>
        );
    } else if (state === 'withdrawn') {
        body = <StatusCard icon="bi-trash3" title={t('research.withdrawnTitle')}><p>{t('research.withdrawnText')}</p></StatusCard>;
    } else {
        body = <StatusCard icon="bi-door-closed" title={t('research.closedTitle')}><p>{t('research.closedText')}</p></StatusCard>;
    }

    return (
        <div className="space-y-5">
            {body}
            <details className="glass rounded-3xl p-5">
                <summary className="cursor-pointer font-medium">{t('research.readConsentAgain', { version: enrollment.consent_version })}</summary>
                <div className="mt-3 text-sm leading-relaxed"><Markdown text={consentText(study)} /></div>
            </details>
            {leave && <div className="flex justify-end">{leave}</div>}
        </div>
    );
}

export function StudyPage({ studyId }) {
    const [study, setStudy] = useState(undefined);
    const load = useCallback(() => {
        API.get(`/research/studies/${studyId}/`).then(setStudy).catch(() => setStudy(null));
    }, [studyId]);
    useEffect(() => { load(); }, [load]);

    if (study === undefined) return <LoadingSkeleton />;
    if (study === null) {
        return (
            <div className="space-y-6 page-enter">
                <Header />
                <EmptyState icon="bi-clipboard2-x" title={t('research.notFound')} desc={t('research.notFoundDesc')}
                            action={<a href="#/study" className={btn('ghost')}>{t('research.allStudies')}</a>} />
            </div>
        );
    }
    const joined = (result) => { setStudy(result.study); };
    return (
        <div className="space-y-6 page-enter max-w-3xl">
            <Header study={study} />
            {study.enrollment
                ? <EnrolledView study={study} onChanged={setStudy} />
                : <ConsentView study={study} onJoined={joined} />}
        </div>
    );
}

const STATE_KEY = {
    pretest: 'research.state.pretest', active: 'research.state.active', posttest: 'research.state.posttest',
    completed: 'research.state.completed', withdrawn: 'research.state.withdrawn', closed: 'research.state.closed',
};

export function StudyListPage() {
    const [rows, setRows] = useState(null);
    useEffect(() => {
        let alive = true;
        API.get('/research/studies/active/').then(d => { if (alive) setRows(d.results || []); }).catch(() => { if (alive) setRows([]); });
        return () => { alive = false; };
    }, []);
    if (rows === null) return <LoadingSkeleton />;
    return (
        <div className="space-y-6 page-enter">
            <Header />
            {rows.length === 0 ? (
                <EmptyState icon="bi-clipboard2-pulse" title={t('research.noStudies')} desc={t('research.noStudiesDesc')} />
            ) : (
                <ul className="grid gap-4 md:grid-cols-2 stagger">
                    {rows.map((study, i) => (
                        <li key={study.id} style={{ '--i': i }}>
                            <a href={`#/study/${study.id}`} className="glass rounded-3xl p-5 lift block">
                                <p className={EYEBROW}>{study.enrollment ? t(STATE_KEY[study.enrollment.state] || 'research.state.closed') : t('research.state.open')}</p>
                                <h2 className="font-display text-xl font-semibold mt-1">{study.title}</h2>
                                {study.description && <p className="text-sm text-ink-muted mt-1">{study.description}</p>}
                            </a>
                        </li>
                    ))}
                </ul>
            )}
        </div>
    );
}
