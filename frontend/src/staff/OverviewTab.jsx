// Staff console - Overview tab: KPIs, 30-day charts, pipeline and platform health.
import React, { useEffect, useState } from 'react';
import { CountUp, FilterChips, LoadingSkeleton } from '../components/ui';
import { API } from '../lib/api';
import { BarChart, SplitBar } from './charts';
import { ErrorNote, fmtMoney, fmtNum } from './shared';
import { t } from '../lib/i18n';

const TILE_ICON = {
    accent: 'bg-accent/15 text-accent',
    violet: 'bg-violet/15 text-violet',
    emerald: 'bg-emerald/15 text-emerald',
    rose: 'bg-rose/15 text-rose',
    muted: 'bg-white/10 text-ink-muted',
};

function Kpi({ icon, tone = 'accent', label, value, decimals = 0, prefix = '', suffix = '', sub, index }) {
    return (
        <div className="glass rounded-3xl p-5 lift" style={{ '--i': index }}>
            <div className="flex items-center gap-3 mb-3">
                <span className={`w-9 h-9 rounded-xl flex items-center justify-center ${TILE_ICON[tone]}`}><i className={`bi ${icon}`} aria-hidden="true" /></span>
                <span className="text-xs font-semibold uppercase tracking-widest text-ink-muted">{label}</span>
            </div>
            <p className="font-display text-3xl font-semibold">{prefix}<CountUp value={value} decimals={decimals} suffix={suffix} /></p>
            {sub && <p className="text-xs text-ink-muted mt-1">{sub}</p>}
        </div>
    );
}

const HEALTH_OK = new Set(['ok', 'missing', 'empty']);

export function OverviewTab({ overview, error, onRetry }) {
    const [days, setDays] = useState('30');
    const [usage, setUsage] = useState(null);
    const [usageError, setUsageError] = useState('');

    useEffect(() => {
        let live = true;
        setUsageError('');
        API.get(`/staff/usage/?days=${days}`)
            .then(d => { if (live) setUsage(d); })
            .catch(err => { if (live) setUsageError(err.message || 'Could not load usage.'); });
        return () => { live = false; };
    }, [days]);

    if (error) return <ErrorNote error={error} onRetry={onRetry} />;
    if (!overview) return <LoadingSkeleton />;
    const { users, content, documents, ai, refusals, tickets, health } = overview;
    const grounding = overview.grounding || { score_7d: null, answers_7d: 0 };
    const costDecimals = ai.last_30d.cost_usd === 0 ? 0 : ai.last_30d.cost_usd < 10 ? 4 : 2;

    return (
        <div className="space-y-6">
            <section aria-label="Key numbers" className="grid grid-cols-2 sm:grid-cols-3 gap-3 sm:gap-4 stagger">
                <Kpi index={0} icon="bi-people" label="Users" value={users.total} sub={`+${fmtNum(users.new_7d)} this week · ${fmtNum(users.inactive)} deactivated`} />
                <Kpi index={1} icon="bi-activity" tone="emerald" label="Active 7d" value={users.active_7d} sub={`${fmtNum(users.active_1d)} today · ${fmtNum(users.active_30d)} in 30d`} />
                <Kpi index={2} icon="bi-cash-coin" tone="violet" label="AI cost 30d" prefix="$" value={ai.last_30d.cost_usd} decimals={costDecimals} sub={`${fmtMoney(ai.today.cost_usd)} today · ${fmtMoney(ai.last_7d.cost_usd)} in 7d`} />
                <Kpi index={3} icon="bi-stars" tone="violet" label="AI calls 30d" value={ai.last_30d.calls} sub={`${fmtNum(ai.today.calls)} today · ${fmtNum(ai.last_30d.tokens)} tokens`} />
                <Kpi index={4} icon="bi-file-earmark-text" label="Documents" value={content.documents} sub={`${fmtNum(documents.failed)} failed · ${fmtNum(documents.stuck)} stuck`} />
                <Kpi index={5} icon="bi-chat-dots" tone="emerald" label="Questions 7d" value={content.questions_7d} sub={`${fmtNum(content.courses)} courses · ${fmtNum(content.quizzes)} quizzes`} />
                <Kpi index={6} icon="bi-life-preserver" tone={tickets.unresolved ? 'accent' : 'muted'} label="Open tickets" value={tickets.unresolved} sub={`${fmtNum(tickets.open)} new · ${fmtNum(tickets.in_progress)} in progress`} />
                <Kpi index={7} icon="bi-shield-check" tone="rose" label="Refusal rate" value={refusals.percent_refused} suffix="%" sub={`${fmtNum(refusals.refused)} of ${fmtNum(refusals.answers)} answers (30d)`} />
                <Kpi index={8} icon="bi-patch-check" tone={grounding.score_7d == null ? 'muted' : 'emerald'} label={t('selfCheck.staffGrounding')}
                     value={grounding.score_7d == null ? 0 : Math.round(grounding.score_7d * 100)} suffix="%" sub={t('selfCheck.staffGroundingHint', { count: fmtNum(grounding.answers_7d) })} />
            </section>

            <section aria-labelledby="usage-title" className="space-y-3">
                <div className="flex flex-wrap items-center justify-between gap-3">
                    <h2 id="usage-title" className="font-display text-2xl font-semibold">Usage</h2>
                    <FilterChips value={days} onChange={setDays} options={[{ id: '7', label: '7 days' }, { id: '30', label: '30 days' }, { id: '90', label: '90 days' }]} />
                </div>
                <ErrorNote error={usageError} />
                {!usage ? <LoadingSkeleton /> : (
                    <div className="grid md:grid-cols-3 gap-4">
                        <BarChart title="AI cost" series={usage.series} valueKey="cost_usd" tone="violet" format={fmtMoney} total={usage.totals.cost_usd} />
                        <BarChart title="AI calls" series={usage.series} valueKey="ai_calls" tone="accent" format={fmtNum} total={usage.totals.ai_calls} />
                        <BarChart title="Active users" series={usage.series} valueKey="active_users" tone="emerald" format={fmtNum}
                                  total={Math.max(0, ...usage.series.map(d => d.active_users))} totalLabel="peak" />
                    </div>
                )}
                {usage && usage.top_users.length > 0 && (
                    <div className="glass rounded-3xl p-5">
                        <h3 className="text-sm font-semibold mb-3">Top users by AI cost</h3>
                        <ol className="divide-y divide-white/5">
                            {usage.top_users.map((u, i) => (
                                <li key={u.id} className="flex items-center justify-between gap-3 py-2 text-sm">
                                    <span className="min-w-0 truncate"><span className="text-ink-muted tabular-nums mr-2">{i + 1}.</span>{u.username} <span className="text-ink-muted">· {u.email}</span></span>
                                    <span className="tabular-nums shrink-0">{fmtMoney(u.cost_usd)} <span className="text-ink-muted">· {fmtNum(u.ai_calls)} calls</span></span>
                                </li>
                            ))}
                        </ol>
                    </div>
                )}
            </section>

            <section aria-labelledby="health-title" className="grid md:grid-cols-2 gap-4">
                <h2 id="health-title" className="sr-only">Pipeline and platform health</h2>
                <div className="glass rounded-3xl p-5">
                    <div className="flex items-baseline justify-between mb-3">
                        <h3 className="text-sm font-semibold">Document pipeline</h3>
                        <span className="text-xs text-ink-muted">{documents.percent_ready}% ready · {fmtNum(documents.chunks)} chunks</span>
                    </div>
                    <SplitBar parts={[
                        { label: 'Ready', value: documents.ready, className: 'bg-emerald' },
                        { label: 'In flight', value: documents.in_flight, className: 'bg-accent' },
                        { label: 'Failed', value: documents.failed, className: 'bg-rose' },
                    ]} />
                    <dl className="grid grid-cols-3 gap-2 mt-4 text-center">
                        <div><dt className="text-[11px] uppercase tracking-widest text-ink-muted">Ready</dt><dd className="font-display text-xl text-emerald tabular-nums">{fmtNum(documents.ready)}</dd></div>
                        <div><dt className="text-[11px] uppercase tracking-widest text-ink-muted">In flight</dt><dd className="font-display text-xl text-accent tabular-nums">{fmtNum(documents.in_flight)}</dd></div>
                        <div><dt className="text-[11px] uppercase tracking-widest text-ink-muted">Failed</dt><dd className="font-display text-xl text-rose tabular-nums">{fmtNum(documents.failed)}</dd></div>
                    </dl>
                </div>
                <div className="glass rounded-3xl p-5">
                    <div className="flex items-baseline justify-between mb-3">
                        <h3 className="text-sm font-semibold">Platform health</h3>
                        <span className={`text-xs font-medium ${health.healthy ? 'text-emerald' : 'text-rose'}`}>{health.healthy ? 'All systems normal' : 'Degraded'}</span>
                    </div>
                    <ul className="space-y-2">
                        {health.checks.map(c => {
                            const ok = HEALTH_OK.has(c.state);
                            return (
                                <li key={c.key} className="flex items-center justify-between gap-3 text-sm">
                                    <span className="flex items-center gap-2 min-w-0"><i className={`bi bi-${c.icon} text-ink-muted`} aria-hidden="true" /><span className="truncate">{c.label}</span><span className="text-xs text-ink-muted truncate hidden sm:inline">{c.detail}</span></span>
                                    <span className={`inline-flex items-center gap-1 text-xs font-medium ${ok ? 'text-emerald' : 'text-rose'}`}>
                                        <i className={`bi ${ok ? 'bi-check-circle-fill' : 'bi-x-circle-fill'}`} aria-hidden="true" />{c.state}
                                    </span>
                                </li>
                            );
                        })}
                    </ul>
                </div>
            </section>
        </div>
    );
}
