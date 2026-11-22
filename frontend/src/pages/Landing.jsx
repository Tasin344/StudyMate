// The public front page (#/ when signed out): what StudyMate is, what it does differently,
// and the measured numbers behind it. The example card is drawn with the app's own styles
// (not a screenshot) and labelled as an example.
import React from 'react';
import { LanguageToggle } from '../components/LanguageSwitcher';
import { Logo, btn } from '../components/ui';
import { t } from '../lib/i18n';

const FEATURES = [
    { key: 'risk', icon: 'bi-graph-up-arrow', tone: 'accent' },
    { key: 'cause', icon: 'bi-diagram-3', tone: 'accent' },
    { key: 'check', icon: 'bi-patch-check', tone: 'violet' },
    { key: 'bangla', icon: 'bi-translate', tone: 'violet' },
    { key: 'mark', icon: 'bi-pencil-square', tone: 'accent' },
    { key: 'offline', icon: 'bi-wifi-off', tone: 'emerald' },
];
const TONE = { accent: 'bg-accent/10 text-accent', violet: 'bg-violet/15 text-violet', emerald: 'bg-emerald/10 text-emerald' };

const EXAMPLE_ROWS = [
    { name: 'Light-dependent reactions', risk: 'high', marks: '4.3', share: 86, mastery: 32 },
    { name: 'Calvin cycle', risk: 'medium', marks: '3.2', share: 100, mastery: 56 },
    { name: 'Photolysis', risk: 'medium', marks: '2.6', share: 48, mastery: 25 },
];
const RISK_CLS = { high: 'bg-rose/15 text-rose-soft', medium: 'bg-amber-400/15 text-amber-300' };

export function ExampleCard({ caption = t('landing.example.caption') }) {
    return (
        <figure className="relative">
            <div className="absolute -inset-6 rounded-[2.5rem] bg-gradient-to-br from-accent/20 via-transparent to-violet/25 blur-2xl" aria-hidden="true" />
            <div className="relative glass rounded-3xl p-5 sm:p-6 shadow-2xl space-y-4" aria-hidden="true">
                <div className="flex items-center justify-between text-xs text-ink-muted">
                    <span className="font-mono tracking-widest text-accent">BIO 101</span>
                    <span>{t('landing.example.papers')}</span>
                </div>
                <p className="flex items-baseline gap-2 flex-wrap">
                    <span className="font-display text-6xl font-semibold text-rose-soft leading-none">29.2</span>
                    <span className="text-ink">{t('landing.example.atRisk')}</span>
                </p>
                <ul className="space-y-2.5">
                    {EXAMPLE_ROWS.map((row, i) => (
                        <li key={row.name} className="rounded-2xl bg-white/[0.04] border border-white/5 px-3.5 py-3 flex items-center gap-3">
                            <span className="w-7 h-7 shrink-0 rounded-lg bg-accent/10 text-accent font-mono text-xs flex items-center justify-center">{i + 1}</span>
                            <span className="min-w-0 flex-1">
                                <span className="flex items-center gap-2 flex-wrap">
                                    <span className="text-sm font-semibold">{row.name}</span>
                                    <span className={`text-[10px] font-semibold px-1.5 py-0.5 rounded ${RISK_CLS[row.risk]}`}>{t('forecast.risk.' + row.risk)}</span>
                                </span>
                                <span className="mt-1.5 grid grid-cols-2 gap-2">
                                    <span className="h-1.5 rounded-full bg-white/5 overflow-hidden"><span className="block h-full rounded-full bar-neutral" style={{ width: `${row.share}%` }} /></span>
                                    <span className="h-1.5 rounded-full bg-white/5 overflow-hidden"><span className={`block h-full rounded-full ${row.mastery < 40 ? 'bg-rose' : 'bg-accent'}`} style={{ width: `${row.mastery}%` }} /></span>
                                </span>
                            </span>
                            <span className="font-display text-xl font-semibold">{row.marks}</span>
                        </li>
                    ))}
                </ul>
                <div className="rounded-2xl border border-violet/25 bg-violet/10 px-4 py-3">
                    <p className="text-[11px] font-mono uppercase tracking-widest text-violet">{t('landing.example.causeEyebrow')}</p>
                    <p className="font-display text-lg font-semibold mt-1">{t('landing.example.cause')}</p>
                    <p className="text-xs text-ink-muted mt-1 flex items-center gap-1.5"><i className="bi bi-patch-check-fill text-emerald" />{t('landing.example.grounded')}</p>
                </div>
            </div>
            <figcaption className="relative mt-3 text-center text-xs text-ink-muted">{caption}</figcaption>
        </figure>
    );
}

export function LandingPage() {
    return (
        <div className="min-h-screen relative overflow-hidden">
            <div className="mesh-bg" />
            <a href="#landing-main" className="sr-only focus:not-sr-only focus:absolute focus:top-3 focus:left-3 focus:z-50 focus:px-3 focus:py-2 focus:rounded-lg focus:bg-accent focus:text-zinc-950">{t('landing.skip')}</a>
            <header className="relative z-10 max-w-6xl mx-auto px-5 sm:px-8 py-5 flex items-center justify-between gap-4">
                <a href="#/" className="flex items-center gap-2.5 font-display text-xl font-semibold">
                    <Logo size={32} /><span>StudyMate<span className="text-accent">AI</span></span>
                </a>
                <nav aria-label={t('landing.navLabel')} className="flex items-center gap-2">
                    <LanguageToggle className="hidden sm:inline-flex" />
                    <a href="#/login" className={btn('ghost', 'sm')}>{t('common.signIn')}</a>
                    <a href="#/register" className={btn('primary', 'sm') + ' hidden sm:inline-flex'}>{t('landing.cta')}</a>
                </nav>
            </header>

            <main id="landing-main" className="relative z-10">
                <section className="max-w-6xl mx-auto px-5 sm:px-8 pt-8 sm:pt-14 pb-16 grid lg:grid-cols-[minmax(0,1.05fr)_minmax(0,0.95fr)] gap-12 lg:gap-16 items-center" aria-labelledby="landing-h">
                    <div>
                        <p className="font-mono text-xs uppercase tracking-[0.2em] text-accent">{t('landing.eyebrow')}</p>
                        <h1 id="landing-h" className="font-display text-5xl sm:text-6xl lg:text-7xl font-semibold tracking-tight leading-[1.02] mt-4">
                            {t('landing.title')}
                        </h1>
                        <p className="text-lg text-ink-muted mt-6 max-w-xl leading-relaxed">{t('landing.lead')}</p>
                        <div className="flex flex-wrap gap-3 mt-8">
                            <a href="#/register" className={btn('primary') + ' !px-6 !py-3 text-base'}><i className="bi bi-arrow-right-circle" aria-hidden="true" />{t('landing.cta')}</a>
                            <a href="#/login" className={btn('ghost') + ' !px-6 !py-3 text-base'}>{t('landing.haveAccount')}</a>
                        </div>
                        <ul className="flex flex-wrap gap-x-5 gap-y-2 mt-8 text-sm text-ink-muted">
                            {['p1', 'p2', 'p3'].map(k => (
                                <li key={k} className="inline-flex items-center gap-2"><i className="bi bi-check2-circle text-emerald" aria-hidden="true" />{t('landing.points.' + k)}</li>
                            ))}
                        </ul>
                    </div>
                    <ExampleCard />
                </section>

                <section className="max-w-6xl mx-auto px-5 sm:px-8 py-16" aria-labelledby="landing-features-h">
                    <p className="font-mono text-xs uppercase tracking-[0.2em] text-accent">{t('landing.features.eyebrow')}</p>
                    <h2 id="landing-features-h" className="font-display text-4xl sm:text-5xl font-semibold tracking-tight mt-3 max-w-3xl">{t('landing.features.title')}</h2>
                    <ul className="grid sm:grid-cols-2 lg:grid-cols-3 gap-4 mt-10">
                        {FEATURES.map(f => (
                            <li key={f.key} className="glass rounded-3xl p-6">
                                <span className={`w-11 h-11 rounded-2xl flex items-center justify-center ${TONE[f.tone]}`}><i className={`bi ${f.icon} text-xl`} aria-hidden="true" /></span>
                                <h3 className="font-display text-xl font-semibold mt-5">{t(`landing.features.${f.key}.title`)}</h3>
                                <p className="text-sm text-ink-muted mt-2 leading-relaxed">{t(`landing.features.${f.key}.body`)}</p>
                            </li>
                        ))}
                    </ul>
                </section>

                <section className="max-w-6xl mx-auto px-5 sm:px-8 py-16" aria-labelledby="landing-steps-h">
                    <h2 id="landing-steps-h" className="font-display text-4xl font-semibold tracking-tight">{t('landing.steps.title')}</h2>
                    <ol className="grid md:grid-cols-3 gap-4 mt-8">
                        {['one', 'two', 'three'].map((k, i) => (
                            <li key={k} className="relative rounded-3xl border border-white/10 p-6">
                                <span className="font-display text-5xl font-semibold text-accent/80">{i + 1}</span>
                                <h3 className="font-semibold text-lg mt-3">{t(`landing.steps.${k}.title`)}</h3>
                                <p className="text-sm text-ink-muted mt-1.5 leading-relaxed">{t(`landing.steps.${k}.body`)}</p>
                            </li>
                        ))}
                    </ol>
                </section>

                <section className="max-w-6xl mx-auto px-5 sm:px-8 py-16" aria-labelledby="landing-proof-h">
                    <div className="glass rounded-[2rem] p-6 sm:p-10">
                        <h2 id="landing-proof-h" className="font-display text-4xl font-semibold tracking-tight">{t('landing.proof.title')}</h2>
                        <p className="text-ink-muted mt-2 max-w-2xl">{t('landing.proof.lead')}</p>
                        <dl className="grid md:grid-cols-3 gap-6 mt-8">
                            {['check', 'forecast', 'bangla'].map(k => (
                                <div key={k} className="border-l-2 border-accent/40 pl-5 flex flex-col">
                                    <dt className="text-sm text-ink-muted leading-relaxed">{t(`landing.proof.${k}.label`)}</dt>
                                    <dd className="font-display text-4xl font-semibold mt-2 order-first">{t(`landing.proof.${k}.value`)}</dd>
                                </div>
                            ))}
                        </dl>
                        <p className="text-xs text-ink-muted mt-8">{t('landing.proof.note')}</p>
                    </div>
                </section>

                <section className="max-w-6xl mx-auto px-5 sm:px-8 pt-8 pb-24" aria-labelledby="landing-class-h">
                    <div className="rounded-[2rem] border border-white/10 bg-gradient-to-br from-accent/15 via-transparent to-violet/15 p-8 sm:p-12 flex flex-col lg:flex-row lg:items-center justify-between gap-8">
                        <div className="max-w-2xl">
                            <h2 id="landing-class-h" className="font-display text-4xl font-semibold tracking-tight">{t('landing.classes.title')}</h2>
                            <p className="text-ink-muted mt-3 leading-relaxed">{t('landing.classes.body')}</p>
                        </div>
                        <a href="#/register" className={btn('primary') + ' !px-6 !py-3 text-base shrink-0 self-start lg:self-auto'}>{t('landing.cta')}</a>
                    </div>
                </section>
            </main>

            <footer className="relative z-10 border-t border-white/5">
                <div className="max-w-6xl mx-auto px-5 sm:px-8 py-8 flex flex-col sm:flex-row items-start sm:items-center justify-between gap-4 text-sm text-ink-muted">
                    <span className="inline-flex items-center gap-2"><Logo size={20} />StudyMate AI</span>
                    <nav aria-label={t('landing.footerLabel')} className="flex flex-wrap items-center gap-x-5 gap-y-2">
                        <a href="#/privacy" className="hover:text-ink">{t('landing.privacy')}</a>
                        <a href="#/terms" className="hover:text-ink">{t('landing.terms')}</a>
                        <LanguageToggle className="sm:hidden" />
                    </nav>
                </div>
            </footer>
        </div>
    );
}
