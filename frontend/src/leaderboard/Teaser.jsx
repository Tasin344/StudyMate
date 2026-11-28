// The dashboard's compact "Your rank" line: this week's overall rank, linking to #/leaderboard.
import React, { useEffect, useState } from 'react';
import { API } from '../lib/api';
import { fmtNum, t } from '../lib/i18n';

export function RankTeaser() {
    const [me, setMe] = useState(undefined);
    useEffect(() => {
        let alive = true;
        API.get('/leaderboard/?period=week').then(d => { if (alive) setMe(d && d.me ? { ...d.me, participants: d.participants } : null); })
            .catch(() => { if (alive) setMe(null); });
        return () => { alive = false; };
    }, []);
    if (!me) return null;
    return (
        <a href="#/leaderboard" className="pt-4 border-t border-white/5 flex items-center gap-3 group" data-testid="dashboard-rank">
            <span className="w-10 h-10 shrink-0 rounded-xl bg-accent/10 text-accent flex items-center justify-center" aria-hidden="true">
                <i className="bi bi-trophy" />
            </span>
            <span className="flex-1 min-w-0">
                <span className="block text-sm font-medium">
                    {me.rank != null ? t('leaderboard.dashRank', { rank: me.rank }) : t('leaderboard.dashNoRank')}
                </span>
                <span className="block text-xs text-ink-muted">
                    {me.rank != null ? t('leaderboard.dashPoints', { count: me.points }) : t('leaderboard.dashNoRankHint')}
                </span>
            </span>
            <span className="font-display text-xl font-semibold tabular-nums text-accent" aria-hidden="true">{me.rank != null ? `#${fmtNum(me.rank)}` : ''}</span>
            <i className="bi bi-arrow-right text-ink-muted transition group-hover:translate-x-1 group-hover:text-accent" aria-hidden="true" />
        </a>
    );
}
