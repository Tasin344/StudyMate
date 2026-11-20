// Tutor answers from the web: a question the course material does not answer, or
// "search the web and tell me ..." (apps/api/chat_web.py). The answer is labelled as
// external, lists the web results it cites, and a not-found answer in strict mode
// offers a "Search the web" button (the ask request's web_search flag).
import React from 'react';
import { btn } from '../components/ui';
import { fmtNum, t } from '../lib/i18n';

const host = (url) => {
    try { return new URL(url).hostname.replace(/^www\./, ''); } catch (e) { return ''; }
};

// The result numbers an answer cites: "[1]", "[2, 3]".
export function citedNumbers(text) {
    const cited = new Set();
    for (const match of String(text || '').matchAll(/\[(\d+(?:\s*,\s*\d+)*)\]/g)) {
        match[1].split(',').forEach(n => cited.add(Number(n.trim())));
    }
    return cited;
}

// "Searching the web for ..." while the answer streams; "Searched the web for ..." after.
export function WebSearchLine({ query, done }) {
    if (!query) return null;
    const q = <span className="text-ink font-medium">“{query}”</span>;
    return (
        <p className="mb-2 flex items-start gap-1.5 text-[11px] text-ink-muted" data-testid="web-search-line">
            <i className={'bi ' + (done ? 'bi-globe2' : 'bi-search') + ' text-violet mt-px'} aria-hidden="true" />
            <span>{done ? t('web.searched', { query: q }) : t('web.searching', { query: q })}</span>
        </p>
    );
}

export function WebAnswerBadge() {
    return (
        <span className="inline-flex items-center gap-1.5 mb-2 px-2 py-0.5 rounded-md bg-white/5 border border-white/15 text-ink text-[11px] font-medium"
              data-testid="web-answer-badge">
            <i className="bi bi-globe2" aria-hidden="true" />{t('web.fromTheWeb')}
        </span>
    );
}

// The web results the answer cites (all of them when it cites none), numbered as cited.
export function WebSources({ results, text }) {
    const list = (results || []).map((r, i) => ({ ...r, n: i + 1 })).filter(r => r.url);
    if (!list.length) return null;
    const cited = citedNumbers(text);
    const shown = cited.size ? list.filter(r => cited.has(r.n)) : list;
    return (
        <div className="mt-3 pt-3 border-t border-white/10" data-testid="web-sources">
            <p className="mb-1.5 flex items-center gap-1.5 text-[11px] text-ink-muted">
                <i className="bi bi-link-45deg" aria-hidden="true" />{t('web.sources')}
            </p>
            <ol className="space-y-1">
                {(shown.length ? shown : list).map(r => (
                    <li key={r.url} className="flex items-baseline gap-1.5 text-[11px] min-w-0">
                        <span className="shrink-0 text-ink-muted">[{fmtNum(r.n)}]</span>
                        <a href={r.url} target="_blank" rel="noopener noreferrer nofollow" title={r.snippet || r.title}
                           aria-label={t('web.opensInNewTab', { title: r.title })}
                           className="min-w-0 truncate text-ink underline decoration-dotted underline-offset-2 hover:text-violet">{r.title}</a>
                        {host(r.url) && <span className="shrink-0 text-ink-muted">· {host(r.url)}</span>}
                    </li>
                ))}
            </ol>
        </div>
    );
}

export function SearchWebButton({ onClick, disabled }) {
    return (
        <button type="button" onClick={onClick} disabled={disabled} title={t('web.searchTheWebHint')}
                className={btn('ai', 'sm') + ' gap-1.5'} data-testid="search-the-web">
            <i className="bi bi-globe2" aria-hidden="true" />{t('web.searchTheWeb')}
        </button>
    );
}
