// Voice input for the tutor (progressive): dictates into the question box with the Web
// Speech API in the interface language (bn-BD or en-US). The button is not rendered
// where the browser has no speech recognition, and dictation never sends the question.
import React, { useEffect, useRef, useState } from 'react';
import { ui } from '../components/ui';
import { getLanguage, t } from '../lib/i18n';

const IDLE = 'shrink-0 w-12 inline-flex items-center justify-center rounded-xl border border-white/10 bg-white/5 text-ink-muted hover:text-ink transition disabled:opacity-40';
const LISTENING = 'shrink-0 w-12 inline-flex items-center justify-center rounded-xl border border-rose/40 bg-rose/10 text-rose transition';

const Recognition = typeof window !== 'undefined' ? (window.SpeechRecognition || window.webkitSpeechRecognition) : null;

export const voiceInputSupported = () => !!Recognition;

export function VoiceInputButton({ value, onChange, disabled = false }) {
    const [listening, setListening] = useState(false);
    const recRef = useRef(null);
    const baseRef = useRef('');

    useEffect(() => () => { if (recRef.current) recRef.current.abort(); }, []);

    if (!Recognition) return null;

    const stop = () => { if (recRef.current) recRef.current.stop(); };
    const start = () => {
        let rec;
        try { rec = new Recognition(); } catch (e) { ui.toast(t('bilingual.voiceFailed'), 'error'); return; }
        rec.lang = getLanguage() === 'bn' ? 'bn-BD' : 'en-US';
        rec.interimResults = true;
        rec.continuous = false;
        rec.maxAlternatives = 1;
        baseRef.current = String(value || '').trim();
        rec.onresult = (event) => {
            let spoken = '';
            for (let i = 0; i < event.results.length; i += 1) spoken += event.results[i][0].transcript;
            spoken = spoken.trim();
            onChange(baseRef.current && spoken ? baseRef.current + ' ' + spoken : (baseRef.current || spoken));
        };
        rec.onerror = (event) => {
            if (event.error === 'not-allowed' || event.error === 'service-not-allowed') ui.toast(t('bilingual.micBlocked'), 'error');
            else if (event.error !== 'aborted' && event.error !== 'no-speech') ui.toast(t('bilingual.voiceFailed'), 'error');
        };
        rec.onend = () => { recRef.current = null; setListening(false); };
        recRef.current = rec;
        try { rec.start(); setListening(true); } catch (e) { recRef.current = null; ui.toast(t('bilingual.voiceFailed'), 'error'); }
    };

    return (
        <>
            <button type="button" onClick={listening ? stop : start} disabled={disabled} aria-pressed={listening}
                    aria-label={t('bilingual.voiceInput')} title={listening ? t('bilingual.listening') : t('bilingual.voiceInputHint')}
                    className={listening ? LISTENING : IDLE} data-testid="voice-input">
                <i className={listening ? 'bi bi-mic-fill' : 'bi bi-mic'} aria-hidden="true" />
            </button>
            <span className="sr-only" role="status">{listening ? t('bilingual.listening') : ''}</span>
        </>
    );
}
