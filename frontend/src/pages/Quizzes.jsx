import React, { useState, useEffect } from 'react';
import { AnimatedBar, CountUp, EYEBROW, EmptyState, FilterChips, H1, LoadingSkeleton, ProgressRing, btn, plural, ui } from '../components/ui';
import { API, getAll, listOf } from '../lib/api';
import { QuizCard, QuizRunner } from './Courses';

// ─── Quizzes ───────────────────────────────────────────────────────────────────
export function QuizzesPage({ quizId }) {
    const [quizzes, setQuizzes] = useState([]);
    const [loading, setLoading] = useState(true);
    const [filter, setFilter] = useState('all');
    const [query, setQuery] = useState('');

    useEffect(() => {
        if (quizId) return undefined;
        let alive = true;
        getAll('/quizzes/').then(q => { if (alive) { setQuizzes(q); setLoading(false); } }).catch(() => { if (alive) setLoading(false); });
        return () => { alive = false; };
    }, [quizId]);

    if (quizId) return <QuizRunner quizId={quizId} exitLabel="All quizzes" onExit={() => { window.location.hash = '#/quizzes'; }} />;
    if (loading) return <LoadingSkeleton />;

    const removeQuiz = async (q) => {
        const ok = await ui.confirm({ title: 'Delete this quiz?', body: 'Its attempts and scores are deleted too.', confirmLabel: 'Delete', danger: true });
        if (!ok) return;
        try { await API.delete('/quizzes/' + q.id + '/'); setQuizzes(prev => prev.filter(x => x.id !== q.id)); ui.toast('Quiz deleted.', 'success'); }
        catch (e) { ui.toast(e.message, 'error'); }
    };

    const codes = Array.from(new Set(quizzes.map(q => q.course_code).filter(Boolean))).sort();
    const shown = quizzes.filter(q => (filter === 'all' || q.course_code === filter) && (!query || String(q.title).toLowerCase().includes(query.toLowerCase())));
    const groups = codes.filter(c => filter === 'all' || c === filter).map(code => ({ code, items: shown.filter(q => q.course_code === code) })).filter(g => g.items.length);
    const attempted = quizzes.filter(q => q.best_score != null);
    const avgBest = attempted.length ? attempted.reduce((s, q) => s + Number(q.best_score), 0) / attempted.length : 0;

    return (
        <div className="space-y-6">
            <header className="flex flex-col md:flex-row md:items-end justify-between gap-4">
                <div>
                    <p className={EYEBROW}>Quizzes</p>
                    <h1 className={H1}>Test yourself</h1>
                    <p className="text-ink-muted mt-2">{plural(quizzes.length, 'quiz', 'quizzes')} · {attempted.length} attempted{attempted.length ? ` · ${Math.round(avgBest)}% average best score` : ''}</p>
                </div>
                <a href="#/review" className={btn('ghost')}><i className="bi bi-layers" />Flashcard review</a>
            </header>
            {quizzes.length === 0 ? (
                <EmptyState icon="bi-patch-question" title="No quizzes yet" desc="Open a course and press Generate quiz. Quizzes are built from your material."
                            action={<a href="#/courses" className={btn('primary')}>Go to courses</a>} />
            ) : (
                <>
                    <div className="flex flex-col sm:flex-row gap-3 sm:items-center">
                        <div className="relative sm:w-72">
                            <i className="bi bi-search absolute left-3.5 top-1/2 -translate-y-1/2 text-ink-muted text-sm" />
                            <input value={query} onChange={e => setQuery(e.target.value)} placeholder="Search quizzes" aria-label="Search quizzes"
                                   className="w-full pl-10 pr-3 py-2.5 rounded-xl bg-white/5 border border-white/10 text-sm focus:border-accent focus:outline-none" />
                        </div>
                        <FilterChips options={[{ id: 'all', label: 'All courses' }].concat(codes.map(c => ({ id: c, label: c })))} value={filter} onChange={setFilter} />
                    </div>
                    {groups.length === 0 && <EmptyState icon="bi-search" title="No matches" desc="Try another search or course." />}
                    {groups.map(g => (
                        <section key={g.code} aria-labelledby={'qg-' + g.code}>
                            <h2 id={'qg-' + g.code} className="flex items-baseline gap-3 mb-3">
                                <span className="font-display text-xl font-semibold">{g.code}</span>
                                <span className="text-xs text-ink-muted">{plural(g.items.length, 'quiz', 'quizzes')}</span>
                            </h2>
                            <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4 stagger">
                                {g.items.map((q, i) => <QuizCard key={q.id} q={q} index={i} onRemove={removeQuiz} onStart={x => { window.location.hash = '#/quizzes/' + x.id; }} />)}
                            </div>
                        </section>
                    ))}
                </>
            )}
        </div>
    );
}

// ─── Flashcard review (spaced repetition) ─────────────────────────────────────
export const RATINGS = [
    { quality: 1, label: 'Again', hint: 'Forgot', cls: 'bg-rose/10 text-rose border-rose/25 hover:bg-rose/20' },
    { quality: 3, label: 'Hard', hint: 'Struggled', cls: 'bg-accent/10 text-accent border-accent/25 hover:bg-accent/20' },
    { quality: 4, label: 'Good', hint: 'Recalled', cls: 'bg-emerald/10 text-emerald border-emerald/25 hover:bg-emerald/20' },
    { quality: 5, label: 'Easy', hint: 'Instant', cls: 'bg-violet/10 text-violet border-violet/25 hover:bg-violet/20' },
];

export function DailyReviewPage() {
    const [decks, setDecks] = useState(null);
    const [run, setRun] = useState(null); // { cards, index, flipped, reviewed, again, busy }
    const [starting, setStarting] = useState(false);

    const loadDecks = () => getAll('/decks/').then(setDecks).catch(() => setDecks([]));
    useEffect(() => { loadDecks(); }, []);

    const start = async (list) => {
        setStarting(true);
        try {
            const due = list.filter(d => (d.due_count || 0) > 0);
            const batches = await Promise.all(due.map(d => API.get(`/decks/${d.id}/due/`)
                .then(cards => listOf(cards).map(c => ({ ...c, deckTitle: d.title, courseCode: d.course_code }))).catch(() => [])));
            const cards = [].concat(...batches).slice(0, 50);
            if (!cards.length) { ui.toast('No cards are due right now.', 'info'); return; }
            setRun({ cards, index: 0, flipped: false, reviewed: 0, again: 0, busy: false });
        } finally { setStarting(false); }
    };

    const rate = async (quality) => {
        if (!run || run.busy || !run.flipped) return;
        const card = run.cards[run.index];
        setRun(r => ({ ...r, busy: true }));
        try { await API.post(`/decks/${card.deck}/review/`, { card: card.id, quality }); }
        catch (e) { ui.toast(e.message, 'error'); setRun(r => ({ ...r, busy: false })); return; }
        setRun(r => ({ ...r, index: r.index + 1, flipped: false, busy: false, reviewed: r.reviewed + 1, again: r.again + (quality < 3 ? 1 : 0) }));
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
                <ProgressRing value={100} size={120} stroke={10} tone="emerald" label="Session complete">
                    <i className="bi bi-check-lg text-4xl text-emerald pop-in" />
                </ProgressRing>
                <h1 className="font-display text-3xl font-semibold mt-6">Session complete</h1>
                <p className="text-ink-muted mt-2">You reviewed <span className="text-ink font-semibold"><CountUp value={run.reviewed} /></span> {run.reviewed === 1 ? 'card' : 'cards'}{run.again ? `, ${run.again} to see again soon` : ''}.</p>
                <div className="flex gap-3 mt-6">
                    <a href="#/" className={btn('ghost')}>Dashboard</a>
                    <button onClick={() => { setRun(null); loadDecks(); }} className={btn('primary')}>Back to decks</button>
                </div>
            </div>
        );
    }

    if (run) {
        const card = run.cards[run.index];
        return (
            <div className="max-w-2xl mx-auto space-y-5">
                <div className="flex items-center justify-between gap-4">
                    <button onClick={() => { setRun(null); loadDecks(); }} className="text-sm text-ink-muted hover:text-ink inline-flex items-center gap-2"><i className="bi bi-x-lg" />End session</button>
                    <span className="text-sm text-ink-muted tabular-nums" aria-live="polite">{run.index + 1} / {run.cards.length}</span>
                </div>
                <AnimatedBar value={(run.index / run.cards.length) * 100} tone="violet" />
                <div className="flip-scene">
                    <div className={`flip-card ${run.flipped ? 'is-flipped' : ''}`}>
                        <button type="button" onClick={() => setRun(r => ({ ...r, flipped: true }))} aria-label="Reveal the answer" tabIndex={run.flipped ? -1 : 0}
                                className="flip-face rounded-3xl p-8 flex flex-col text-left">
                            <span className="text-xs font-mono uppercase tracking-widest text-accent">{[card.courseCode, card.topic].filter(Boolean).join(' · ')}</span>
                            <span className="flex-1 flex items-center justify-center text-center font-display text-2xl md:text-3xl font-semibold leading-snug py-6">{card.front}</span>
                            <span className="text-xs text-ink-muted text-center">Tap or press Space to reveal</span>
                        </button>
                        <div className="flip-face flip-back rounded-3xl p-8 flex flex-col" aria-hidden={!run.flipped}>
                            <span className="text-xs font-mono uppercase tracking-widest text-emerald">Answer</span>
                            <div className="flex-1 flex items-center justify-center text-center text-lg md:text-xl leading-relaxed py-6">{card.back}</div>
                            {(card.source_citation || card.source_page) && <span className="text-xs text-ink-muted text-center"><i className="bi bi-file-earmark-text mr-1" />{card.source_citation || `Page ${card.source_page}`}</span>}
                        </div>
                    </div>
                </div>
                {run.flipped ? (
                    <div className="grid grid-cols-4 gap-2 fade-in" role="group" aria-label="How well did you remember?">
                        {RATINGS.map((r, i) => (
                            <button key={r.label} onClick={() => rate(r.quality)} disabled={run.busy} className={`rounded-2xl border py-3 transition disabled:opacity-50 ${r.cls}`}>
                                <span className="block font-semibold text-sm">{r.label}</span>
                                <span className="block text-[11px] opacity-80">{r.hint} · {i + 1}</span>
                            </button>
                        ))}
                    </div>
                ) : (
                    <button onClick={() => setRun(r => ({ ...r, flipped: true }))} className={btn('primary', 'lg') + ' w-full'}>Show answer</button>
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
                    <p className="text-violet font-mono text-xs uppercase tracking-widest mb-2">Spaced repetition</p>
                    <h1 className={H1}>Flashcard review</h1>
                    <p className="text-ink-muted mt-2">{totalDue ? `${plural(totalDue, 'card')} due across ${plural(withDue.length, 'deck')}` : 'Nothing due. Come back tomorrow.'}</p>
                </div>
                <button onClick={() => start(decks)} disabled={!totalDue || starting} className={btn('primary')}>
                    {starting ? <span className="spinner" aria-hidden="true" /> : <i className="bi bi-play-fill" />}Review all due
                </button>
            </header>
            {decks.length === 0 ? (
                <EmptyState icon="bi-layers" title="No flashcard decks" desc="Decks are generated from your course material." action={<a href="#/courses" className={btn('primary')}>Go to courses</a>} />
            ) : (
                <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4 stagger">
                    {decks.map((d, i) => {
                        const due = d.due_count || 0;
                        const total = d.card_count || 0;
                        return (
                            <div key={d.id} style={{ '--i': i }} className="glass rounded-3xl p-5 flex flex-col gap-4">
                                <div>
                                    <p className="font-mono text-xs text-accent">{d.course_code}</p>
                                    <h3 className="font-display text-lg font-semibold leading-snug">{d.title}</h3>
                                </div>
                                <div>
                                    <div className="flex justify-between text-xs text-ink-muted mb-1.5"><span>{due} due</span><span>{plural(total, 'card')}</span></div>
                                    <AnimatedBar value={total ? (due / total) * 100 : 0} tone="violet" />
                                </div>
                                <button onClick={() => start([d])} disabled={!due || starting} className={btn(due ? 'primary' : 'subtle', 'sm') + ' self-start'}>{due ? 'Review' : 'Up to date'}</button>
                            </div>
                        );
                    })}
                </div>
            )}
        </div>
    );
}
