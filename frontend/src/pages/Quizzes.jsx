import React, { useState, useEffect } from 'react';
import { AnimatedBar, CountUp, EYEBROW, EmptyState, FilterChips, H1, ICON_BTN, LoadingSkeleton, ProgressRing, btn, ui } from '../components/ui';
import { API, getAll, listOf } from '../lib/api';
import { QuizCard, QuizRunner } from './Courses';
import {
    OfflineChip, cacheDecks, cacheDueCards, cachedDecks, cachedDueCards, enqueueReview, forgetCard,
    isNetworkError, isSyncing, newReviewId, subscribe, useOnline,
} from '../learning/offlineReview';
import { PracticeMistakesButton } from '../learning/practice';
import { NewQuestionsButton, settingsOf } from '../learning/freshQuiz';
import { ShareModal } from '../learning/sharing';
import { t } from '../lib/i18n';
import { GlossaryText } from '../bilingual/glossary';

// ─── Quizzes ───────────────────────────────────────────────────────────────────
export function QuizzesPage({ quizId }) {
    const [quizzes, setQuizzes] = useState([]);
    const [loading, setLoading] = useState(true);
    const [filter, setFilter] = useState('all');
    const [query, setQuery] = useState('');
    const [sharing, setSharing] = useState(null);

    useEffect(() => {
        if (quizId) return undefined;
        let alive = true;
        getAll('/quizzes/').then(q => { if (alive) { setQuizzes(q); setLoading(false); } }).catch(() => { if (alive) setLoading(false); });
        return () => { alive = false; };
    }, [quizId]);

    if (quizId) return <QuizRunner quizId={quizId} exitLabel={t('quizzes.allQuizzes')} onExit={() => { window.location.hash = '#/quizzes'; }} />;
    if (loading) return <LoadingSkeleton />;

    const removeQuiz = async (q) => {
        const ok = await ui.confirm({ title: t('common.deleteThisQuiz'), body: t('common.itsAttemptsAndScoresAre'), confirmLabel: t('common.delete'), danger: true });
        if (!ok) return;
        try { await API.delete('/quizzes/' + q.id + '/'); setQuizzes(prev => prev.filter(x => x.id !== q.id)); ui.toast(t('common.quizDeleted'), 'success'); }
        catch (e) { ui.toast(e.message, 'error'); }
    };

    const codes = Array.from(new Set(quizzes.map(q => q.course_code).filter(Boolean))).sort();
    const shown = quizzes.filter(q => (filter === 'all' || q.course_code === filter) && (!query || String(q.title).toLowerCase().includes(query.toLowerCase())));
    const groups = codes.filter(c => filter === 'all' || c === filter).map(code => ({ code, items: shown.filter(q => q.course_code === code) })).filter(g => g.items.length);
    const attempted = quizzes.filter(q => q.best_score != null);
    const avgBest = attempted.length ? attempted.reduce((s, q) => s + Number(q.best_score), 0) / attempted.length : 0;
    // With a course chip selected, practise that course's mistakes; otherwise the latest ones.
    const filterCourseId = filter === 'all' ? null : (quizzes.find(q => q.course_code === filter) || {}).course;

    return (
        <div className="space-y-6">
            <header className="flex flex-col md:flex-row md:items-end justify-between gap-4">
                <div>
                    <p className={EYEBROW}>{t('common.quizzes')}</p>
                    <h1 className={H1}>{t('quizzes.testYourself')}</h1>
                    <p className="text-ink-muted mt-2">{t('common.nQuizzes', { count: quizzes.length })} · {t('quizzes.nAttempted', { count: attempted.length })}{attempted.length ? ' · ' + t('quizzes.avgBest', { pct: Math.round(avgBest) }) : ''}</p>
                </div>
                <div className="flex flex-wrap gap-2">
                    {attempted.length > 0 && <PracticeMistakesButton courseId={filterCourseId} onCreated={q => { window.location.hash = '#/quizzes/' + q.id; }} />}
                    <a href="#/review" className={btn('ghost')}><i className="bi bi-layers" />{t('common.flashcardReview')}</a>
                </div>
            </header>
            {quizzes.length === 0 ? (
                <EmptyState icon="bi-patch-question" title={t('common.noQuizzesYet')} desc={t('quizzes.openACourseAndPress')}
                            action={<a href="#/courses" className={btn('primary')}>{t('common.goToCourses')}</a>} />
            ) : (
                <>
                    <div className="flex flex-col sm:flex-row gap-3 sm:items-center">
                        <div className="relative sm:w-72">
                            <i className="bi bi-search absolute left-3.5 top-1/2 -translate-y-1/2 text-ink-muted text-sm" />
                            <input value={query} onChange={e => setQuery(e.target.value)} placeholder={t('quizzes.searchQuizzes')} aria-label={t('quizzes.searchQuizzes')}
                                   className="w-full pl-10 pr-3 py-2.5 rounded-xl bg-white/5 border border-white/10 text-sm focus:border-accent focus:outline-none" />
                        </div>
                        <FilterChips options={[{ id: 'all', label: t('common.allCourses') }].concat(codes.map(c => ({ id: c, label: c })))} value={filter} onChange={setFilter} />
                    </div>
                    {groups.length === 0 && <EmptyState icon="bi-search" title={t('common.noMatches')} desc={t('common.tryAnotherSearchOrCourse')} />}
                    {groups.map(g => {
                        // "New questions" for the course: like its latest generated quiz (else its latest quiz).
                        const model = g.items.find(q => q.source === 'generated') || g.items[0];
                        return (
                        <section key={g.code} aria-labelledby={'qg-' + g.code}>
                            <div className="flex items-center justify-between gap-3 mb-3">
                                <h2 id={'qg-' + g.code} className="flex items-baseline gap-3 min-w-0">
                                    <span className="font-display text-xl font-semibold truncate">{g.code}</span>
                                    <span className="text-xs text-ink-muted shrink-0">{t('quizzes.countQuizzes', { count: g.items.length })}</span>
                                </h2>
                                <NewQuestionsButton size="sm" className="shrink-0" settings={{ ...settingsOf(model), kind: 'generated' }} courseId={model.course}
                                                    ariaLabel={t('freshQuiz.newQuestionsFor', { code: g.code })} testId={'new-questions-' + g.code}
                                                    onCreated={q => { window.location.hash = '#/quizzes/' + q.id; }} />
                            </div>
                            <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4 stagger">
                                {g.items.map((q, i) => <QuizCard key={q.id} q={q} index={i} onRemove={removeQuiz} onShare={setSharing} onStart={x => { window.location.hash = '#/quizzes/' + x.id; }} />)}
                            </div>
                        </section>
                        );
                    })}
                </>
            )}
            {sharing && <ShareModal kind="quiz" id={sharing.id} title={sharing.title} onClose={() => setSharing(null)} />}
        </div>
    );
}

// ─── Flashcard review (spaced repetition) ─────────────────────────────────────
export const RATINGS = [
    { quality: 1, get label() { return t('quizzes.again'); }, get hint() { return t('quizzes.forgot'); }, cls: 'bg-rose/10 text-rose border-rose/25 hover:bg-rose/20' },
    { quality: 3, get label() { return t('quizzes.hard'); }, get hint() { return t('quizzes.struggled'); }, cls: 'bg-accent/10 text-accent border-accent/25 hover:bg-accent/20' },
    { quality: 4, get label() { return t('quizzes.good'); }, get hint() { return t('quizzes.recalled'); }, cls: 'bg-emerald/10 text-emerald border-emerald/25 hover:bg-emerald/20' },
    { quality: 5, get label() { return t('quizzes.easy'); }, get hint() { return t('quizzes.instant'); }, cls: 'bg-violet/10 text-violet border-violet/25 hover:bg-violet/20' },
];

// Due cards of a deck, kept on the device for offline review.
const fetchDueCards = (deck) => API.get(`/decks/${deck.id}/due/`).then((cards) => {
    const list = listOf(cards);
    cacheDueCards(deck.id, list);
    return list;
});

export function DailyReviewPage() {
    const [decks, setDecks] = useState(null);
    const [fromCache, setFromCache] = useState(false);
    const [run, setRun] = useState(null); // { cards, index, flipped, reviewed, again, queued, busy }
    const [starting, setStarting] = useState(false);
    const [sharing, setSharing] = useState(null);
    const online = useOnline();
    const runRef = React.useRef(null);
    runRef.current = run;

    const loadDecks = () => getAll('/decks/').then((list) => {
        setDecks(list); setFromCache(false); cacheDecks(list);
        // Keep the due cards on this device so a review can continue offline.
        list.filter(d => (d.due_count || 0) > 0).slice(0, 20).forEach(d => fetchDueCards(d).catch(() => {}));
    }).catch((e) => {
        const cached = isNetworkError(e) ? cachedDecks() : null;
        setDecks(cached || []); setFromCache(!!cached);
        if (!isNetworkError(e)) ui.toast(e.message, 'error');
    });
    useEffect(() => { loadDecks(); }, []);
    // Back online (or the queue just synced): refresh the counts when no session is running.
    useEffect(() => subscribe(() => { if (navigator.onLine && !isSyncing() && !runRef.current) loadDecks(); }), []);
    useEffect(() => { if (online && fromCache && !run) loadDecks(); }, [online]);

    const start = async (list) => {
        setStarting(true);
        try {
            const due = list.filter(d => (d.due_count || 0) > 0);
            const batches = await Promise.all(due.map(d => (navigator.onLine === false ? Promise.reject(new TypeError('offline')) : fetchDueCards(d))
                .catch((e) => (isNetworkError(e) ? cachedDueCards(d.id) : []))
                .then(cards => cards.map(c => ({ ...c, deckTitle: d.title, courseCode: d.course_code, courseId: d.course })))));
            const cards = [].concat(...batches).slice(0, 50);
            if (!cards.length) { ui.toast(navigator.onLine === false ? t('quizzes.noDueCardsAreSaved') : t('quizzes.noCardsAreDueRight'), 'info'); return; }
            setRun({ cards, index: 0, flipped: false, reviewed: 0, again: 0, queued: 0, busy: false });
        } finally { setStarting(false); }
    };

    const rate = async (quality) => {
        if (!run || run.busy || !run.flipped) return;
        const card = run.cards[run.index];
        const review = { clientReviewId: newReviewId(), deck: card.deck, card: card.id, quality, reviewedAt: new Date().toISOString() };
        let queued = false;
        setRun(r => ({ ...r, busy: true }));
        try {
            if (navigator.onLine === false) throw new TypeError('offline');
            await API.post(`/decks/${card.deck}/review/`, { card: card.id, quality, client_review_id: review.clientReviewId, reviewed_at: review.reviewedAt });
        } catch (e) {
            // No connection: keep the rating on this device and sync it later (same id, so never applied twice).
            queued = isNetworkError(e) && enqueueReview(review);
            if (!queued) {
                ui.toast(isNetworkError(e) ? t('quizzes.tooManyReviewsAreWaiting') : e.message, 'error');
                setRun(r => ({ ...r, busy: false }));
                return;
            }
        }
        forgetCard(card.deck, card.id);
        setRun(r => ({ ...r, index: r.index + 1, flipped: false, busy: false, reviewed: r.reviewed + 1, queued: r.queued + (queued ? 1 : 0), again: r.again + (quality < 3 ? 1 : 0) }));
    };

    useEffect(() => {
        if (!run || run.index >= run.cards.length) return undefined;
        const onKey = (e) => {
            if (e.target && /INPUT|TEXTAREA|SELECT/.test(e.target.tagName)) return;
            if ((e.key === ' ' || e.key === 'Enter') && !run.flipped) { e.preventDefault(); setRun(r => ({ ...r, flipped: true })); }
            const idx = ['1', '2', '3', '4'].indexOf(e.key);
            if (idx >= 0 && run.flipped) rate(RATINGS[idx].quality);
        };
        window.addEventListener('keydown', onKey);
        return () => window.removeEventListener('keydown', onKey);
    }, [run]);

    if (!decks) return <LoadingSkeleton />;

    if (run && run.index >= run.cards.length) {
        return (
            <div className="max-w-xl mx-auto glass rounded-3xl p-10 text-center flex flex-col items-center">
                <ProgressRing value={100} size={120} stroke={10} tone="emerald" label={t('quizzes.sessionComplete')}>
                    <i className="bi bi-check-lg text-4xl text-emerald pop-in" />
                </ProgressRing>
                <h1 className="font-display text-3xl font-semibold mt-6">{t('quizzes.sessionComplete')}</h1>
                <p className="text-ink-muted mt-2">{t(run.again ? 'quizzes.reviewedCardsAgain' : 'quizzes.reviewedCards', { count: run.reviewed, n: <span className="text-ink font-semibold"><CountUp value={run.reviewed} /></span>, again: run.again })}</p>
                {run.queued > 0 && <p className="text-sm text-ink-muted mt-2"><i className="bi bi-cloud-arrow-up mr-1" aria-hidden="true" />{t('quizzes.ratingsSaved', { count: run.queued })}</p>}
                <div className="mt-3"><OfflineChip /></div>
                <div className="flex gap-3 mt-6">
                    <a href="#/" className={btn('ghost')}>{t('common.dashboard')}</a>
                    <button onClick={() => { setRun(null); loadDecks(); }} className={btn('primary')}>{t('quizzes.backToDecks')}</button>
                </div>
            </div>
        );
    }

    if (run) {
        const card = run.cards[run.index];
        return (
            <div className="max-w-2xl mx-auto space-y-5">
                <div className="flex items-center justify-between gap-4">
                    <button onClick={() => { setRun(null); loadDecks(); }} className="text-sm text-ink-muted hover:text-ink inline-flex items-center gap-2"><i className="bi bi-x-lg" />{t('quizzes.endSession')}</button>
                    <span className="flex items-center gap-3"><OfflineChip /><span className="text-sm text-ink-muted tabular-nums" aria-live="polite">{run.index + 1} / {run.cards.length}</span></span>
                </div>
                <AnimatedBar value={(run.index / run.cards.length) * 100} tone="violet" />
                <div className="flip-scene">
                    <div className={`flip-card ${run.flipped ? 'is-flipped' : ''}`}>
                        <button type="button" onClick={() => setRun(r => ({ ...r, flipped: true }))} tabIndex={run.flipped ? -1 : 0}
                                className="flip-face rounded-3xl p-8 flex flex-col text-left">
                            <span className="sr-only">{t('quizzes.revealTheAnswer')}</span>
                            <span className="text-xs font-mono uppercase tracking-widest text-accent">{[card.courseCode, card.topic].filter(Boolean).join(' · ')}</span>
                            <span className="flex-1 flex items-center justify-center text-center font-display text-2xl md:text-3xl font-semibold leading-snug py-6">{card.front}</span>
                            <span className="text-xs text-ink-muted text-center">{t('quizzes.tapOrPressSpaceTo')}</span>
                        </button>
                        <div className="flip-face flip-back rounded-3xl p-8 flex flex-col" aria-hidden={!run.flipped}>
                            <span className="text-xs font-mono uppercase tracking-widest text-emerald">{t('quizzes.answer')}</span>
                            <div className="flex-1 flex items-center justify-center text-center text-lg md:text-xl leading-relaxed py-6">{run.flipped ? <span><GlossaryText text={card.back} courseId={card.courseId} /></span> : card.back}</div>
                            {(card.source_citation || card.source_page) && <span className="text-xs text-ink-muted text-center"><i className="bi bi-file-earmark-text mr-1" />{card.source_citation || t('quizzes.pageSourcePage', { source_page: card.source_page })}</span>}
                        </div>
                    </div>
                </div>
                {run.flipped ? (
                    <div className="grid grid-cols-4 gap-2 fade-in" role="group" aria-label={t('quizzes.howWellDidYouRemember')}>
                        {RATINGS.map((r, i) => (
                            <button key={r.label} onClick={() => rate(r.quality)} disabled={run.busy} className={`rounded-2xl border py-3 transition disabled:opacity-50 ${r.cls}`}>
                                <span className="block font-semibold text-sm">{r.label}</span>
                                <span className="block text-[11px]">{r.hint} · {i + 1}</span>
                            </button>
                        ))}
                    </div>
                ) : (
                    <button onClick={() => setRun(r => ({ ...r, flipped: true }))} className={btn('primary', 'lg') + ' w-full'}>{t('quizzes.showAnswer')}</button>
                )}
            </div>
        );
    }

    const totalDue = decks.reduce((s, d) => s + (d.due_count || 0), 0);
    const withDue = decks.filter(d => (d.due_count || 0) > 0);
    return (
        <div className="space-y-6">
            <header className="flex flex-col md:flex-row md:items-end justify-between gap-4">
                <div>
                    <p className="text-violet font-mono text-xs uppercase tracking-widest mb-2">{t('quizzes.spacedRepetition')}</p>
                    <h1 className={H1}>{t('common.flashcardReview')}</h1>
                    <p className="text-ink-muted mt-2">{totalDue ? t('quizzes.cardsDueAcross', { cards: t('quizzes.nCardsDue', { count: totalDue }), decks: t('quizzes.nDecks', { count: withDue.length }) }) : t('quizzes.nothingDueComeBackTomorrow')}</p>
                    {(fromCache || !online) && <p className="text-xs text-ink-muted mt-2"><i className="bi bi-phone mr-1" aria-hidden="true" />{t('quizzes.showingTheCardsSavedOn')}</p>}
                    <div className="mt-3 empty:hidden"><OfflineChip /></div>
                </div>
                <button onClick={() => start(decks)} disabled={!totalDue || starting} className={btn('primary')}>
                    {starting ? <span className="spinner" aria-hidden="true" /> : <i className="bi bi-play-fill" />}{t('quizzes.reviewAllDue')}
                </button>
            </header>
            {decks.length === 0 ? (
                !online
                    ? <EmptyState icon="bi-wifi-off" title={t('quizzes.youReOffline')} desc={t('quizzes.openFlashcardReviewOnceWhile')} />
                    : <EmptyState icon="bi-layers" title={t('quizzes.noFlashcardDecks')} desc={t('quizzes.decksAreGeneratedFromYour')} action={<a href="#/courses" className={btn('primary')}>{t('common.goToCourses')}</a>} />
            ) : (
                <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4 stagger">
                    {decks.map((d, i) => {
                        const due = d.due_count || 0;
                        const total = d.card_count || 0;
                        return (
                            <div key={d.id} style={{ '--i': i }} className="glass rounded-3xl p-5 flex flex-col gap-4 group">
                                <div className="flex items-start gap-2">
                                    <div className="flex-1 min-w-0">
                                        <p className="font-mono text-xs text-accent">{d.course_code}</p>
                                        <h3 className="font-display text-lg font-semibold leading-snug">{d.title}</h3>
                                    </div>
                                    {online && <button type="button" onClick={() => setSharing(d)} aria-label={t('quizzes.shareDeckTitle', { title: d.title })} className={ICON_BTN + ' hover-reveal'}><i className="bi bi-share" /></button>}
                                </div>
                                <div>
                                    <div className="flex justify-between text-xs text-ink-muted mb-1.5"><span>{t('quizzes.dueDue', { due })}</span><span>{t('quizzes.countCards', { count: total })}</span></div>
                                    <AnimatedBar value={total ? (due / total) * 100 : 0} tone="violet" />
                                </div>
                                <button onClick={() => start([d])} disabled={!due || starting} className={btn(due ? 'primary' : 'subtle', 'sm') + ' self-start'}>{due ? t('common.review') : t('quizzes.upToDate')}</button>
                            </div>
                        );
                    })}
                </div>
            )}
            {sharing && <ShareModal kind="deck" id={sharing.id} title={sharing.title} onClose={() => setSharing(null)} />}
        </div>
    );
}
