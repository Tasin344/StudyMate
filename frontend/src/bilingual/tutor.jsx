// Bangla-English pieces of the AI tutor: the answer-language choice, the
// "Searched your material for: ..." line and the note on how a hint was adapted to
// the student's mastery.
import React, { useState } from 'react';
import { LANGUAGES, fmtNum, t } from '../lib/i18n';

const STORAGE_KEY = 'sm_tutor_answer_lang';
const CHOICES = ['auto', 'en', 'bn'];

// 'auto' = answer in the question's language (Bangla or Banglish -> Bangla).
export function getAnswerLanguage() {
    try {
        const value = window.localStorage.getItem(STORAGE_KEY);
        return CHOICES.includes(value) ? value : 'auto';
    } catch (e) {
        return 'auto';
    }
}

/** The answer language as a segmented control (same look as the answer modes). */
export function AnswerLanguageSelect({ disabled = false, onChange = null }) {
    const [value, setValue] = useState(getAnswerLanguage);
    const choose = (next) => {
        setValue(next);
        try { window.localStorage.setItem(STORAGE_KEY, next); } catch (err) { /* private mode: the choice lasts for this page */ }
        if (onChange) onChange(next);
    };
    const options = [{ code: 'auto', label: t('bilingual.answerAuto') }, ...LANGUAGES];
    const onKey = (e) => {
        const at = options.findIndex(o => o.code === value);
        const step = e.key === 'ArrowRight' || e.key === 'ArrowDown' ? 1 : e.key === 'ArrowLeft' || e.key === 'ArrowUp' ? -1 : 0;
        if (!step) return;
        e.preventDefault();
        const next = options[(at + step + options.length) % options.length].code;
        choose(next);
        const target = e.currentTarget.querySelector(`[data-code="${next}"]`);
        if (target) target.focus();
    };
    return (
        <div role="radiogroup" aria-label={t('bilingual.answerLanguage')} title={t('bilingual.answerLanguageHint')} onKeyDown={onKey}
             data-testid="answer-language" className="inline-flex items-center p-0.5 rounded-xl bg-white/5 border border-white/10">
            <i className="bi bi-translate text-ink-muted text-xs px-1.5" aria-hidden="true" />
            {options.map(o => {
                const on = value === o.code;
                return (
                    <button key={o.code} type="button" role="radio" aria-checked={on} data-code={o.code} tabIndex={on ? 0 : -1}
                            onClick={() => choose(o.code)} disabled={disabled} lang={o.code === 'bn' ? 'bn' : undefined}
                            className={on
                                ? 'px-2.5 py-1 rounded-lg text-xs font-medium bg-violet/20 text-violet transition'
                                : 'px-2.5 py-1 rounded-lg text-xs font-medium text-ink-muted hover:text-ink transition'}>
                        {o.label}
                    </button>
                );
            })}
        </div>
    );
}

// The English query a Bangla/Banglish question was searched with.
export function RetrievalQueryLine({ query }) {
    if (!query || !query.text) return null;
    // A follow-up ("explain it more simply", "and NADPH?") is shown as the question the tutor
    // understood (apps/api/chat_context.py); a Bangla question as its English search.
    const followUp = query.method === 'follow_up';
    const lang = followUp ? (query.language === 'bn' || query.language === 'en' ? query.language : undefined) : 'en';
    const text = <span className="text-ink font-medium" lang={lang}>{query.text}</span>;
    return (
        <p className="mb-2 flex items-start gap-1.5 text-[11px] text-ink-muted" data-testid="retrieval-query">
            <i className={`bi ${followUp ? 'bi-arrow-return-right' : 'bi-translate'} text-violet mt-px`} aria-hidden="true" />
            <span>{followUp ? t('bilingual.understoodAs', { query: text }) : t('bilingual.searchedFor', { query: text })}</span>
        </p>
    );
}

// How a hint was adapted to the learner model: smaller steps or a brief nudge.
export function HintDepthNote({ hint }) {
    if (!hint || !hint.depth || !hint.concepts || !hint.concepts.length) return null;
    const concept = hint.concepts[0];
    const p = hint.mastery && hint.mastery[concept];
    const pct = p == null ? '' : fmtNum(Math.round(p * 100)) + '%';
    return (
        <span className="inline-flex items-center gap-1.5 mb-2 ml-1.5 px-2 py-0.5 rounded-md bg-violet/10 text-violet text-[11px] font-medium" data-testid="hint-depth">
            <i className={hint.depth === 'gentle' ? 'bi bi-signpost-split' : 'bi bi-lightning'} aria-hidden="true" />
            {hint.depth === 'gentle' ? t('bilingual.hintGentle', { concept, pct }) : t('bilingual.hintNudge', { concept, pct })}
        </span>
    );
}
