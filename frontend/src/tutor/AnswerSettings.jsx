// The tutor composer's "Answer settings": one quiet chip under the question box that shows the current
// choice ("Explain · Auto · Strict") and opens upward into the answer mode, strict mode and answer
// language - the controls that used to take two rows above the box. Each keeps its role and name
// (radiogroup "Answer mode", switch "Strict mode", radiogroup "Answer language").
import React, { useEffect, useRef, useState } from 'react';
import { LANGUAGES, t } from '../lib/i18n';
import { StrictToggle } from './Verification';
import { AnswerLanguageSelect, getAnswerLanguage } from '../bilingual/tutor';

const SUB = 'text-[11px] font-semibold text-ink-muted uppercase tracking-widest mb-1.5';

export function AnswerSettings({ modes, style, onStyle, strict, onStrict, disabled = false }) {
    const [open, setOpen] = useState(false);
    const [lang, setLang] = useState(getAnswerLanguage);
    const ref = useRef(null);
    const triggerRef = useRef(null);

    useEffect(() => {
        if (!open) return undefined;
        const close = (refocus) => { setOpen(false); if (refocus && triggerRef.current) triggerRef.current.focus(); };
        const onDown = (e) => { if (ref.current && !ref.current.contains(e.target)) close(false); };
        const onKey = (e) => { if (e.key === 'Escape') { e.stopPropagation(); close(true); } };
        // Tabbing out of the panel closes it (it is not a modal).
        const onFocusOut = (e) => { if (ref.current && e.relatedTarget && !ref.current.contains(e.relatedTarget)) close(false); };
        document.addEventListener('mousedown', onDown);
        document.addEventListener('keydown', onKey);
        const node = ref.current;
        if (node) node.addEventListener('focusout', onFocusOut);
        const current = node && node.querySelector('[role="dialog"] [role="radio"][aria-checked="true"]');
        if (current) current.focus({ preventScroll: true });
        return () => {
            document.removeEventListener('mousedown', onDown);
            document.removeEventListener('keydown', onKey);
            if (node) node.removeEventListener('focusout', onFocusOut);
        };
    }, [open]);

    const mode = modes.find(m => m.id === style) || modes[0];
    const langLabel = lang === 'auto' ? t('bilingual.answerAuto') : ((LANGUAGES.find(l => l.code === lang) || {}).label || lang);
    const summary = [mode.label, langLabel, strict ? t('tutor.strictShort') : null].filter(Boolean).join(' · ');

    return (
        <div className="relative min-w-0" ref={ref}>
            <button ref={triggerRef} type="button" onClick={() => setOpen(o => !o)} aria-haspopup="dialog" aria-expanded={open}
                    disabled={disabled} data-testid="answer-settings" title={t('tutor.answerSettingsHint')}
                    className="max-w-full inline-flex items-center gap-1.5 h-7 px-2.5 rounded-lg border border-white/10 text-xs font-medium text-ink-muted hover:text-ink hover:bg-white/5 transition-colors disabled:opacity-50">
                <i className="bi bi-sliders2 shrink-0" aria-hidden="true" />
                <span className="sr-only">{t('tutor.answerSettings')}: </span>
                <span className="truncate" data-testid="answer-settings-summary">{summary}</span>
                <i className={`bi bi-chevron-up text-[10px] shrink-0 transition-transform ${open ? '' : 'rotate-180'}`} aria-hidden="true" />
            </button>
            {open && (
                <div role="dialog" aria-label={t('tutor.answerSettings')} data-testid="answer-settings-panel"
                     className="zoom-in origin-bottom-left absolute bottom-full left-0 mb-2 w-[19rem] max-w-[calc(100vw-3rem)] menu-surface rounded-2xl p-3.5 z-40 shadow-2xl space-y-3.5">
                    <div>
                        <p className={SUB} aria-hidden="true">{t('tutor.answerMode')}</p>
                        <div role="radiogroup" aria-label={t('tutor.answerMode')} className="flex p-0.5 rounded-xl bg-white/5 border border-white/10">
                            {modes.map(m => {
                                const on = style === m.id;
                                return (
                                    <button key={m.id} type="button" role="radio" aria-checked={on} title={m.hint}
                                            onClick={() => onStyle(m.id)} disabled={disabled}
                                            className={'flex-1 px-2 py-1.5 rounded-lg text-xs font-medium inline-flex items-center justify-center gap-1 transition-colors '
                                                + (on ? 'bg-violet/20 text-violet' : 'text-ink-muted hover:text-ink')}>
                                        <i className={'bi ' + m.icon} aria-hidden="true" />{m.label}
                                    </button>
                                );
                            })}
                        </div>
                        <p className="text-[11px] text-ink-muted mt-1.5">{mode.hint}</p>
                    </div>
                    <div>
                        <p className={SUB} aria-hidden="true">{t('bilingual.answerLanguage')}</p>
                        <AnswerLanguageSelect disabled={disabled} onChange={setLang} />
                    </div>
                    <div className="pt-3 border-t border-white/10">
                        <StrictToggle on={strict} onChange={onStrict} disabled={disabled} />
                        <p className="text-[11px] text-ink-muted mt-1.5">{t('selfCheck.strictModeHint')}</p>
                    </div>
                </div>
            )}
        </div>
    );
}
