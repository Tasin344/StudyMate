// Self-checking tutor UI: the sentence check under an answer, strict mode and the model badge.
import React, { useEffect, useState } from 'react';
import { API } from '../lib/api';
import { fmtNum, t } from '../lib/i18n';
import { evidenceHref } from './evidence';
import './verify.css';

const VERDICTS = {
    supported: { cls: 'sc-supported', icon: 'bi-check-circle-fill', label: () => t('selfCheck.supported') },
    partial: { cls: 'sc-partial', icon: 'bi-circle-half', label: () => t('selfCheck.partial') },
    unsupported: { cls: 'sc-flagged', icon: 'bi-question-octagon-fill', label: () => t('selfCheck.unsupported') },
    contradicted: { cls: 'sc-flagged', icon: 'bi-exclamation-triangle-fill', label: () => t('selfCheck.contradicted') },
};

const REASONS = new Set(['covered', 'partly_covered', 'number_missing', 'number_mismatch', 'negation_mismatch',
    'opposite_term', 'not_found', 'no_material', 'cross_language', 'not_checked']);

// "nvidia/nemotron-3-ultra-550b-a55b:free" -> "nemotron-3-ultra (free)" (as the server's display_name).
export function shortModel(model) {
    const name = String(model || '').trim();
    const free = name.endsWith(':free') || name === 'openrouter/free';
    const base = name.split(':')[0].split('/').pop().replace(/(-\d+(\.\d+)?b)(-a\d+(\.\d+)?b)?(?=$|-)/ig, '');
    return free && base !== 'free' ? `${base} (free)` : base;
}

const plain = (text) => String(text || '').replace(/\*\*|`/g, '').replace(/^\s*\[Local fallback mode\]\s*/i, '').trim();

function scoreTone(score) {
    if (score >= 0.8) return 'sc-supported';
    if (score >= 0.5) return 'sc-partial';
    return 'sc-flagged';
}

function ClaimRow({ claim }) {
    const verdict = VERDICTS[claim.verdict] || VERDICTS.unsupported;
    const evidence = claim.evidence;
    const href = evidenceHref(evidence);
    const reason = claim.reason || (REASONS.has(claim.reason_code) ? t('selfCheck.reason.' + claim.reason_code) : '');
    const sentence = plain(claim.text);
    const source = evidence ? t('selfCheck.evidenceOn', { title: evidence.document_title, page: fmtNum(evidence.page_number) }) : '';
    const body = (
        <>
            <span className={'sc-chip ' + verdict.cls}><i className={'bi ' + verdict.icon} aria-hidden="true" />{verdict.label()}</span>
            {/* Wraps under the chip when the chat is narrow (phones, the course tutor panel). */}
            <span className="min-w-0 grow basis-[13rem]">
                <span className="block text-ink text-[13px] leading-snug break-words">{sentence}</span>
                {(reason || source) && (
                    <span className="block text-[11px] text-ink-muted mt-0.5 break-words">
                        {[reason, source].filter(Boolean).join(' · ')}
                        {href && <i className="bi bi-box-arrow-up-right ml-1.5" aria-hidden="true" />}
                    </span>
                )}
            </span>
        </>
    );
    // The link is named by its content (verdict, sentence, source): an aria-label hiding the visible
    // source would fail WCAG 2.5.3 (label in name); the full sentence goes to the tooltip.
    return (
        <li>
            {href ? (
                <a href={href} className="flex flex-wrap items-start gap-x-2 gap-y-1 rounded-xl px-2 py-1.5 hover:bg-white/5 focus-visible:bg-white/5 transition"
                   title={t('selfCheck.openEvidence', { verdict: verdict.label(), sentence, title: evidence.document_title, page: fmtNum(evidence.page_number) })}>
                    {body}
                </a>
            ) : (
                <div className="flex flex-wrap items-start gap-x-2 gap-y-1 px-2 py-1.5" aria-label={t('selfCheck.verdictOnly', { verdict: verdict.label(), sentence })} role="group">{body}</div>
            )}
        </li>
    );
}

function StrictNote({ strict }) {
    const [showOriginal, setShowOriginal] = useState(false);
    const count = Number(strict.removed) || 0;
    const text = strict.method === 'empty' ? t('selfCheck.strictEmpty')
        : strict.method === 'regenerated' ? t('selfCheck.strictRewritten', { count })
            : t('selfCheck.strictRemoved', { count });
    return (
        <div className="mb-2 text-[11px]" data-testid="strict-note">
            <p className="flex flex-wrap items-center gap-x-2 gap-y-1">
                <span className="inline-flex items-center gap-1.5 text-violet font-medium"><i className="bi bi-funnel-fill" aria-hidden="true" />{text}</span>
                {strict.original && (
                    <button type="button" onClick={() => setShowOriginal(v => !v)} aria-expanded={showOriginal}
                            className="text-ink-muted hover:text-ink underline decoration-dotted underline-offset-2">
                        {showOriginal ? t('selfCheck.hideOriginal') : t('selfCheck.showOriginal')}
                    </button>
                )}
            </p>
            {showOriginal && (
                <blockquote className="mt-2 px-3 py-2 rounded-xl bg-white/5 border-l-2 border-white/10 text-ink-muted whitespace-pre-wrap break-words text-[12px]">
                    {plain(strict.original)}
                </blockquote>
            )}
        </div>
    );
}

export function CheckingRow() {
    return (
        <p className="mt-3 pt-3 border-t border-white/10 flex items-center gap-2 text-[11px] text-violet" role="status" data-testid="verification-checking">
            <span className="spinner" aria-hidden="true" />{t('selfCheck.checking')}
        </p>
    );
}

export function VerificationPanel({ message, checking }) {
    const [open, setOpen] = useState(null);
    if (checking) return <CheckingRow />;
    const meta = (message && message.metadata) || {};
    const report = meta.verification;
    const strict = meta.strict;
    const claims = ((report && report.claims) || []).filter(c => c.checkable && c.verdict);
    if (!report || !claims.length) return strict ? <div className="mt-3"><StrictNote strict={strict} /></div> : null;
    const counts = report.counts || {};
    const flagged = (counts.unsupported || 0) + (counts.contradicted || 0);
    const expanded = open == null ? flagged > 0 : open;
    const score = Number(report.score) || 0;
    const pct = fmtNum(score, { style: 'percent', maximumFractionDigits: 0 });
    const listId = 'sc-' + message.id;
    return (
        <div className="mt-3 pt-3 border-t border-white/10" data-testid="verification">
            {strict && <StrictNote strict={strict} />}
            <div className="flex flex-wrap items-center gap-2">
                <span className={'sc-chip ' + scoreTone(score)} role="img" aria-label={t('selfCheck.groundingAria', { value: pct })}>
                    <i className="bi bi-shield-check" aria-hidden="true" />{t('selfCheck.grounding', { value: pct })}
                </span>
                <span className="text-[11px] text-ink-muted">
                    {t('selfCheck.summary', { supported: fmtNum(counts.supported || 0), partial: fmtNum(counts.partial || 0), flagged: fmtNum(flagged) })}
                </span>
                <button type="button" onClick={() => setOpen(!expanded)} aria-expanded={expanded} aria-controls={listId}
                        className="ml-auto text-[11px] text-ink-muted hover:text-ink inline-flex items-center gap-1 py-1">
                    <i className={'bi ' + (expanded ? 'bi-chevron-up' : 'bi-chevron-down')} aria-hidden="true" />
                    {expanded ? t('selfCheck.hideCheck') : t('selfCheck.showCheck')}
                </button>
            </div>
            {expanded && (
                <ol id={listId} className="mt-2 -mx-2 space-y-0.5" aria-label={t('selfCheck.sentenceCheck')}>
                    {claims.map(c => <ClaimRow key={c.i} claim={c} />)}
                </ol>
            )}
            <p className="mt-1.5 text-[10px] text-ink-muted">
                {report.judge === 'lexical' ? t('selfCheck.checkedOffline') : t('selfCheck.checkedBy', { model: shortModel(report.model) })}
            </p>
        </div>
    );
}

export function StrictToggle({ on, onChange, disabled }) {
    return (
        <button type="button" role="switch" aria-checked={on} onClick={() => onChange(!on)} disabled={disabled}
                title={t('selfCheck.strictModeHint')} data-testid="strict-toggle"
                className={on
                    ? 'px-2.5 py-1 rounded-xl text-xs font-medium flex items-center gap-1.5 border border-violet/40 bg-violet/15 text-violet transition'
                    : 'px-2.5 py-1 rounded-xl text-xs font-medium flex items-center gap-1.5 border border-white/10 bg-white/5 text-ink-muted hover:text-ink transition'}>
            <i className={'bi ' + (on ? 'bi-funnel-fill' : 'bi-funnel')} aria-hidden="true" />
            {t('selfCheck.strictMode')}
            <span className={on ? 'w-6 h-3.5 rounded-full bg-violet/60 relative' : 'w-6 h-3.5 rounded-full bg-white/15 relative'} aria-hidden="true">
                <span className={on ? 'absolute top-0.5 left-3 w-2.5 h-2.5 rounded-full bg-white transition-all' : 'absolute top-0.5 left-0.5 w-2.5 h-2.5 rounded-full bg-ink-muted transition-all'} />
            </span>
        </button>
    );
}

let providerPromise = null;
function loadProvider() {
    if (!providerPromise) {
        providerPromise = API.get('/ai/provider/').catch(() => { providerPromise = null; return null; });
    }
    return providerPromise;
}

export function ModelBadge() {
    const [info, setInfo] = useState(null);
    useEffect(() => {
        let alive = true;
        loadProvider().then(d => { if (alive) setInfo(d); });
        return () => { alive = false; };
    }, []);
    if (!info) return null;
    if (info.offline) {
        return (
            <span className="inline-flex items-center gap-1.5 px-2 py-0.5 rounded-lg bg-white/5 text-[11px] text-ink-muted" title={t('selfCheck.offlineBadgeTitle')} data-testid="model-badge">
                <i className="bi bi-wifi-off" aria-hidden="true" />{t('selfCheck.offlineBadge')}
            </span>
        );
    }
    return (
        <span className="inline-flex items-center gap-1.5 px-2 py-0.5 rounded-lg bg-violet/10 text-[11px] text-violet max-w-[14rem]" title={t('selfCheck.modelBadgeTitle')} data-testid="model-badge">
            <i className="bi bi-cpu" aria-hidden="true" /><span className="truncate">{t('selfCheck.modelBadge', { label: info.label || shortModel(info.model) })}</span>
        </span>
    );
}
