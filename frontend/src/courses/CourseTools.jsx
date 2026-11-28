// The course page's study tools: one row of tiles under the header (a swipeable row on
// phones), instead of a wall of buttons that squeezed the course description.
import React from 'react';
import { t } from '../lib/i18n';
import { vivaLink } from '../viva/links';

const ITEM = 'snap-start shrink-0 w-[13.5rem] lg:w-auto';
const TILE = 'h-full w-full glass rounded-2xl p-3.5 flex items-center gap-3 text-left lift transition hover:bg-white/[0.06] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent/70';

function Tile({ icon, label, hint, tone = 'accent', ...props }) {
    const toneCls = tone === 'violet' ? 'bg-violet/15 text-violet' : 'bg-accent/10 text-accent';
    const body = (
        <>
            <span className={`w-10 h-10 shrink-0 rounded-xl flex items-center justify-center ${toneCls}`}>
                {props.busy ? <span className="spinner" aria-hidden="true" /> : <i className={`bi ${icon} text-lg`} aria-hidden="true" />}
            </span>
            <span className="min-w-0">
                <span className="block text-sm font-medium leading-tight">{label}</span>
                <span className="block text-xs text-ink-muted mt-0.5 line-clamp-2">{hint}</span>
            </span>
        </>
    );
    if (props.href) return <a href={props.href} className={TILE} data-testid={props.testId}>{body}</a>;
    return (
        <button type="button" onClick={props.onClick} disabled={props.busy} aria-busy={props.busy || undefined}
                className={TILE + (tone === 'violet' ? ' border-violet/30' : '')} data-testid={props.testId}>{body}</button>
    );
}

/** ``onQuiz`` makes a quiz (``quizCount`` questions); ``generating`` shows its progress. */
export function CourseTools({ courseId, onQuiz, generating, quizCount = 5 }) {
    return (
        <nav aria-label={t('courses.toolsLabel')} className="-mx-4 sm:mx-0">
            <ul className="flex gap-3 overflow-x-auto snap-x snap-mandatory px-4 sm:px-0 pb-2 lg:pb-0 lg:grid lg:grid-cols-5 lg:overflow-visible scroll-px-4">
                <li className={ITEM}><Tile tone="violet" icon="bi-stars" label={generating ? t('courses.generating') : t('courses.generateQuiz')}
                                               hint={t('freshQuiz.tileHint', { count: quizCount })} onClick={onQuiz} busy={generating} testId="course-quiz" /></li>
                <li className={ITEM}><Tile icon="bi-graph-up-arrow" label={t('forecast.openForecast')} hint={t('nav.hint.forecast')}
                                               href={`#/forecast/${courseId}`} testId="course-forecast" /></li>
                <li className={ITEM}><Tile icon="bi-pencil-square" label={t('marking.title')} hint={t('courses.toolHint.mark')}
                                               href={`#/mark/${courseId}`} testId="course-mark" /></li>
                <li className={ITEM}><Tile icon="bi-mic" label={t('viva.openViva')} hint={t('nav.hint.viva')}
                                               href={vivaLink(courseId)} testId="course-viva" /></li>
                <li className={ITEM}><Tile icon="bi-play-btn" label={t('watch.open')} hint={t('nav.hint.watch')}
                                               href={`#/watch/${courseId}`} testId="course-watch" /></li>
            </ul>
        </nav>
    );
}
