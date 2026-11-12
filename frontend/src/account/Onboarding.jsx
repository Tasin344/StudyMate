import React, { useEffect, useState } from 'react';
import { EYEBROW, ICON_BTN, ProgressRing, btn, ui } from '../components/ui';
import { call } from './http';
import { t } from '../lib/i18n';

// First-run checklist on the dashboard.  The ticks come from real data
// (GET /api/account/onboarding/); dismissing it is stored on the account.
export function OnboardingCard() {
    const [status, setStatus] = useState(null);
    const [busy, setBusy] = useState('');

    useEffect(() => {
        let alive = true;
        call('GET', '/account/onboarding/').then(s => { if (alive) setStatus(s); }).catch(() => {});
        return () => { alive = false; };
    }, []);

    if (!status || !status.show) return null;
    const pct = Math.round((status.completed / status.total) * 100);
    const next = status.steps.find(s => !s.done);

    const dismiss = async () => {
        setBusy('dismiss');
        try {
            setStatus(await call('PATCH', '/account/onboarding/', { dismissed: true }));
            ui.toast(t('onboarding.checklistHiddenYouCanBring'), 'info');
        } catch (err) { ui.toast(err.message, 'error'); setBusy(''); }
    };

    const trySample = async () => {
        setBusy('sample');
        try {
            const res = await call('POST', '/account/sample-course/');
            ui.toast(res.created ? t('onboarding.sampleCourseReadyItsDocument') : t('onboarding.openingYourSampleCourse'), 'success');
            window.location.hash = `#/courses/${res.course.id}`;
        } catch (err) { ui.toast(err.message, 'error'); setBusy(''); }
    };

    return (
        <section aria-labelledby="onb-h" className="glass rounded-3xl p-5 md:p-6 relative overflow-hidden fade-in">
            <div className="absolute -top-24 -right-24 w-64 h-64 rounded-full bg-accent/10 blur-3xl pointer-events-none" aria-hidden="true" />
            <div className="relative flex items-start gap-4 sm:gap-5">
                <ProgressRing value={pct} size={72} stroke={7} label={t('onboarding.completedOfTotalGettingStarted', { completed: status.completed, total: status.total })}>
                    <span className="font-display text-lg font-semibold">{status.completed}/{status.total}</span>
                </ProgressRing>
                <div className="flex-1 min-w-0">
                    <p className={EYEBROW}>{t('onboarding.gettingStarted')}</p>
                    <h2 id="onb-h" className="font-display text-xl md:text-2xl font-semibold">{t('onboarding.setUpYourStudySpace')}</h2>
                    <p className="text-sm text-ink-muted mt-1">{next ? t('onboarding.nextStep', { step: next.label.toLowerCase() }) + ' ' : ''}{t('onboarding.intro')}</p>
                </div>
                <button type="button" onClick={dismiss} disabled={busy === 'dismiss'} aria-label={t('onboarding.dismissGettingStartedChecklist')} className={ICON_BTN + ' -mt-1 -mr-1'}>
                    <i className="bi bi-x-lg" />
                </button>
            </div>

            <ol className="relative grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-2 mt-5 stagger">
                {status.steps.map((step, i) => (
                    <li key={step.key} style={{ '--i': i }}>
                        <a href={step.href}
                           className={`lift flex items-start gap-3 p-3 rounded-2xl border transition h-full ${step.done ? 'bg-emerald/5 border-emerald/20' : 'bg-white/5 border-white/10 hover:border-accent/40'}`}>
                            <span className={`w-8 h-8 shrink-0 rounded-full flex items-center justify-center ${step.done ? 'bg-emerald/15 text-emerald' : 'bg-white/5 text-ink-muted'}`} aria-hidden="true">
                                {step.done ? <i className="bi bi-check-lg pop-in" /> : <span className="text-xs font-semibold">{i + 1}</span>}
                            </span>
                            <span className="min-w-0">
                                <span className={`block text-sm font-medium ${step.done ? 'line-through decoration-emerald/50 text-ink-muted' : ''}`}>{step.label}{step.done && <span className="sr-only"> {t('onboarding.done')}</span>}</span>
                                <span className="block text-xs text-ink-muted mt-0.5">{step.description}</span>
                            </span>
                        </a>
                    </li>
                ))}
            </ol>

            <div className="relative flex flex-col sm:flex-row sm:items-center gap-3 justify-between mt-5 pt-4 border-t border-white/5">
                <p className="text-sm text-ink-muted">{t('onboarding.noMaterialAtHandExplore')}</p>
                {status.sample_course ? (
                    <a href={`#/courses/${status.sample_course.id}`} className={btn('ghost', 'sm')}><i className="bi bi-journal-richtext" />{t('onboarding.openSampleCourse')}</a>
                ) : (
                    <button type="button" onClick={trySample} disabled={busy === 'sample'} className={btn('ai', 'sm')}>
                        <i className="bi bi-magic" />{busy === 'sample' ? t('common.creating') : t('onboarding.tryASampleCourse')}
                    </button>
                )}
            </div>
        </section>
    );
}
