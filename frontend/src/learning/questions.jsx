// Question-type inputs and graded-result rendering for QuizRunner.
import React from 'react';
import { FIELD } from '../components/ui';
import { t } from '../lib/i18n';

export const SHORT_ANSWER_MAX = 2000;

export const TYPE_LABEL = { get mcq() { return t('questions.multipleChoice'); }, get true_false() { return t('questions.trueOrFalse'); }, get short_answer() { return t('questions.shortAnswer'); } };

// Whether a question counts as answered for the progress bar and the submit check.
export function isAnswered(q, value) {
    if (q.question_type === 'short_answer') return !!String(value || '').trim();
    return value !== undefined && value !== null;
}

export function TrueFalseChoice({ q, value, onChange }) {
    const opts = [{ index: 0, label: t('questions.true'), icon: 'bi-check2-circle' }, { index: 1, label: t('questions.false'), icon: 'bi-x-circle' }];
    return (
        <div className="grid grid-cols-2 gap-3" role="radiogroup" aria-label={t('questions.trueOrFalse')}>
            {opts.map(o => {
                const chosen = value === o.index;
                return (
                    <button key={o.index} type="button" role="radio" aria-checked={chosen} onClick={() => onChange(o.index)}
                            className={`flex items-center justify-center gap-2 py-4 rounded-2xl border text-base font-semibold transition ${chosen ? 'bg-accent/15 border-accent/50 text-ink pop-in' : 'bg-white/5 border-white/10 text-ink-muted hover:bg-white/10 hover:text-ink'}`}>
                        <i className={`bi ${o.icon} text-lg`} aria-hidden="true" />{o.label}
                    </button>
                );
            })}
        </div>
    );
}

export function ShortAnswerField({ q, value, onChange }) {
    const text = value || '';
    const id = 'sa-' + q.id;
    const near = text.length > SHORT_ANSWER_MAX * 0.9;
    return (
        <div>
            <label htmlFor={id} className="sr-only">{t('common.yourAnswer')}</label>
            <textarea id={id} value={text} onChange={e => onChange(e.target.value.slice(0, SHORT_ANSWER_MAX))} maxLength={SHORT_ANSWER_MAX}
                      rows={3} placeholder={t('questions.answerInOneToThree')} className={FIELD + ' resize-y min-h-[96px]'} aria-describedby={id + '-count'} />
            <p id={id + '-count'} className={`mt-1.5 text-xs text-right tabular-nums ${near ? 'text-accent' : 'text-ink-muted'}`}>{text.length} / {SHORT_ANSWER_MAX}</p>
        </div>
    );
}

// Status of a graded answer: full credit, partial credit or none.
export function gradeTone(r) {
    if (r.is_correct) return 'correct';
    if (Number(r.score) > 0) return 'partial';
    return 'wrong';
}

const TONE = {
    correct: { ring: 'border-emerald/25', chip: 'bg-emerald/15 text-emerald', icon: 'bi-check-lg', get label() { return t('questions.correct'); } },
    partial: { ring: 'border-accent/30', chip: 'bg-accent/15 text-accent', icon: 'bi-circle-half', get label() { return t('questions.partialCredit'); } },
    wrong: { ring: 'border-rose/25', chip: 'bg-rose/15 text-rose', icon: 'bi-x-lg', get label() { return t('questions.incorrect'); } },
};
export const toneStyles = (r) => TONE[gradeTone(r)];

const fmtPoints = (n) => String(Math.round(Number(n || 0) * 100) / 100);

export function ShortAnswerResult({ r }) {
    const pct = Math.round(Number(r.score || 0) * 100);
    const tone = gradeTone(r);
    return (
        <div className="space-y-3 sm:ml-10">
            <div className="rounded-xl border border-white/10 bg-white/5 p-3">
                <p className="text-[11px] uppercase tracking-widest text-ink-muted mb-1">{t('common.yourAnswer')}</p>
                {r.your_answer ? <p className="text-sm whitespace-pre-wrap break-words">{r.your_answer}</p> : <p className="text-sm text-ink-muted">{t('common.notAnswered')}</p>}
            </div>
            <div className="flex flex-wrap items-center gap-2 text-xs">
                <span className={`px-2.5 py-1 rounded-full font-semibold ${TONE[tone].chip}`}>{pct}% · {t('questions.pointsScore', { count: Number(r.points), earned: fmtPoints(r.points_earned), total: fmtPoints(r.points) })}</span>
                <span className="text-ink-muted">{r.graded_by === 'ai' ? <><i className="bi bi-stars text-violet mr-1" />{t('questions.gradedByAi')}</> : r.graded_by === 'local' ? t('questions.gradedByKeyPointMatch') : null}</span>
            </div>
            {r.feedback && <p className="text-sm"><i className="bi bi-chat-left-text text-violet mr-1.5" />{r.feedback}</p>}
            {r.answer_text && (
                <div className="rounded-xl border border-emerald/20 bg-emerald/5 p-3">
                    <p className="text-[11px] uppercase tracking-widest text-emerald mb-1">{t('questions.modelAnswer')}</p>
                    <p className="text-sm">{r.answer_text}</p>
                </div>
            )}
        </div>
    );
}
