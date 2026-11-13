// #/repair/<concept>: a five-minute repair session on one concept - re-read the
// right page, review its flashcards, then a short quiz (whose results update
// the map again).
import React, { useEffect, useState } from 'react';
import { EYEBROW, EmptyState, H1, LoadingSkeleton, btn } from '../components/ui';
import { API } from '../lib/api';
import { t } from '../lib/i18n';
import { QuizRunner } from '../pages/Courses';

// A reload of the page reuses the session it already created instead of making another quiz.
const CACHE_MINUTES = 30;
const cacheKey = (id) => `sm_repair_${id}`;
function cached(id) {
    try {
        const raw = JSON.parse(sessionStorage.getItem(cacheKey(id)) || 'null');
        return raw && Date.now() - raw.at < CACHE_MINUTES * 60000 ? raw.data : null;
    } catch { return null; }
}
function remember(id, data) {
    try { sessionStorage.setItem(cacheKey(id), JSON.stringify({ at: Date.now(), data })); } catch { /* storage blocked */ }
}
const newReviewId = () => (window.crypto && window.crypto.randomUUID ? window.crypto.randomUUID() : `r${Date.now()}${Math.random().toString(36).slice(2, 10)}`);

function CardReview({ cards }) {
    const [index, setIndex] = useState(0);
    const [shown, setShown] = useState(false);
    const [busy, setBusy] = useState(false);
    const card = cards[index];
    if (!card) return <p className="text-sm text-emerald" role="status"><i className="bi bi-check2-circle mr-1.5" aria-hidden="true" />{t('learner.repair.cardsDone', { count: cards.length })}</p>;
    const rate = async (rating) => {
        setBusy(true);
        try { await API.post(`/decks/${card.deck}/review/`, { card: card.id, rating, client_review_id: newReviewId() }); }
        catch { /* the next card still shows; the review can be repeated in daily review */ }
        finally { setBusy(false); setShown(false); setIndex(i => i + 1); }
    };
    return (
        <div className="space-y-3">
            <p className="text-xs text-ink-muted" aria-live="polite">{t('learner.repair.cardOf', { n: index + 1, count: cards.length })}</p>
            <div className="rounded-2xl bg-white/5 border border-white/10 p-4">
                <p className="font-medium">{card.front}</p>
                {shown && <p className="mt-3 pt-3 border-t border-white/10 text-sm fade-in">{card.back}</p>}
            </div>
            {!shown
                ? <button type="button" onClick={() => setShown(true)} className={btn('ghost', 'sm')}>{t('learner.repair.showAnswer')}</button>
                : (
                    <div className="flex flex-wrap gap-2" role="group" aria-label={t('learner.repair.rateLabel')}>
                        {[['again', 'danger'], ['hard', 'ghost'], ['good', 'ghost'], ['easy', 'primary']].map(([r, kind]) => (
                            <button key={r} type="button" disabled={busy} onClick={() => rate(r)} className={btn(kind, 'sm')}>{t(`learner.repair.rate.${r}`)}</button>
                        ))}
                    </div>
                )}
        </div>
    );
}

export function RepairPage({ conceptId }) {
    const [session, setSession] = useState(() => cached(conceptId));
    const [error, setError] = useState(null);
    const [quizOpen, setQuizOpen] = useState(false);

    useEffect(() => {
        if (session) return undefined;
        let alive = true;
        API.post('/learner/repair/', { concept: Number(conceptId) })
            .then(d => { if (alive) { remember(conceptId, d); setSession(d); } })
            .catch(e => { if (alive) setError(e.message || t('learner.repair.failed')); });
        return () => { alive = false; };
    }, [conceptId, session]);

    const header = (title) => (
        <header>
            <p className={EYEBROW}><i className="bi bi-tools mr-1.5" aria-hidden="true" />{t('learner.repair.eyebrow')}</p>
            <h1 className={H1}>{title}</h1>
            <p className="text-ink-muted mt-2">{t('learner.repair.subtitle')}</p>
        </header>
    );
    if (error) return <div className="space-y-6">{header(t('learner.repair.title'))}<EmptyState icon="bi-tools" title={t('learner.repair.unavailable')} desc={error} action={<a href="#/knowledge-map" className={btn('primary')}>{t('learner.repair.backToMap')}</a>} /></div>;
    if (!session) return (
        <div className="space-y-6">
            {header(t('learner.repair.title'))}
            <p className="text-sm text-ink-muted flex items-center gap-3" role="status">
                <span className="w-4 h-4 rounded-full border-2 border-accent border-t-transparent animate-spin" aria-hidden="true" />{t('learner.repair.preparing')}
            </p>
            <LoadingSkeleton />
        </div>
    );

    const { concept, quiz, flashcards, reader } = session;
    if (quizOpen && quiz) {
        return <QuizRunner quizId={quiz.id} exitLabel={t('learner.repair.backToSession')} onExit={() => setQuizOpen(false)} />;
    }
    const steps = [];
    if (reader) steps.push({
        key: 'read', icon: 'bi-book', title: t('learner.repair.stepRead'),
        body: (
            <a href={`#/read/${reader.document}?page=${reader.page || 1}`} className={btn('ghost', 'sm')}>
                <i className="bi bi-file-earmark-text" aria-hidden="true" />
                {reader.page ? t('learner.repair.readPage', { page: reader.page, title: reader.title }) : t('learner.repair.readDocument', { title: reader.title })}
            </a>
        ),
    });
    if (flashcards.length) steps.push({ key: 'cards', icon: 'bi-layers', title: t('learner.repair.stepCards', { count: flashcards.length }), body: <CardReview cards={flashcards} /> });
    if (quiz) steps.push({
        key: 'quiz', icon: 'bi-patch-question', title: t('learner.repair.stepQuiz', { count: quiz.questions.length }),
        body: (
            <div className="space-y-2">
                {session.generated > 0 && <p className="text-xs text-ink-muted"><i className="bi bi-stars text-violet mr-1" aria-hidden="true" />{t('learner.repair.generated', { count: session.generated })}</p>}
                <button type="button" onClick={() => setQuizOpen(true)} className={btn('primary')}><i className="bi bi-play-fill" aria-hidden="true" />{t('learner.repair.startQuiz')}</button>
            </div>
        ),
    });
    return (
        <div className="space-y-6">
            {header(t('learner.repair.titleFor', { name: concept.name }))}
            {concept.description && <p className="glass rounded-2xl p-4 text-sm leading-relaxed"><i className="bi bi-lightbulb text-accent mr-2" aria-hidden="true" />{concept.description}</p>}
            <ol className="space-y-4 stagger">
                {steps.map((s, i) => (
                    <li key={s.key} style={{ '--i': i }} className="glass rounded-3xl p-5">
                        <h2 className="font-display text-lg font-semibold flex items-center gap-3 mb-3">
                            <span className="w-8 h-8 rounded-xl bg-accent/15 text-accent flex items-center justify-center text-sm" aria-hidden="true">{i + 1}</span>
                            <i className={`bi ${s.icon} text-ink-muted`} aria-hidden="true" />{s.title}
                        </h2>
                        {s.body}
                    </li>
                ))}
            </ol>
            <a href="#/knowledge-map" className="text-sm text-ink-muted hover:text-accent inline-flex items-center gap-2"><i className="bi bi-arrow-left" aria-hidden="true" />{t('learner.repair.backToMap')}</a>
        </div>
    );
}
