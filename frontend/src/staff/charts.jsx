// Dependency-free bar chart for the staff console (divs; heights via CSSOM, CSP-safe).
import React from 'react';

const BAR_TONE = {
    accent: 'bg-accent/60 hover:bg-accent',
    violet: 'bg-violet/60 hover:bg-violet',
    emerald: 'bg-emerald/60 hover:bg-emerald',
};

const shortDate = (iso) => new Date(iso + 'T00:00:00').toLocaleDateString(undefined, { month: 'short', day: 'numeric' });

export function BarChart({ title, series, valueKey, tone = 'accent', format = (v) => String(v), total, totalLabel = 'total' }) {
    const values = series.map(d => Number(d[valueKey]) || 0);
    const max = Math.max(0, ...values);
    const peakIndex = values.indexOf(max);
    const summary = series.length
        ? `${title}: ${totalLabel} ${format(total != null ? total : values.reduce((a, b) => a + b, 0))} over ${series.length} days` + (max > 0 ? `, peak ${format(max)} on ${shortDate(series[peakIndex].date)}` : '')
        : `${title}: no data`;

    return (
        <figure className="glass rounded-3xl p-5">
            <figcaption className="flex items-baseline justify-between gap-3 mb-4">
                <span className="text-sm font-semibold">{title}</span>
                <span className="font-display text-xl font-semibold tabular-nums"><span className="text-xs font-sans font-normal text-ink-muted mr-1.5">{totalLabel}</span>{format(total != null ? total : values.reduce((a, b) => a + b, 0))}</span>
            </figcaption>
            <div role="img" aria-label={summary} className="h-32 flex items-end gap-[2px]">
                {series.map((d, i) => {
                    const v = values[i];
                    const pct = max > 0 ? Math.max(v > 0 ? 3 : 0, (v / max) * 100) : 0;
                    return (
                        <div key={d.date} className="flex-1 h-full flex items-end" title={`${shortDate(d.date)}: ${format(v)}`}>
                            <div className={`w-full rounded-t-[3px] transition-colors ${v > 0 ? BAR_TONE[tone] : 'bg-white/5'}`} style={{ height: v > 0 ? `${pct}%` : '2px' }} />
                        </div>
                    );
                })}
            </div>
            {series.length > 0 && (
                <div className="flex justify-between text-[11px] text-ink-muted mt-2 tabular-nums" aria-hidden="true">
                    <span>{shortDate(series[0].date)}</span><span>{shortDate(series[series.length - 1].date)}</span>
                </div>
            )}
        </figure>
    );
}

// Horizontal proportional bar (e.g. document statuses).
export function SplitBar({ parts }) {
    const total = parts.reduce((a, p) => a + p.value, 0);
    return (
        <div className="h-3 w-full rounded-full bg-white/5 overflow-hidden flex" role="img"
             aria-label={parts.map(p => `${p.label}: ${p.value}`).join(', ')}>
            {total > 0 && parts.filter(p => p.value > 0).map(p => (
                <div key={p.label} className={p.className} style={{ width: `${(p.value / total) * 100}%` }} />
            ))}
        </div>
    );
}
