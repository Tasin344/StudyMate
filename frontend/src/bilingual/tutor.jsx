// Bangla-English pieces of the AI tutor: the answer-language choice, the
// "Searched your material for: ..." line and the note on how a hint was adapted to
// the student's mastery.
import React, { useId, useState } from 'react';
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

export function AnswerLanguageSelect({ disabled = false }) {
    const [value, setValue] = useState(getAnswerLanguage);
    const id = useId();
    const change = (e) => {
        setValue(e.target.value);
        try { window.localStorage.setItem(STORAGE_KEY, e.target.value); } catch (err) { /* private mode: the choice lasts for this page */ }
    };
    return (
        <span className="inline-flex items-center gap-1.5 text-xs text-ink-muted" title={t('bilingual.answerLanguageHint')}>
            <i className="bi bi-translate" aria-hidden="true" />
            <label htmlFor={id} className="sr-only">{t('bilingual.answerLanguage')}</label>
            <select id={id} value={value} onChange={change} disabled={disabled} data-testid="answer-language"
                    className="px-2 py-1 rounded-lg bg-white/5 border border-white/10 text-ink text-xs focus:border-accent focus:outline-none">
                <option value="auto">{t('bilingual.answerAuto')}</option>
                {LANGUAGES.map(l => <option key={l.code} value={l.code}>{l.label}</option>)}
            </select>
        </span>
    );
}

// The English query a Bangla/Banglish question was searched with.
export function RetrievalQueryLine({ query }) {
    if (!query || !query.text) return null;
    return (
        <p className="mb-2 flex items-start gap-1.5 text-[11px] text-ink-muted" data-testid="retrieval-query">
            <i className="bi bi-translate text-violet mt-px" aria-hidden="true" />
            <span>{t('bilingual.searchedFor', { query: <span className="text-ink font-medium" lang="en">{query.text}</span> })}</span>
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
