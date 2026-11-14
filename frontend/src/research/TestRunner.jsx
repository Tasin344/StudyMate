// Runs one study test (pre or post): every question on one page, radio
// options, submit once everything is answered.  Questions are built by the
// server from the student's own concepts (apps/research/assessments.py); the
// stem is translated here, the concept names and definitions come from the
// material.
import React, { useState } from 'react';
import { btn } from '../components/ui';
import { API } from '../lib/api';
import { t } from '../lib/i18n';

function stemText(item) {
    if (item.stem === 'describe') return t('research.item.describe', { name: item.concept });
    if (item.stem === 'identify') return t('research.item.identify');
    return t('research.item.statement', { name: item.concept });
}

function optionLabel(item, option, index) {
    if (item.question_type === 'true_false') return index === 0 ? t('research.item.true') : t('research.item.false');
    return option;
}

export function TestRunner({ test, onSubmitted }) {
    const [answers, setAnswers] = useState({});
    const [busy, setBusy] = useState(false);
    const [error, setError] = useState('');
    const items = test.items || [];
    const answered = items.filter(item => answers[item.id] !== undefined).length;
    const complete = answered === items.length && items.length > 0;

    const submit = async (e) => {
        e.preventDefault();
        if (!complete || busy) return;
        setBusy(true);
        setError('');
        try {
            const result = await API.post(`/research/assessments/${test.id}/submit/`, { answers });
            onSubmitted(result);
        } catch {
            setError(t('research.test.submitFailed'));
            setBusy(false);
        }
    };

    return (
        <form onSubmit={submit} className="space-y-4" aria-describedby="study-test-progress">
            <ol className="space-y-4">
                {items.map((item, index) => (
                    <li key={item.id} className="glass rounded-3xl p-5">
                        <fieldset>
                            <legend className="font-medium leading-relaxed">
                                <span className="text-ink-muted font-mono text-xs mr-2">{t('research.test.number', { n: index + 1 })}</span>
                                {stemText(item)}
                            </legend>
                            {item.statement && (
                                <blockquote className="mt-3 border-l-2 border-accent/50 pl-3 text-ink-muted italic">“{item.statement}”</blockquote>
                            )}
                            <div className="mt-3 grid gap-2">
                                {item.options.map((option, i) => {
                                    const id = `item-${item.id}-${i}`;
                                    const chosen = answers[item.id] === i;
                                    return (
                                        <label key={id} htmlFor={id}
                                               className={`flex items-start gap-3 p-3 rounded-xl border cursor-pointer transition ${chosen ? 'border-accent bg-accent/10' : 'border-white/10 hover:border-white/25'}`}>
                                            <input id={id} type="radio" name={`item-${item.id}`} className="mt-1 w-4 h-4 shrink-0 accent-accent"
                                                   checked={chosen} onChange={() => setAnswers(a => ({ ...a, [item.id]: i }))} />
                                            <span className="min-w-0 break-words">{optionLabel(item, option, i)}</span>
                                        </label>
                                    );
                                })}
                            </div>
                        </fieldset>
                    </li>
                ))}
            </ol>
            <div className="glass rounded-3xl p-4 flex flex-wrap items-center justify-between gap-3">
                <p id="study-test-progress" className="text-sm text-ink-muted" aria-live="polite">
                    {t('research.test.progress', { answered, total: items.length })}
                </p>
                <button type="submit" className={btn('primary')} disabled={!complete || busy}>
                    <i className="bi bi-send-check" aria-hidden="true" />{busy ? t('research.test.submitting') : t('research.test.submit')}
                </button>
            </div>
            {error && <p role="alert" className="text-sm text-rose">{error}</p>}
        </form>
    );
}
