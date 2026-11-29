// #/leaderboard: the global leaderboard - overall and per course, for this week,
// this month or all time.  The rules live in apps/quizzes/leaderboard.py; the API
// (GET /api/leaderboard/) sends the top 50, the viewer's own row and their courses.
//
// Layout: header (title + board and period switches), the course picker on the
// course board, then the board (podium for the top three, the ranked list with
// the top 8 + "Show all", the viewer's row pinned when it is not on screen) next
// to "Your rank" and "How points work".  State is kept in the hash query
// (#/leaderboard?scope=course&course=CSE2201&period=month) so boards can be linked.
import React, { useCallback, useEffect, useRef, useState } from 'react';
import { CountUp, EYEBROW, EmptyState, H1, PANEL, PanelHeader, btn } from '../components/ui';
import { API } from '../lib/api';
import { fmtNum, t } from '../lib/i18n';
import './leaderboard.css';

const SCOPES = ['overall', 'course'];
const PERIODS = ['week', 'month', 'all'];
/** Rows shown under the podium before "Show all". */
const LIST_FIRST = 8;
const MEDALS = { 1: 'gold', 2: 'silver', 3: 'bronze' };

function readHash() {
    const q = new URLSearchParams(window.location.hash.split('?')[1] || '');
    const scope = SCOPES.includes(q.get('scope')) ? q.get('scope') : 'overall';
    const period = PERIODS.includes(q.get('period')) ? q.get('period') : 'week';
    return { scope, period, course: q.get('course') || '' };
}

function writeHash({ scope, period, course }) {
    const q = new URLSearchParams();
    if (scope !== 'overall') q.set('scope', scope);
    if (scope === 'course' && course) q.set('course', course);
    if (period !== 'week') q.set('period', period);
    const query = q.toString();
    const next = `#/leaderboard${query ? `?${query}` : ''}`;
    if (window.location.hash !== next) window.history.replaceState(null, '', next);
}

const initial = (name) => ((name || '?').trim()[0] || '?').toUpperCase();
/** Accounts without a name are listed anonymously (never by username). */
const nameOf = (e) => e.name || t('leaderboard.aStudent');

/** A radio group of buttons: arrow keys move and choose, only the chosen one is a tab stop. */
function Segmented({ label, options, value, onChange, testId, chips = false }) {
    const refs = useRef({});
    const anyOn = options.some(o => o.id === value);
    const onKey = (e, i) => {
        const back = e.key === 'ArrowLeft' || e.key === 'ArrowUp';
        if (!back && e.key !== 'ArrowRight' && e.key !== 'ArrowDown') return;
        e.preventDefault();
        const next = options[(i + (back ? options.length - 1 : 1)) % options.length];
        onChange(next.id);
        if (refs.current[next.id]) refs.current[next.id].focus();
    };
    return (
        <div role="radiogroup" aria-label={label} data-testid={testId}
             className={chips ? 'lb-chips flex gap-2 overflow-x-auto max-w-full' : 'flex w-full sm:inline-flex sm:w-auto max-w-full p-1 rounded-2xl bg-white/5 border border-white/5 gap-1'}>
            {options.map((o, i) => {
                const on = o.id === value;
                const look = chips
                    ? `shrink-0 px-3.5 py-2 rounded-full text-sm border transition ${on ? 'bg-accent/15 border-accent/40 text-accent font-semibold' : 'bg-white/5 border-white/10 text-ink-muted hover:text-ink'}`
                    : `flex-1 sm:flex-none justify-center px-3 sm:px-4 py-2 rounded-xl text-sm font-medium transition inline-flex items-center gap-2 whitespace-nowrap ${on ? 'bg-accent/15 text-accent' : 'text-ink-muted hover:text-ink'}`;
                return (
                    <button key={o.id} ref={el => { refs.current[o.id] = el; }} type="button" role="radio" aria-checked={on}
                            tabIndex={on || (!anyOn && i === 0) ? 0 : -1} onClick={() => onChange(o.id)} onKeyDown={e => onKey(e, i)} title={o.title}
                            className={look}>
                        {o.icon && <i className={`bi ${o.icon}`} aria-hidden="true" />}{o.label}
                    </button>
                );
            })}
        </div>
    );
}

function YouBadge() {
    return <span className="lb-you ml-2 align-middle">{t('leaderboard.you')}</span>;
}

/** "12 correct · 40 cards · 1 viva" (only what the student did). */
function breakdown(e) {
    return [
        e.correct_answers ? t('leaderboard.nCorrect', { count: e.correct_answers }) : null,
        e.cards ? t('common.nCards', { count: e.cards }) : null,
        e.vivas ? t('leaderboard.nVivas', { count: e.vivas }) : null,
    ].filter(Boolean).join(' · ');
}

function PodiumSpot({ entry, place }) {
    const medal = MEDALS[entry.rank] || 'bronze';
    return (
        <li className={`lb-spot lb-${medal} lb-place-${place}`} data-testid="podium-spot">
            <span className="sr-only">{t('leaderboard.rankN', { rank: entry.rank })}</span>
            <span className="lb-crown" aria-hidden="true">{entry.rank === 1 && <i className="bi bi-trophy-fill" />}</span>
            <span className="lb-avatar" aria-hidden="true">{initial(entry.name)}</span>
            <p className="mt-3 text-sm sm:text-base font-semibold max-w-full truncate px-1">
                {nameOf(entry)}{entry.is_me && <YouBadge />}
            </p>
            <p className="font-display text-xl sm:text-2xl font-semibold tabular-nums leading-tight">
                {fmtNum(entry.points)}<span className="sr-only"> {t('leaderboard.pointsWord', { count: entry.points })}</span>
                <span className="text-xs font-sans font-medium text-ink-muted ml-1" aria-hidden="true">{t('leaderboard.ptsShort')}</span>
            </p>
            <div className="lb-step" aria-hidden="true"><span className="lb-step-num">{fmtNum(entry.rank)}</span></div>
        </li>
    );
}

function Podium({ entries }) {
    const top = entries.slice(0, 3);
    return (
        <ol className={`lb-podium lb-podium-${top.length}`} aria-label={t('leaderboard.topThree')}>
            {top.map((e, i) => <PodiumSpot key={`${e.rank}-${e.name}-${i}`} entry={e} place={i + 1} />)}
        </ol>
    );
}

function Row({ entry, pinned = false, medal = false }) {
    const ranked = entry.rank != null;
    // Without a podium (a small board) the top three still get their medal colour on the number.
    const tone = medal && ranked && MEDALS[entry.rank] ? `lb-${MEDALS[entry.rank]} lb-medal-num` : 'text-ink-muted';
    return (
        <div className={`lb-row ${entry.is_me ? 'lb-me' : ''} ${pinned ? 'lb-pinned-row' : ''}`}>
            <span className={`w-9 shrink-0 text-center font-mono text-sm tabular-nums ${tone}`}>
                {ranked ? fmtNum(entry.rank) : '–'}
            </span>
            <span className="lb-mini-avatar" aria-hidden="true">{initial(entry.name)}</span>
            <span className="flex-1 min-w-0">
                <span className="block font-medium truncate">{nameOf(entry)}{entry.is_me && <YouBadge />}</span>
                <span className="block text-xs text-ink-muted truncate">
                    {ranked ? (breakdown(entry) || '\u00a0') : t('leaderboard.noPointsYetShort')}
                </span>
            </span>
            <span className="shrink-0 text-right">
                <span className="block font-display text-lg font-semibold tabular-nums leading-tight">{fmtNum(entry.points)}</span>
                <span className="block text-[11px] text-ink-muted">{t('leaderboard.ptsShort')}</span>
            </span>
        </div>
    );
}

/** A podium needs three people; a smaller board is a plain list (it should look intentional, not half-built). */
const PODIUM_MIN = 3;

function Board({ data, title }) {
    const [all, setAll] = useState(false);
    const entries = data.entries;
    const podium = entries.length >= PODIUM_MIN;
    const rest = podium ? entries.slice(3) : entries;
    const shown = all ? rest : rest.slice(0, LIST_FIRST);
    const me = data.me;
    const visible = (podium ? entries.slice(0, 3) : []).concat(shown).some(e => e.is_me);
    // The viewer's own row is added below the list only when the list does not show it (outside
    // the top 50, below "Show all", unranked or hidden).  It floats at the window's bottom only on a
    // long list, and only inside the list's own box - never over the podium or the panel's header.
    const addMe = me && !visible;
    const floatMe = addMe && shown.length >= LIST_FIRST;
    return (
        <section className={`${PANEL} lb-board xl:col-span-2 xl:row-span-2`} aria-labelledby="lb-board-h" data-testid="leaderboard-board">
            <PanelHeader id="lb-board-h" icon="bi-trophy" title={title}
                         count={t('leaderboard.nRanked', { count: data.participants })} />
            {podium && <Podium entries={entries} />}
            {/* The list area is the floating row's containing block: it can cover list rows only, never the podium. */}
            <div className={podium ? 'mt-6' : 'mt-1'} data-testid="leaderboard-list-area">
                {rest.length > 0 && (
                    <ol className="space-y-1.5" aria-label={t('leaderboard.rankings')} data-testid="leaderboard-list">
                        {shown.map((e, i) => <li key={`${e.rank}-${e.name}-${i}`} className="item-in"><Row entry={e} medal={!podium} /></li>)}
                    </ol>
                )}
                {addMe && me.rank != null && me.rank > (podium ? 4 : 1) + shown.length && <p className="lb-gap mt-3" aria-hidden="true">···</p>}
                {addMe && (
                    <div className={`${floatMe ? 'lb-pinned' : ''} mt-2`} data-testid="leaderboard-me-pinned" data-floating={floatMe ? 'true' : 'false'}>
                        <Row entry={me} pinned={floatMe} />
                    </div>
                )}
                {!podium && (
                    <p className="mt-5 text-sm text-ink-muted flex flex-wrap items-center gap-x-2 gap-y-1" data-testid="leaderboard-sparse">
                        <i className="bi bi-people text-violet" aria-hidden="true" />
                        <span>{t('leaderboard.sparse', { count: entries.length })}</span>
                        <a href="#/quizzes" className="text-accent font-medium hover:underline">{t('leaderboard.takeQuiz')}</a>
                    </p>
                )}
            </div>
            {rest.length > LIST_FIRST && (
                <div className="mt-4 flex justify-center">
                    <button type="button" className={btn('ghost', 'sm')} onClick={() => setAll(a => !a)} aria-expanded={all}>
                        <i className={`bi ${all ? 'bi-chevron-up' : 'bi-chevron-down'}`} aria-hidden="true" />
                        {all ? t('leaderboard.showFewer') : t('leaderboard.showAll', { count: entries.length })}
                    </button>
                </div>
            )}
        </section>
    );
}

function YourRank({ data, period }) {
    const me = data.me;
    if (!me) return null;
    const stats = [
        ['bi-check2-circle', 'text-emerald', me.correct_answers, t('leaderboard.statCorrect')],
        ['bi-layers', 'text-violet', me.cards, t('leaderboard.statCards')],
        ['bi-mic', 'text-accent', me.vivas, t('leaderboard.statVivas')],
    ];
    return (
        <section className={`${PANEL} lb-mine order-first xl:order-none`} aria-labelledby="lb-mine-h" data-testid="leaderboard-me">
            <PanelHeader id="lb-mine-h" icon="bi-person-badge" title={t('leaderboard.yourRank')} />
            <div className="flex items-end justify-between gap-4">
                {me.rank != null ? (
                    <p className="font-display text-6xl font-semibold leading-none tracking-tight text-accent tabular-nums" data-testid="leaderboard-my-rank">
                        #{fmtNum(me.rank)}
                    </p>
                ) : (
                    <p className="font-display text-2xl sm:text-3xl font-semibold leading-tight" data-testid="leaderboard-my-rank">{t('leaderboard.notRankedYet')}</p>
                )}
                <div className="text-right pb-1 shrink-0">
                    <p className="font-display text-2xl font-semibold leading-none"><CountUp value={me.points} /></p>
                    <p className="text-xs text-ink-muted mt-1">{t('leaderboard.pointsWord', { count: me.points })}</p>
                </div>
            </div>
            <p className="text-sm text-ink-muted mt-3">
                {me.rank == null ? t(`leaderboard.notRanked.${period}`, { quiz: <a href="#/quizzes" className="text-accent font-medium hover:underline" data-testid="leaderboard-earn">{t('leaderboard.aQuiz')}</a> })
                    : me.hidden ? t('leaderboard.hiddenRank')
                        : t('leaderboard.ofCount', { count: data.participants })}
            </p>
            <dl className="grid grid-cols-3 gap-2 mt-4 text-center">
                {stats.map(([icon, tone, value, label]) => (
                    <div key={label} className="rounded-2xl bg-white/5 py-2.5 px-1 flex flex-col-reverse">
                        <dt className="text-[11px] text-ink-muted"><i className={`bi ${icon} ${tone} mr-1`} aria-hidden="true" />{label}</dt>
                        <dd className="font-display text-xl font-semibold tabular-nums">{fmtNum(value)}</dd>
                    </div>
                ))}
            </dl>
            {me.hidden && (
                <p className="mt-4 text-xs text-ink-muted flex items-start gap-2" data-testid="leaderboard-hidden-note">
                    <i className="bi bi-eye-slash mt-0.5" aria-hidden="true" />
                    <span>{t('leaderboard.hiddenNote', { settings: <a href="#/settings" className="text-accent hover:underline">{t('common.settings')}</a> })}</span>
                </p>
            )}
        </section>
    );
}

function HowPoints({ rules }) {
    const r = rules || { quiz_correct: 10, card: 1, card_daily_cap: 200, viva_max: 50 };
    const items = [
        ['bi-patch-question', 'text-accent', t('leaderboard.howQuiz', { points: r.quiz_correct })],
        ['bi-layers', 'text-violet', t('leaderboard.howCards', { points: r.card, cap: r.card_daily_cap })],
        ['bi-mic', 'text-emerald', t('leaderboard.howViva', { max: r.viva_max })],
        ['bi-shield-lock', 'text-ink-muted', t('leaderboard.howPrivacy', { settings: <a href="#/settings" className="text-accent hover:underline">{t('common.settings')}</a> })],
    ];
    return (
        <details className={`${PANEL} lb-how group`} data-testid="leaderboard-how">
            <summary className="flex items-center gap-3 cursor-pointer list-none">
                <span className="w-8 h-8 shrink-0 rounded-xl bg-white/5 border border-white/5 flex items-center justify-center" aria-hidden="true">
                    <i className="bi bi-info-circle text-accent" />
                </span>
                <span className="font-display text-lg font-semibold flex-1">{t('leaderboard.howTitle')}</span>
                <i className="bi bi-chevron-down text-ink-muted transition group-open:rotate-180" aria-hidden="true" />
            </summary>
            <ul className="mt-4 space-y-3 text-sm">
                {items.map(([icon, tone, text], i) => (
                    <li key={i} className="flex items-start gap-3">
                        <i className={`bi ${icon} ${tone} mt-0.5`} aria-hidden="true" />
                        <span>{text}</span>
                    </li>
                ))}
            </ul>
        </details>
    );
}

function Skeleton() {
    return (
        <div className="grid grid-cols-1 xl:grid-cols-3 gap-6 items-start animate-pulse" aria-busy="true" aria-label={t('leaderboard.loading')}>
            <div className="xl:col-span-2 rounded-3xl bg-white/5 p-5">
                <div className="grid grid-cols-3 gap-3 items-end h-56">
                    <div className="h-32 rounded-2xl bg-white/5" /><div className="h-48 rounded-2xl bg-white/5" /><div className="h-24 rounded-2xl bg-white/5" />
                </div>
                <div className="mt-6 space-y-2">{[0, 1, 2, 3].map(i => <div key={i} className="h-14 rounded-2xl bg-white/5" />)}</div>
            </div>
            <div className="h-56 rounded-3xl bg-white/5" />
        </div>
    );
}

export function LeaderboardPage() {
    const [params, setParams] = useState(readHash);
    const [state, setState] = useState({ loading: true, data: null, error: '' });
    const [attempt, setAttempt] = useState(0);
    // The course the server picked for a course board opened without one: already loaded.
    const resolved = useRef('');
    const { scope, period, course } = params;

    useEffect(() => { writeHash(params); }, [params]);
    // A link to another board while this page is open (e.g. the nav entry, a typed URL):
    // the route stays mounted, so follow the hash.  writeHash's replaceState fires no hashchange.
    useEffect(() => {
        const follow = () => {
            if (!window.location.hash.startsWith('#/leaderboard')) return;
            const next = readHash();
            setParams(p => (p.scope === next.scope && p.period === next.period && p.course === next.course ? p : next));
        };
        window.addEventListener('hashchange', follow);
        return () => window.removeEventListener('hashchange', follow);
    }, []);

    useEffect(() => {
        if (scope === 'course' && course && course === resolved.current) { resolved.current = ''; return undefined; }
        resolved.current = '';
        let alive = true;
        const q = new URLSearchParams({ scope, period });
        if (scope === 'course' && course) q.set('course', course);
        setState(s => ({ ...s, loading: true, error: '' }));
        API.get(`/leaderboard/?${q}`).then(data => {
            if (!alive || !data) return;
            setState({ loading: false, data, error: '' });
            if (scope === 'course' && data.course && data.course.key !== course) {
                resolved.current = data.course.key;
                setParams(p => ({ ...p, course: data.course.key }));
            }
        }).catch(err => {
            if (!alive) return;
            // A stale link to a course the student no longer has: show their first course instead.
            if (err.status === 404 && scope === 'course' && course) { setParams(p => ({ ...p, course: '' })); return; }
            setState(s => ({ ...s, loading: false, error: err.message || t('leaderboard.loadFailed') }));
        });
        return () => { alive = false; };
    }, [scope, period, course, attempt]);

    const set = useCallback((patch) => setParams(p => ({ ...p, ...patch })), []);
    const data = state.data;
    const courses = (data && data.courses) || [];
    const boardTitle = data && data.course
        ? `${data.course.code} · ${data.course.title}`
        : t('leaderboard.everyone');
    const lead = data && data.scope === 'course' && data.course
        ? t('leaderboard.leadCourse', { code: data.course.code })
        : t(`leaderboard.lead.${period}`);
    const emptyActions = (
        <>
            <a href="#/quizzes" className={btn('primary')}><i className="bi bi-patch-question" aria-hidden="true" />{t('leaderboard.takeQuiz')}</a>
            <a href="#/review" className={btn('ghost')}><i className="bi bi-layers" aria-hidden="true" />{t('leaderboard.reviewCards')}</a>
        </>
    );

    let body;
    if (state.error && !data) {
        body = <EmptyState icon="bi-wifi-off" title={t('leaderboard.loadFailed')} desc={state.error}
                           action={<button type="button" className={btn('primary')} onClick={() => setAttempt(a => a + 1)}>{t('leaderboard.tryAgain')}</button>} />;
    } else if (!data) {
        body = <Skeleton />;
    } else if (data.scope === 'course' && !data.course) {
        body = <EmptyState icon="bi-journal-bookmark" title={t('leaderboard.noCourseTitle')} desc={t('leaderboard.noCourseDesc')}
                           action={<a href="#/courses" className={btn('primary')}><i className="bi bi-plus-lg" aria-hidden="true" />{t('leaderboard.addCourse')}</a>} />;
    } else {
        const empty = data.entries.length === 0;
        body = (
            <div className={`grid grid-cols-1 xl:grid-cols-3 xl:grid-rows-[auto_1fr] gap-6 items-start ${state.loading ? 'opacity-60 transition-opacity' : ''}`} aria-busy={state.loading}>
                {empty ? (
                    <div className="xl:col-span-2 xl:row-span-2" data-testid="leaderboard-empty">
                        <EmptyState icon="bi-trophy" title={t(`leaderboard.empty.${data.period}`)} desc={t('leaderboard.emptyDesc')} action={emptyActions} />
                    </div>
                ) : (
                    <Board key={`${data.scope}-${data.course ? data.course.key : ''}-${data.period}`} data={data} title={boardTitle} />
                )}
                <YourRank data={data} period={data.period} />
                <HowPoints rules={data.rules} />
            </div>
        );
    }

    return (
        <div className="space-y-6 page-enter">
            <header className="flex flex-col lg:flex-row lg:items-end justify-between gap-5">
                <div className="min-w-0">
                    <p className={EYEBROW}>{t('nav.group.practise')}</p>
                    <h1 className={H1}>{t('leaderboard.title')}</h1>
                    <p className="text-ink-muted mt-2">{lead}</p>
                </div>
                <div className="flex flex-col sm:flex-row sm:flex-wrap gap-3 lg:justify-end">
                    <Segmented label={t('leaderboard.scopeLabel')} value={scope} onChange={v => set({ scope: v })} testId="leaderboard-scope"
                               options={[
                                   { id: 'overall', icon: 'bi-globe2', label: t('leaderboard.overall') },
                                   { id: 'course', icon: 'bi-journal-bookmark', label: t('leaderboard.course') },
                               ]} />
                    <Segmented label={t('leaderboard.periodLabel')} value={period} onChange={v => set({ period: v })} testId="leaderboard-period"
                               options={PERIODS.map(p => ({ id: p, label: t(`leaderboard.period.${p}`) }))} />
                </div>
            </header>
            {scope === 'course' && courses.length > 0 && (
                <Segmented chips label={t('leaderboard.courseLabel')} value={course || (data && data.course ? data.course.key : '')}
                           onChange={v => set({ course: v })} testId="leaderboard-courses"
                           options={courses.map(c => ({ id: c.key, label: c.code, title: c.title }))} />
            )}
            {state.error && data && <p className="text-sm text-rose" role="alert">{state.error}</p>}
            {body}
        </div>
    );
}
