// The public front page (#/ when signed out): what StudyMate is, what it does differently,
// and the measured numbers behind it. The example card is drawn with the app's own styles
// from the demo account's real forecast (GET /api/public/landing-example/), labelled as an example.
import React, { useEffect, useState } from 'react';
import { LanguageToggle } from '../components/LanguageSwitcher';
import { Logo, btn } from '../components/ui';
import { fmtNum, t } from '../lib/i18n';
import '../learner/learner.css';
import '../tutor/verify.css';
import './landing.css';

const RISK_CLS = { high: 'bg-rose/15 text-rose-soft', medium: 'bg-amber-400/15 text-amber-300', low: 'bg-emerald/15 text-emerald' };
const MASTERY_BAR = (p) => (p >= 0.8 ? 'bg-emerald' : p >= 0.4 ? 'bg-accent' : 'bg-rose');

// The live example (GET /api/public/landing-example/): fetched once per page load and shared by
// the landing page and the empty forecast. null = loading, false = nothing configured.
let examplePromise = null;
function loadExample() {
    if (!examplePromise) {
        examplePromise = fetch('/api/public/landing-example/', { credentials: 'omit' })
            .then(res => (res.ok ? res.json() : false)).catch(() => false);
    }
    return examplePromise;
}
function useExample() {
    const [data, setData] = useState(null);
    useEffect(() => { let alive = true; loadExample().then(d => { if (alive) setData(d); }); return () => { alive = false; }; }, []);
    return data;
}

const yearsLabel = (years) => (years.length === 2 && years[0] !== years[1]
    ? `${fmtNum(years[0], { useGrouping: false })}–${fmtNum(years[1], { useGrouping: false })}`
    : years.length ? fmtNum(years[0], { useGrouping: false }) : '');

function ExampleFrame({ children, caption }) {
    return (
        <figure className="relative" data-testid="landing-example">
            <div className="absolute -inset-6 rounded-[2.5rem] bg-gradient-to-br from-accent/20 via-transparent to-violet/25 blur-2xl" aria-hidden="true" />
            <div className="relative glass rounded-3xl p-5 sm:p-6 shadow-2xl space-y-4 min-h-[22rem]">{children}</div>
            {caption && <figcaption className="relative mt-3 text-center text-xs text-ink-muted">{caption}</figcaption>}
        </figure>
    );
}

/** Without a configured demo account: the three signature ideas, no numbers (nothing invented). */
function FeaturePreview() {
    const rows = [
        { icon: 'bi-graph-up-arrow', tone: 'bg-rose/15 text-rose-soft', key: 'risk' },
        { icon: 'bi-diagram-3', tone: 'bg-violet/15 text-violet', key: 'cause' },
        { icon: 'bi-patch-check', tone: 'bg-emerald/15 text-emerald', key: 'check' },
    ];
    return (
        <ExampleFrame>
            <ul className="space-y-3">
                {rows.map(r => (
                    <li key={r.key} className="rounded-2xl bg-white/[0.04] border border-white/5 p-4 flex gap-3">
                        <span className={`w-10 h-10 shrink-0 rounded-xl flex items-center justify-center ${r.tone}`}><i className={`bi ${r.icon} text-lg`} aria-hidden="true" /></span>
                        <span><span className="block font-semibold">{t(`landing.features.${r.key}.title`)}</span>
                            <span className="block text-sm text-ink-muted mt-0.5">{t(`landing.features.${r.key}.body`)}</span></span>
                    </li>
                ))}
            </ul>
        </ExampleFrame>
    );
}

/** The demo course's real forecast, labelled as an example. */
export function ExampleCard({ caption }) {
    const data = useExample();
    if (data === false) return caption ? null : <FeaturePreview />;
    if (data === null) {
        return <ExampleFrame><div className="space-y-3" aria-busy="true">{[0, 1, 2, 3].map(i => <div key={i} className="h-14 rounded-2xl bg-white/5 animate-pulse" />)}</div></ExampleFrame>;
    }
    const cause = data.cause;
    return (
        <ExampleFrame caption={caption || t('landing.example.caption', { code: data.course.code })}>
            <div className="flex items-center justify-between text-xs text-ink-muted">
                <span className="font-mono tracking-widest text-accent">{data.course.code}</span>
                <span>{t('landing.example.papers', { count: data.papers, years: yearsLabel(data.years) })}</span>
            </div>
            <p className="flex items-baseline gap-2 flex-wrap" data-testid="landing-at-risk">
                <span className="font-display text-6xl font-semibold text-rose-soft leading-none tabular-nums">{fmtNum(data.at_risk_marks)}</span>
                <span className="text-ink">{t('landing.example.atRisk', { total: fmtNum(data.typical_total) })}</span>
            </p>
            <ol className="space-y-2.5" aria-label={t('landing.example.topLabel')}>
                {data.concepts.map((row, i) => (
                    <li key={row.name} className="rounded-2xl bg-white/[0.04] border border-white/5 px-3.5 py-3 flex items-center gap-3">
                        <span className="w-7 h-7 shrink-0 rounded-lg bg-accent/10 text-accent font-mono text-xs flex items-center justify-center" aria-hidden="true">{fmtNum(i + 1)}</span>
                        <span className="min-w-0 flex-1">
                            <span className="flex items-center gap-2 flex-wrap">
                                <span className="text-sm font-semibold">{row.name}</span>
                                <span className={`text-[10px] font-semibold px-1.5 py-0.5 rounded ${RISK_CLS[row.band] || RISK_CLS.low}`}>{t('forecast.risk.' + (RISK_CLS[row.band] ? row.band : 'low'))}</span>
                            </span>
                            <span className="mt-1.5 grid grid-cols-2 gap-2" aria-hidden="true">
                                <span className="h-1.5 rounded-full bg-white/5 overflow-hidden"><span className="block h-full rounded-full bar-neutral" style={{ width: `${Math.round(row.share * 100)}%` }} /></span>
                                <span className="h-1.5 rounded-full bg-white/5 overflow-hidden"><span className={`block h-full rounded-full ${MASTERY_BAR(row.mastery)}`} style={{ width: `${Math.round(row.mastery * 100)}%` }} /></span>
                            </span>
                        </span>
                        <span className="text-right leading-tight">
                            <span className="block font-display text-xl font-semibold tabular-nums">{fmtNum(row.risk_marks)}</span>
                            <span className="sr-only">{t('forecast.row.atRiskShort')}</span>
                        </span>
                    </li>
                ))}
            </ol>
            {cause && (
                <div className="rounded-2xl border border-violet/25 bg-violet/10 px-4 py-3">
                    <p className="text-[11px] font-mono uppercase tracking-widest text-violet">{t('landing.example.causeEyebrow')}</p>
                    <p className="font-display text-lg font-semibold mt-1">{t('landing.example.cause', { name: cause.name })}</p>
                    {cause.dependent && cause.dependent.missed > 0 && (
                        <p className="text-xs text-ink-muted mt-1">{t('landing.example.missed', { count: cause.dependent.missed, name: cause.dependent.name })}</p>
                    )}
                </div>
            )}
        </ExampleFrame>
    );
}

// ─── Product previews: small drawings of the real screens, in the app's own styles ───────────
// Illustrations only (aria-hidden): the heading and line under each say what it shows.

/** A mini concept map: the weak prerequisite behind the missed concept, marked as the root cause. */
function MapPreview() {
    const nodes = [
        { id: 'chl', x: 52, y: 44, band: 'mastered', name: t('landing.previews.nodes.chlorophyll') },
        { id: 'lig', x: 140, y: 112, band: 'weak', name: t('landing.previews.nodes.light'), cause: true },
        { id: 'cal', x: 232, y: 44, band: 'learning', name: t('landing.previews.nodes.calvin') },
        { id: 'glu', x: 232, y: 150, band: 'unknown', name: t('landing.previews.nodes.glucose') },
    ];
    const at = Object.fromEntries(nodes.map(n => [n.id, n]));
    const edges = [['chl', 'lig'], ['lig', 'cal'], ['lig', 'glu']];
    const r = 17;
    return (
        <svg viewBox="0 0 284 196" className="w-full h-full cm-svg pointer-events-none text-ink" aria-hidden="true" focusable="false">
            <defs>
                <marker id="lp-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" className="cm-arrow" /></marker>
                <marker id="lp-arrow-hi" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="#8b5cf6" /></marker>
            </defs>
            {edges.map(([s, d]) => {
                const a = at[s], b = at[d];
                const len = Math.hypot(b.x - a.x, b.y - a.y), ux = (b.x - a.x) / len, uy = (b.y - a.y) / len, g = r + 6;
                const hi = a.cause;
                return <line key={s + d} x1={a.x + ux * g} y1={a.y + uy * g} x2={b.x - ux * g} y2={b.y - uy * g} className="cm-edge"
                             style={hi ? { stroke: '#8b5cf6' } : undefined} strokeWidth={hi ? 2.2 : 1.6} markerEnd={`url(#${hi ? 'lp-arrow-hi' : 'lp-arrow'})`} />;
            })}
            {nodes.map(n => (
                <g key={n.id} transform={`translate(${n.x} ${n.y})`} className={`cm-${n.band}`}>
                    {n.cause && <circle r={r + 9} fill="none" stroke="#8b5cf6" strokeWidth="2" strokeDasharray="4 3" />}
                    <circle r={r + 3} className="cm-track" strokeWidth="2.5" />
                    <circle r={r} className="cm-disc" />
                    {n.band === 'unknown' && <text className="cm-untested" textAnchor="middle" dy="0.35em" fontSize="12">?</text>}
                    <text className="cm-name" textAnchor="middle" y={r + 17} fontSize="11.5">{n.name}</text>
                </g>
            ))}
            <g transform="translate(140 62)">
                <rect x="-38" y="-11" width="76" height="20" rx="10" fill="rgba(139, 92, 246, 0.18)" stroke="rgba(139, 92, 246, 0.45)" />
                <text textAnchor="middle" dy="0.32em" fontSize="10.5" fontWeight="600" className="lp-violet-text">{t('landing.previews.fixFirst')}</text>
            </g>
        </svg>
    );
}

/** A tutor answer whose sentences carry the sentence-check chips. */
function TutorPreview() {
    const rows = [
        ['s1', 'sc-supported', 'bi-check-circle-fill', t('selfCheck.supported')],
        ['s2', 'sc-partial', 'bi-circle-half', t('selfCheck.partial')],
        ['s3', 'sc-flagged', 'bi-question-octagon-fill', t('selfCheck.unsupported')],
    ];
    return (
        <div className="space-y-2.5 text-[13px] leading-snug" aria-hidden="true">
            <p className="text-xs text-ink-muted flex items-center gap-1.5"><i className="bi bi-person-circle" />{t('landing.previews.tutorQ')}</p>
            <div className="rounded-2xl bg-violet/10 border border-violet/20 p-3 space-y-2">
                {rows.map(([k, cls, icon, label]) => (
                    <p key={k} className="flex flex-wrap items-start gap-x-2 gap-y-1">
                        <span>{t(`landing.previews.tutor.${k}`)}</span>
                        <span className={`sc-chip ${cls}`}><i className={`bi ${icon}`} />{label}</span>
                    </p>
                ))}
            </div>
        </div>
    );
}

/** A viva turn: the examiner's question, the student's answer and the rubric it is marked on. */
function VivaPreview() {
    return (
        <div className="space-y-2.5 text-[13px] leading-snug" aria-hidden="true">
            <div className="rounded-2xl bg-violet/10 border border-violet/20 p-3">
                <p className="text-[10px] font-mono uppercase tracking-widest lp-violet-text">{t('landing.previews.examiner')}</p>
                <p className="mt-1">{t('landing.previews.vivaQ')}</p>
            </div>
            <div className="rounded-2xl bg-white/[0.04] border border-white/10 p-3 ml-6">
                <p className="text-[10px] font-mono uppercase tracking-widest text-ink-muted"><i className="bi bi-mic-fill mr-1" />{t('landing.previews.you')}</p>
                <p className="mt-1">{t('landing.previews.vivaA')}</p>
            </div>
            <div className="flex flex-wrap gap-1.5">
                <span className="sc-chip sc-supported"><i className="bi bi-check-circle-fill" />{t('viva.card.rubric.accuracy')}</span>
                <span className="sc-chip sc-partial"><i className="bi bi-circle-half" />{t('viva.card.rubric.completeness')}</span>
                <span className="sc-chip lp-followup"><i className="bi bi-arrow-return-right" />{t('viva.room.followUp')}</span>
            </div>
        </div>
    );
}

const PREVIEWS = [
    { key: 'map', title: () => t('landing.features.cause.title'), Body: MapPreview },
    { key: 'check', title: () => t('landing.features.check.title'), Body: TutorPreview },
    { key: 'viva', title: () => t('landing.previews.vivaTitle'), Body: VivaPreview },
];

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
                    <ul className="grid md:grid-cols-3 gap-4 mt-10" data-testid="landing-previews">
                        {PREVIEWS.map(({ key, title, Body }) => (
                            <li key={key} className="glass rounded-3xl p-5 flex flex-col" data-testid={`landing-preview-${key}`}>
                                <div className="rounded-2xl bg-black/20 lp-stage border border-white/5 p-4 h-[17rem] flex flex-col justify-center overflow-hidden"><Body /></div>
                                <h3 className="font-display text-xl font-semibold mt-5">{title()}</h3>
                                <p className="text-sm text-ink-muted mt-1.5 leading-relaxed">{t(`landing.previews.${key}`)}</p>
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
                        <dl className="grid md:grid-cols-3 gap-6 mt-8" data-testid="landing-proof">
                            {['check', 'bangla', 'forecast'].map(k => (
                                <div key={k} className="border-l-2 border-accent/40 pl-5 flex flex-col">
                                    <dt className="text-sm leading-relaxed">{t(`landing.proof.${k}.label`)}</dt>
                                    <dd className="font-display text-4xl font-semibold mt-2 order-first">{t(`landing.proof.${k}.value`)}</dd>
                                    <dd className="text-xs text-ink-muted mt-2">{t(`landing.proof.${k}.caveat`)}</dd>
                                </div>
                            ))}
                        </dl>
                        <p className="text-xs text-ink-muted mt-8 flex flex-wrap items-center gap-x-3 gap-y-1">
                            <span>{t('landing.proof.note')}</span>
                            <a href="#/how-we-measured" className="text-accent font-medium hover:underline inline-flex items-center gap-1">{t('landing.proof.how')}<i className="bi bi-arrow-right" aria-hidden="true" /></a>
                        </p>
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
