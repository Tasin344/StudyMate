// #/how-we-measured (public): the technical numbers behind the landing page's
// "Measured, not promised", with their data sizes and caveats.  Every number is
// quoted from docs/evaluation/README.md (summary table, threats, limitations);
// update both together.
import React from 'react';
import { EYEBROW, H1 } from '../components/ui';
import { PublicFrame } from '../account/PublicFrame';
import { t } from '../lib/i18n';

const ROWS = ['check', 'bangla', 'forecast'];
const CAVEATS = ['authors', 'small', 'model', 'pilot'];

export function HowWeMeasuredPage({ user }) {
    return (
        <PublicFrame user={user} wide>
            <article className="space-y-8" data-testid="how-we-measured">
                <header>
                    <p className={EYEBROW}>{t('measured.eyebrow')}</p>
                    <h1 className={H1}>{t('measured.title')}</h1>
                    <p className="text-ink-muted mt-3 leading-relaxed">{t('measured.intro')}</p>
                </header>
                <div className="glass rounded-3xl p-5 sm:p-8 space-y-7">
                    {ROWS.map(k => (
                        <section key={k} aria-labelledby={`measured-${k}-h`} className="space-y-2">
                            <h2 id={`measured-${k}-h`} className="font-display text-xl sm:text-2xl font-semibold">{t(`measured.${k}.title`)}</h2>
                            <p className="text-sm sm:text-[15px] leading-relaxed">{t(`measured.${k}.result`)}</p>
                            <p className="text-xs text-ink-muted"><i className="bi bi-database mr-1.5" aria-hidden="true" />{t(`measured.${k}.data`)}</p>
                        </section>
                    ))}
                </div>
                <section aria-labelledby="measured-caveats-h" className="space-y-3">
                    <h2 id="measured-caveats-h" className="font-display text-xl sm:text-2xl font-semibold">{t('measured.caveatsTitle')}</h2>
                    <ul className="space-y-2 text-sm text-ink-muted leading-relaxed list-disc pl-5">
                        {CAVEATS.map(k => <li key={k}>{t(`measured.caveats.${k}`)}</li>)}
                    </ul>
                    <p className="text-xs text-ink-muted">{t('measured.source')}</p>
                </section>
                <a href="#/" className="inline-flex items-center gap-1.5 text-sm text-accent hover:underline">
                    <i className="bi bi-arrow-left" aria-hidden="true" />{t(user ? 'measured.backApp' : 'measured.backLanding')}
                </a>
            </article>
        </PublicFrame>
    );
}
