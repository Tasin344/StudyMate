import React, { useState, useEffect, useId, useLayoutEffect, useRef } from 'react';
import { EmptyState, FALLBACK_PREFIX, FIELD, ICON_BTN, ICON_BTN_DANGER, LABEL, LoadingSkeleton, Modal, PANEL_LINK, btn, fmtDate, ui } from '../components/ui';
import { API, getAll } from '../lib/api';
import { useMediaQuery } from '../lib/hooks';
import { QuotaExceededCard, QuotaHint, questionBlock, useAiQuota } from '../components/AiLimits';
import { fmtNum, t } from '../lib/i18n';
import { mathTextOutsideCode } from '../lib/mathText.js';
import { ModelBadge, VerificationPanel } from '../tutor/Verification';
import { AnswerSettings } from '../tutor/AnswerSettings';
import { GlossaryMarkdown } from '../bilingual/glossary';
import { HintDepthNote, RetrievalQueryLine, getAnswerLanguage } from '../bilingual/tutor';
import { VoiceInputButton } from '../bilingual/VoiceInput';
import { VideoCards, VideoSuggestButton } from '../videos/Videos';
import { SearchWebButton, WebAnswerBadge, WebSearchLine, WebSources } from '../web/WebAnswer';

// Answer modes a chat can switch between (ChatSession.answer_style).
const ANSWER_MODES = [
    { id: 'simple', get label() { return t('tutor.explain'); }, icon: 'bi-chat-square-text', get hint() { return t('tutor.clearShortExplanations'); } },
    { id: 'hint', get label() { return t('tutor.hint'); }, icon: 'bi-lightbulb', get hint() { return t('tutor.hintsAndGuidingQuestionsInstead'); } },
    { id: 'detailed', get label() { return t('tutor.detailed'); }, icon: 'bi-journal-text', get hint() { return t('tutor.thoroughStepByStepAnswers'); } },
];

// The composer's mic and send buttons: the question box's one-line height (16px text x 1.5 + 2 x 0.75rem
// padding + border = 50px), in rem so projector mode's larger text scales all three together.
const COMPOSER_BTN = 'h-[3.125rem] w-[3.125rem] shrink-0';

// ─── AI tutor (shared by the Tutor page and the course tutor panel) ────────────
// onEvent receives the other events: {retrieval_query} first for a Bangla/Banglish
// question, {done, answer, verifying} and then, when the answer is checked,
// {verification, strict, answer}.
// webSearch: the "Search the web" button - answer from the web now. A {reset} event
// clears the streamed text (a refusal the web answer replaces).
// document + page: asked from the reader's tutor panel (learning/ReaderTutor.jsx) - the open
// document and page; the server checks both and answers about that page.
export async function streamAnswer({ sessionId, question, courseId, onToken, onEvent, webSearch = false, document = null, page = null }) {
    const headers = { 'Content-Type': 'application/json' };
    const csrf = API.getCsrf();
    if (csrf) headers['X-CSRFToken'] = csrf;
    const res = await fetch(API.base + '/chats/' + sessionId + '/ask_stream/', {
        method: 'POST', headers, credentials: 'include',
        // 'auto' (default): the tutor answers in the question's language - Bangla or
        // Banglish -> Bangla; the student can pick English or Bangla instead.
        body: JSON.stringify({
            question, course: courseId, language: getAnswerLanguage(), ...(webSearch ? { web_search: true } : {}),
            ...(document ? { document, page: page || 1 } : {}),
        }),
    });
    if (res.status === 401) { API.clearToken(); window.location.hash = '#/login'; return ''; }
    if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        const failure = new Error((err.error && err.error.message) || err.detail || res.statusText);
        failure.status = res.status;
        failure.code = err.error && err.error.code;
        failure.details = (err.error && err.error.details) || null;
        throw failure;
    }
    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buffer = '';
    let content = '';
    for (;;) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        const lines = buffer.split('\n');
        buffer = lines.pop();
        for (const line of lines) {
            const trimmed = line.trim();
            if (!trimmed.startsWith('data:')) continue;
            const payload = trimmed.slice(5).trim();
            if (!payload || payload === '[DONE]') continue;
            let evt;
            try { evt = JSON.parse(payload); } catch (e) { continue; }
            if (evt.error) throw new Error((evt.error && evt.error.message) || t('tutor.theTutorCouldNotAnswer'));
            if (evt.reset) { content = ''; onToken(''); continue; }
            const token = evt.token || evt.delta || (typeof evt.content === 'string' ? evt.content : '') || evt.text;
            if (token) { content += token; onToken(content); } else if (onEvent) onEvent(evt);
        }
    }
    return content;
}

// The paper a "solve the questions" answer works out: while the model reads it, then
// where the worked answer comes from - the AI's working, not a quote from the material.
function SolveLine({ solve, done }) {
    if (solve.code) {
        // Worked out by the model from the message alone (apps/api/chat_code.py): pasted code,
        // code to write, or a typed maths problem - no document to link.
        const kind = solve.kind === 'write' ? 'Write' : solve.kind === 'math' ? 'Math' : 'Code';
        const icon = solve.kind === 'math' ? 'bi-calculator' : done ? 'bi-code-square' : 'bi-code-slash';
        return (
            <p className="mb-2 flex items-start gap-1.5 text-[11px] text-ink-muted" data-testid="solve-line">
                <i className={`bi ${icon} text-violet ${done ? '' : 'animate-pulse'} mt-px`} aria-hidden="true" />
                <span>{done ? t(`tutor.solve.done${kind}`) : t(`tutor.solve.reading${kind}`)}</span>
            </p>
        );
    }
    const title = solve.title || t('tutor.source');
    const name = solve.document
        ? <a href={`#/read/${solve.document}`} className="font-medium text-ink underline decoration-dotted underline-offset-2 hover:text-violet">{title}</a>
        : <span className="font-medium text-ink">{title}</span>;
    // The sentence around the title (word order differs: "Reading X ..." / "X ... পড়ছি").
    const MARK = '\u2063';
    const sentence = (done ? t('tutor.solve.done', { title: MARK })
        : solve.follow_up ? t('tutor.solve.revisiting', { title: MARK })
            : t('tutor.solve.reading', { title: MARK, count: Number(solve.pages) || 0 })).split(MARK);
    return (
        <p className="mb-2 flex items-start gap-1.5 text-[11px] text-ink-muted" data-testid="solve-line">
            <i className={`bi ${done ? 'bi-journal-check text-violet' : 'bi-journal-text text-violet animate-pulse'} mt-px`} aria-hidden="true" />
            <span>{sentence.map((part, i) => (i ? <React.Fragment key={i}>{name}{part}</React.Fragment> : part))}</span>
        </p>
    );
}

export function TypingDots() {
    return (
        <span className="inline-flex gap-1 py-1" role="status" aria-label={t('tutor.tutorIsTyping')}>
            {[0, 1, 2].map(i => <span key={i} className="w-1.5 h-1.5 rounded-full bg-violet animate-bounce" style={{ animationDelay: i * 0.12 + 's' }} />)}
        </span>
    );
}

export function ChatMessage({ m, streaming, checking, courseId, question = '', onSearchWeb = null, busy = false, onOpenCitation = null }) {
    if (m.role === 'user') {
        return (
            <div className="flex justify-end item-in">
                <div className="max-w-[85%] rounded-2xl rounded-br-md px-4 py-2.5 bg-accent/15 border border-accent/25 text-ink text-sm whitespace-pre-wrap break-words"
                     lang={/[\u0980-\u09ff]/.test(m.content || '') ? 'bn' : undefined}>{m.content}</div>
            </div>
        );
    }
    const raw = String(m.content || '');
    const offline = FALLBACK_PREFIX.test(raw);
    const text = raw.replace(FALLBACK_PREFIX, '');
    // One chip per document, listing its cited pages: "Notes.pdf · p.1, 3, 5".
    // Each page opens the reader at that page.
    const byDoc = new Map();
    (m.citations || []).forEach(c => {
        const key = c.document || c.document_title || t('tutor.source');
        if (!byDoc.has(key)) byDoc.set(key, { id: c.document, title: c.document_title || t('tutor.source'), pages: new Set() });
        if (c.page_number != null) byDoc.get(key).pages.add(Number(c.page_number));
    });
    const cites = Array.from(byDoc.values()).map(c => ({ ...c, pages: Array.from(c.pages).sort((a, b) => a - b) }));
    const readerHref = (id, page) => `#/read/${id}${page != null ? '?page=' + page : ''}`;
    // In the reader's tutor panel a citation of the open document turns its page instead of navigating.
    const openCite = (id, page) => (e) => { if (onOpenCitation && id && onOpenCitation(id, page)) e.preventDefault(); };
    const flagged = !!(m.metadata && m.metadata.injection_detected);
    // Answers from the web (apps/api/chat_web.py): what was searched, and whether a
    // not-found answer offers "Search the web" (strict mode).
    const web = (m.metadata && m.metadata.web) || null;
    const webAnswer = m.answer_status === 'web_source';
    const webQuery = (web && web.query) || (m.web_search && m.web_search.query) || '';
    const offerWeb = !streaming && m.answer_status === 'not_found' && web && web.offer && question && onSearchWeb;
    const searched = webQuery ? null : (m.retrieval_query || (m.metadata && m.metadata.retrieval_query));
    // The answer's own language (not the chips around it); offline answers quote the material as it is.
    const answerLang = !offline && (m.language === 'bn' || m.language === 'en') ? m.language : undefined;
    // "youtube video on LDA": the tutor's reply carries video cards (live event or stored).
    const videos = m.metadata && m.metadata.videos;
    // "Solve the questions of the attached PDF": the paper the model read and worked out.
    const solved = m.answer_status === 'solution';
    const solve = (m.metadata && m.metadata.solve) || m.solving || null;
    // Every real answer offers videos on its question (not small talk, a video reply or a worked paper).
    const offerVideos = !streaming && !videos && !solved && !solve && question && m.answer_status
        && m.answer_status !== 'conversation' && m.answer_status !== 'error';
    return (
        <div className="flex gap-3 item-in">
            <span className="w-8 h-8 shrink-0 rounded-xl bg-violet/15 text-violet flex items-center justify-center" aria-hidden="true"><i className="bi bi-stars" /></span>
            <div className="max-w-[88%] min-w-0 rounded-2xl rounded-tl-md px-4 py-3 bg-white/5 text-sm text-ink leading-relaxed break-words">
                {(!solve || (searched && searched.method === 'follow_up')) && <RetrievalQueryLine query={searched} />}
                {solve && <SolveLine solve={solve} done={solved && !streaming} />}
                <WebSearchLine query={webQuery} done={!streaming} />
                {webAnswer && !streaming && <WebAnswerBadge />}
                {offline && (
                    <span className="inline-flex items-center gap-1.5 mb-2 mr-1.5 px-2 py-0.5 rounded-md bg-violet/10 text-violet text-[11px] font-medium" title={t('tutor.noAiModelIsConfigured')}>
                        <i className="bi bi-wifi-off" />{webAnswer ? t('tutor.offlineWebQuoted') : t('tutor.offlineModeMatchingPassages')}
                    </span>
                )}
                {m.answer_style === 'hint' && !streaming && (
                    <span className="inline-flex items-center gap-1.5 mb-2 px-2 py-0.5 rounded-md bg-accent/10 text-accent text-[11px] font-medium">
                        <i className="bi bi-lightbulb" />{t('tutor.hints')}
                    </span>
                )}
                {m.answer_style === 'hint' && !streaming && <HintDepthNote hint={m.metadata && m.metadata.hint} />}
                {!text && streaming && <TypingDots />}
                {text && streaming && <p className="whitespace-pre-wrap">{mathTextOutsideCode(text)}<span className="stream-caret" aria-hidden="true" /></p>}
                {text && !streaming && <div lang={answerLang}><GlossaryMarkdown text={text} courseId={courseId} /></div>}
                {videos && <VideoCards payload={videos} courseId={courseId} className="mt-3" reading={(m.metadata && m.metadata.reading) || null} />}
                {webAnswer && !streaming && <WebSources results={m.web_results} text={text} />}
                {offerWeb && (
                    <div className="mt-3"><SearchWebButton onClick={() => onSearchWeb(question)} disabled={busy} /></div>
                )}
                {flagged && !streaming && (
                    <p className="mt-2 flex items-start gap-1.5 text-[11px] text-rose" data-testid="injection-flag">
                        <i className="bi bi-shield-exclamation mt-px" aria-hidden="true" />
                        {t('tutor.someOfTheCitedText')}
                    </p>
                )}
                {!streaming && <VerificationPanel message={m} checking={checking} />}
                {cites.length > 0 && !streaming && (
                    <div className="mt-3 pt-3 border-t border-white/10 flex flex-wrap gap-1.5">
                        {cites.map(c => (
                            <span key={c.id || c.title} className="inline-flex items-center gap-1 px-2 py-1 rounded-lg bg-white/5 text-[11px] text-ink-muted max-w-full">
                                <i className="bi bi-file-earmark-text shrink-0" aria-hidden="true" />
                                {c.id ? (
                                    <a href={readerHref(c.id, c.pages[0])} onClick={openCite(c.id, c.pages[0])} className="truncate hover:text-ink" title={t('tutor.openTitle', { title: c.title })}>{c.title}</a>
                                ) : <span className="truncate">{c.title}</span>}
                                {c.pages.length > 0 && (
                                    <span className="shrink-0">{t('tutor.p')}{c.pages.map((p, i) => (
                                        <React.Fragment key={p}>
                                            {i > 0 && ', '}
                                            {c.id ? (
                                                <a href={readerHref(c.id, p)} onClick={openCite(c.id, p)} aria-label={t('tutor.openTitleAtPageP', { title: c.title, p })}
                                                   className="underline decoration-dotted underline-offset-2 hover:text-violet">{fmtNum(p)}</a>
                                            ) : fmtNum(p)}
                                        </React.Fragment>
                                    ))}</span>
                                )}
                            </span>
                        ))}
                    </div>
                )}
                {offerVideos && (
                    <div className="mt-2">
                        {/* From the reader the answer carries {document, page}: the videos follow the page's topic. */}
                        <VideoSuggestButton courseId={courseId} q={question} language={m.language === 'bn' ? 'bn' : 'en'} testId="videos-on-this"
                                            reading={(m.metadata && m.metadata.reading) || null} />
                    </div>
                )}
            </div>
        </div>
    );
}

// Reader's tutor panel (learning/ReaderTutor.jsx): `reading` = {document, page} is sent with every
// question, `askRef.current` becomes ask(question) for its quick actions, `onOpenCitation(id, page)`
// may turn the reader's page instead of following a citation link (return true), and
// `onBusyChange(busy)` reports whether a question can be sent now.
// welcomeTitle: the empty thread's heading; onViewChange(view): 'loading' | 'empty' | 'chat' (the course
// tutor sizes itself to its welcome while the chat is empty).
export function ChatThread({ session, courseId, placeholder = t('tutor.askAQuestion'), suggestions = [], className = '',
                             reading = null, askRef = null, onOpenCitation = null, onBusyChange = null,
                             welcomeTitle = '', onViewChange = null }) {
    const sugId = useId();
    const [messages, setMessages] = useState([]);
    const [question, setQuestion] = useState('');
    const [asking, setAsking] = useState(false);
    const [streamingId, setStreamingId] = useState(null);
    const [loading, setLoading] = useState(true);
    const [style, setStyle] = useState((session && session.answer_style) || 'simple');
    const [strict, setStrict] = useState(!!(session && session.strict_mode));
    // Answers whose sentence check is still running (after their last token).
    const [checkingIds, setCheckingIds] = useState([]);
    const activeAsk = useRef(null);
    const [quota, refreshQuota] = useAiQuota();
    const [blocked, setBlocked] = useState(null);
    const mountedRef = useRef(true);
    const scrollRef = useRef(null);
    const questionRef = useRef(null);
    useEffect(() => {
        // The question box grows with what is typed or pasted (up to its max height, then scrolls).
        const el = questionRef.current;
        if (!el) return;
        el.style.height = 'auto';
        el.style.height = Math.min(el.scrollHeight + 2, 160) + 'px';
    }, [question]);
    const sessionId = session && session.id;
    const limit = blocked || questionBlock(quota);

    useEffect(() => () => { mountedRef.current = false; }, []);

    useEffect(() => {
        let alive = true;
        setMessages([]);
        if (!sessionId) { setLoading(!!session); return undefined; }
        setLoading(true);
        API.get('/chats/' + sessionId + '/')
            .then(d => {
                if (!alive) return;
                setMessages((d && d.messages) || []);
                if (d && d.answer_style) setStyle(d.answer_style);
                if (d) setStrict(!!d.strict_mode);
                setLoading(false);
            })
            .catch(() => { if (alive) setLoading(false); });
        return () => { alive = false; };
    }, [sessionId]);

    useEffect(() => {
        const el = scrollRef.current;
        if (el) el.scrollTop = el.scrollHeight;
    }, [messages]);

    const changeStyle = async (next) => {
        if (!sessionId || next === style) return;
        const previous = style;
        setStyle(next);
        try {
            await API.patch('/chats/' + sessionId + '/', { answer_style: next });
        } catch (err) {
            if (mountedRef.current) { setStyle(previous); ui.toast(err.message || t('tutor.couldNotChangeTheAnswer'), 'error'); }
        }
    };

    const changeStrict = async (next) => {
        if (!sessionId) return;
        setStrict(next);
        try {
            await API.patch('/chats/' + sessionId + '/', { strict_mode: next });
            ui.toast(next ? t('selfCheck.strictOn') : t('selfCheck.strictOff'), 'info');
        } catch (err) {
            if (mountedRef.current) { setStrict(!next); ui.toast(err.message || t('selfCheck.couldNotChangeStrict'), 'error'); }
        }
    };

    const ask = async (preset, { web = false } = {}) => {
        const q = String(preset != null ? preset : question).trim();
        if (!q || !sessionId || asking || limit) return;
        setAsking(true);
        setQuestion('');
        const userMsg = { id: 'u-' + Date.now(), role: 'user', content: q };
        const sid = 's-' + Date.now();
        setStreamingId(sid);
        activeAsk.current = sid;
        setMessages(prev => [...prev, userMsg, { id: sid, role: 'assistant', content: '' }]);
        let answered = null;
        try {
            await streamAnswer({
                sessionId, question: q, courseId: courseId || session.course, webSearch: web,
                ...(reading && reading.document ? { document: reading.document, page: reading.page } : {}),
                onToken: (content) => { if (mountedRef.current) setMessages(prev => prev.map(m => (m.id === sid ? { ...m, content } : m))); },
                onEvent: (evt) => {
                    if (mountedRef.current && evt.videos && !evt.answer) {
                        // The video cards of a "youtube video on ..." request, before done.
                        setMessages(prev => prev.map(m => (m.id === sid ? { ...m, metadata: { ...(m.metadata || {}), videos: evt.videos } } : m)));
                        return;
                    }
                    if (mountedRef.current && evt.solving && !evt.answer) {
                        // "Reading <paper> and working out its questions" until the first token.
                        setMessages(prev => prev.map(m => (m.id === sid ? { ...m, solving: evt.solving } : m)));
                        return;
                    }
                    if (mountedRef.current && evt.web_search && !evt.answer) {
                        // "Searching the web for ..." while the web answer is found and written.
                        setMessages(prev => prev.map(m => (m.id === sid ? { ...m, web_search: evt.web_search } : m)));
                        return;
                    }
                    if (mountedRef.current && evt.retrieval_query && !evt.answer) {
                        // "Searched your material for: ..." while the answer streams.
                        setMessages(prev => prev.map(m => (m.id === sid ? { ...m, retrieval_query: evt.retrieval_query } : m)));
                        return;
                    }
                    if (!mountedRef.current || !evt.answer) return;
                    if ('verification' in evt) {
                        // The sentence check (and strict mode's rewrite) of an answer.
                        setMessages(prev => prev.map(m => (m.id === evt.answer.id ? evt.answer : m)));
                        setCheckingIds(prev => prev.filter(id => id !== evt.answer.id));
                    } else if (evt.done) {
                        // The stored answer (with citations) replaces the streamed text; the
                        // sentence check follows without holding up the next question.
                        answered = evt.answer.id;
                        setMessages(prev => prev.map(m => (m.id === userMsg.id && evt.question ? evt.question : m.id === sid ? evt.answer : m)));
                        if (evt.verifying) setCheckingIds(prev => [...prev, evt.answer.id]);
                        if (activeAsk.current === sid) { setAsking(false); setStreamingId(null); }
                        refreshQuota();
                    }
                },
            });
            if (!answered) {
                const detail = await API.get('/chats/' + sessionId + '/');
                if (mountedRef.current && detail && detail.messages) setMessages(detail.messages);
                refreshQuota();
            }
        } catch (err) {
            if (mountedRef.current) {
                setMessages(prev => prev.filter(m => m.id !== sid && m.id !== userMsg.id));
                setQuestion(q);
                if (err.code === 'quota_exceeded') {
                    setBlocked({ ...(err.details || {}), message: err.message });
                } else {
                    ui.toast(err.message || t('tutor.theTutorCouldNotAnswer'), 'error');
                }
            }
        } finally {
            if (mountedRef.current) {
                if (answered) setCheckingIds(prev => prev.filter(id => id !== answered));
                if (activeAsk.current === sid) { setAsking(false); setStreamingId(null); }
            }
        }
    };

    // The reader's panel sends its quick actions through the same ask (the latest props and state).
    if (askRef) askRef.current = ask;
    const busy = asking || loading || !sessionId || !!limit;
    useEffect(() => { if (onBusyChange) onBusyChange(busy); }, [busy]);
    const view = loading ? 'loading' : messages.length ? 'chat' : 'empty';
    useEffect(() => { if (onViewChange) onViewChange(view); }, [view]);

    return (
        <div className={'flex flex-col min-h-0 ' + className}>
            <div ref={scrollRef} className="flex-1 min-h-0 overflow-y-auto space-y-4 pr-1" aria-live="polite">
                {loading ? (
                    <div className="space-y-3 animate-pulse"><div className="h-10 w-2/3 rounded-2xl bg-white/5" /><div className="h-16 w-4/5 rounded-2xl bg-white/5 ml-auto" /></div>
                ) : messages.length === 0 ? (
                    <div className="flex flex-col items-center text-center py-4" data-testid="tutor-welcome">
                        <span className="w-12 h-12 rounded-2xl bg-violet/15 text-violet flex items-center justify-center mb-3" aria-hidden="true"><i className="bi bi-stars text-xl" /></span>
                        <p className="font-display text-lg font-semibold mb-1">{welcomeTitle || t('tutor.askAboutYourMaterial')}</p>
                        <p className="text-ink-muted text-sm max-w-sm">{t('tutor.answersComeOnlyFromThis')}</p>
                        {suggestions.length > 0 && (
                            <div className="w-full max-w-md mt-4 text-left">
                                <p className="text-[11px] font-semibold text-ink-muted uppercase tracking-widest mb-2" id={sugId}>{t('tutor.tryAsking')}</p>
                                <ul className="space-y-1.5" aria-labelledby={sugId} data-testid="tutor-suggestions">
                                    {suggestions.map(s => (
                                        <li key={s}>
                                            <button type="button" onClick={() => ask(s)} disabled={!sessionId || !!limit}
                                                    className="w-full flex items-center gap-2.5 px-3 py-2 rounded-xl bg-white/5 border border-white/10 text-sm text-left hover:border-violet/40 hover:text-violet transition-colors group disabled:opacity-50">
                                                <i className="bi bi-chat-left-text text-violet shrink-0" aria-hidden="true" />
                                                <span className="flex-1 min-w-0">{s}</span>
                                                <i className="bi bi-arrow-up-right text-xs text-ink-muted group-hover:text-violet shrink-0" aria-hidden="true" />
                                            </button>
                                        </li>
                                    ))}
                                </ul>
                            </div>
                        )}
                    </div>
                ) : messages.map((m, i) => <ChatMessage key={m.id} m={m} streaming={asking && m.id === streamingId} checking={checkingIds.includes(m.id)} courseId={courseId || (session && session.course)}
                                                    question={i > 0 && messages[i - 1].role === 'user' ? messages[i - 1].content : ''}
                                                    onSearchWeb={(q) => ask(q, { web: true })} busy={asking || !!limit} onOpenCitation={onOpenCitation} />)}
            </div>
            {limit ? (
                <div className="mt-3"><QuotaExceededCard info={limit} /></div>
            ) : (
                <form onSubmit={e => { e.preventDefault(); ask(); }} className="mt-4 flex items-end gap-2" data-testid="composer">
                    {/* A text area, so pasted code keeps its lines (a one-line input joined them):
                        Enter sends, Shift+Enter starts a new line, an IME composition is left alone.
                        Mic and send share its one-line height (rem, so projector mode scales them together). */}
                    <textarea ref={questionRef} rows={1} value={question} onChange={e => setQuestion(e.target.value)}
                              onKeyDown={e => {
                                  if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); ask(); }
                              }}
                              placeholder={placeholder} aria-label={t('tutor.yourQuestion')} title={t('tutor.newLineHint')}
                              className={FIELD + ' resize-none max-h-40 overflow-y-auto leading-normal min-h-[3.125rem]'} disabled={!sessionId} />
                    <VoiceInputButton value={question} onChange={setQuestion} disabled={!sessionId || asking} className={COMPOSER_BTN}
                                      onTranscript={() => questionRef.current && questionRef.current.focus()} />
                    <button type="submit" disabled={asking || !question.trim() || !sessionId} aria-label={t('tutor.sendQuestion')}
                            className={btn('primary') + ' ' + COMPOSER_BTN + ' !px-0'}>
                        {asking ? <span className="spinner" aria-hidden="true" /> : <i className="bi bi-arrow-up text-base" aria-hidden="true" />}
                    </button>
                </form>
            )}
            {/* One quiet row under the box: the answer settings (opening upward) and what is left today. */}
            <div className="mt-2 flex flex-wrap items-center justify-between gap-x-3 gap-y-1 min-h-[1.75rem]">
                <AnswerSettings modes={ANSWER_MODES} style={style} onStyle={changeStyle} strict={strict} onStrict={changeStrict} disabled={!sessionId} />
                <div className="flex flex-wrap items-center gap-2">
                    <ModelBadge />
                    {!limit && <QuotaHint quota={quota} />}
                </div>
            </div>
        </div>
    );
}

// Suggested first questions from the course's concept map: the weakest important concept first, then
// a link between two concepts and a quiz; generic ones when the map is empty or not built yet.
function courseSuggestions(nodes) {
    const rank = { weak: 0, learning: 1, mastered: 2 };
    const named = (nodes || []).filter(n => n && n.name && String(n.name).length <= 48);
    const sorted = [...named].sort((a, b) => ((rank[a.band] ?? 1) - (rank[b.band] ?? 1)) || ((b.importance || 0) - (a.importance || 0)));
    const [first, second, third] = sorted;
    if (!first) {
        return [t('tutor.summarizeTheKeyIdeas'), t('tutor.whatShouldIStudyFirst'), t('tutor.explainTheHardestConceptSimply'), t('tutor.quizMeOnTheMain')];
    }
    return [
        t('tutor.suggestExplain', { concept: first.name }),
        second ? t('tutor.suggestRelate', { a: second.name, b: first.name }) : t('tutor.summarizeTheKeyIdeas'),
        t('tutor.suggestQuiz', { concept: (third || second || first).name }),
        t('tutor.whatShouldIStudyFirst'),
    ];
}

// className: position (e.g. sticky); fillClassName: the height once the chat has messages - an empty
// chat is only as tall as its welcome, so the course page shows no large empty box.
export function CourseTutor({ courseId, courseCode, className = '', fillClassName = '' }) {
    const [session, setSession] = useState(null);
    const [failed, setFailed] = useState(false);
    const [view, setView] = useState('loading');
    const [suggestions, setSuggestions] = useState(null);
    useEffect(() => {
        let alive = true;
        setSession(null); setFailed(false); setView('loading'); setSuggestions(null);
        getAll('/chats/').then(async (list) => {
            // The course's own chat - not a document's chat from the reader's tutor panel.
            let s = list.find(x => x.course === courseId && !x.document);
            if (!s) s = await API.post('/chats/', { course: courseId, title: courseCode ? t('tutor.courseTutorTitle', { code: courseCode }) : t('tutor.courseTutor') });
            if (alive) setSession(s);
        }).catch(() => { if (alive) setFailed(true); });
        return () => { alive = false; };
    }, [courseId]);
    useEffect(() => {
        if (view !== 'empty' || suggestions) return undefined;
        let alive = true;
        API.get(`/learner/map/?course=${encodeURIComponent(courseId)}`)
            .then(d => { if (alive) setSuggestions(courseSuggestions(d && d.nodes)); })
            .catch(() => { if (alive) setSuggestions(courseSuggestions([])); });
        return () => { alive = false; };
    }, [view, courseId, suggestions]);

    const fill = view === 'chat';
    return (
        <section className={'glass rounded-3xl p-5 flex flex-col ' + className + (fill ? ' ' + fillClassName : '')} aria-label={t('tutor.courseTutor')}
                 data-testid="course-tutor" data-view={view}>
            <div className="flex items-center justify-between mb-4">
                <h2 className="font-display text-lg font-semibold flex items-center gap-2">
                    <span className="w-8 h-8 rounded-xl bg-violet/15 text-violet flex items-center justify-center" aria-hidden="true"><i className="bi bi-stars" /></span>{t('tutor.courseTutor')}
                </h2>
                <a href="#/chat" className={PANEL_LINK}>{t('tutor.allChats')} <i className="bi bi-arrow-up-right" aria-hidden="true" /></a>
            </div>
            {failed ? (
                <p className="text-sm text-ink-muted">{t('tutor.couldnTStartTheTutor')}</p>
            ) : (
                <>
                {/* While the chat loads (a few seconds on a cold server): message shapes, not an empty box. */}
                {view === 'loading' && (
                    <div className="space-y-3 mb-4 animate-pulse" aria-busy="true" aria-label={t('common.loading')} data-testid="course-tutor-loading">
                        <div className="ml-auto h-9 w-2/3 rounded-2xl bg-white/5" />
                        <div className="h-24 w-11/12 rounded-2xl bg-violet/10" />
                        <div className="ml-auto h-9 w-1/2 rounded-2xl bg-white/5" />
                    </div>
                )}
                <ChatThread session={session || { pending: true }} courseId={courseId} className={fill ? 'flex-1' : ''} onViewChange={setView}
                            placeholder={(courseCode ? t('tutor.askAboutCoursecode', { courseCode }) : t('tutor.askAboutThisCourse'))}
                            welcomeTitle={courseCode ? t('tutor.courseWelcomeTitle', { code: courseCode }) : ''}
                            suggestions={view === 'empty' ? (suggestions || []) : []} />
                </>
            )}
        </section>
    );
}

// The height that ends the element `gap` px above the bottom of the screen - above the phone's fixed
// bottom bar (.bottom-nav) when it is shown - so the tutor's question box is in view without scrolling.
function useFitToViewport(ref, deps, { gap = 16, min = 360 } = {}) {
    const [height, setHeight] = useState(null);
    useLayoutEffect(() => {
        const el = ref.current;
        if (!el) return undefined;
        const measure = () => {
            const top = el.getBoundingClientRect().top + window.scrollY;
            const bar = document.querySelector('.bottom-nav');
            const barH = bar && getComputedStyle(bar).display !== 'none' ? bar.getBoundingClientRect().height : 0;
            setHeight(Math.max(min, Math.floor(window.innerHeight - top - barH - gap)));
        };
        measure();
        // Web fonts can change the header's height after the first measurement.
        if (document.fonts && document.fonts.ready) document.fonts.ready.then(() => { if (ref.current) measure(); });
        window.addEventListener('resize', measure);
        return () => window.removeEventListener('resize', measure);
    }, deps);
    return height;
}

export function ChatPage() {
    const isWide = useMediaQuery('(min-width: 1024px)');
    const [sessions, setSessions] = useState([]);
    const [courses, setCourses] = useState([]);
    const [active, setActive] = useState(null);
    const [loading, setLoading] = useState(true);
    const [showNew, setShowNew] = useState(false);
    const [newCourseId, setNewCourseId] = useState('');
    const [newTitle, setNewTitle] = useState('');
    const [query, setQuery] = useState('');
    const [creating, setCreating] = useState(false);
    const threadRef = useRef(null);
    const fitHeight = useFitToViewport(threadRef, [loading, isWide, !!active, courses.length]);

    useEffect(() => {
        let alive = true;
        Promise.all([getAll('/chats/').catch(() => []), getAll('/courses/').catch(() => [])]).then(([s, c]) => {
            if (!alive) return;
            const sorted = [...s].sort((a, b) => new Date(b.updated_at) - new Date(a.updated_at));
            setSessions(sorted); setCourses(c); setNewCourseId(c[0] ? c[0].id : '');
            if (window.matchMedia && window.matchMedia('(min-width: 1024px)').matches && sorted[0]) setActive(sorted[0]);
            setLoading(false);
        });
        return () => { alive = false; };
    }, []);

    const createSession = async (e) => {
        e.preventDefault();
        if (!newCourseId) return;
        setCreating(true);
        try {
            const course = courses.find(c => c.id === newCourseId);
            const s = await API.post('/chats/', { course: newCourseId, title: newTitle.trim() || (course ? t('tutor.valueChat', { value: course.code }) : t('tutor.newChat')) });
            if (s) { setSessions(prev => [s, ...prev]); setActive(s); setShowNew(false); setNewTitle(''); }
        } catch (err) { ui.toast(err.message, 'error'); }
        finally { setCreating(false); }
    };

    const removeSession = async (s) => {
        const ok = await ui.confirm({ title: t('tutor.deleteThisChat'), body: t('tutor.titleAndItsMessagesWill', { title: s.title }), confirmLabel: t('common.delete'), danger: true });
        if (!ok) return;
        try {
            await API.delete(`/chats/${s.id}/`);
            setSessions(prev => prev.filter(x => x.id !== s.id));
            if (active && active.id === s.id) setActive(null);
        } catch (err) { ui.toast(err.message, 'error'); }
    };

    if (loading) return <LoadingSkeleton />;

    const shown = sessions.filter(s => !query || (s.title + ' ' + (s.course_code || '')).toLowerCase().includes(query.toLowerCase()));
    const showList = isWide || !active;
    const showThread = isWide || !!active;

    return (
        <div className="space-y-4">
            {/* A compact header: the conversation gets the height (its box fills the screen above the
                phone's bottom bar, so the question box is always in view). */}
            <header className="flex items-center justify-between gap-3">
                <div className="min-w-0">
                    <p className="text-violet font-mono text-[11px] uppercase tracking-widest">{t('tutor.aiTutor')}</p>
                    <h1 className="font-display text-2xl md:text-3xl font-semibold tracking-tight leading-tight truncate">{t('tutor.askAnything')}</h1>
                </div>
                <button onClick={() => setShowNew(true)} disabled={courses.length === 0} className={btn('ai') + ' shrink-0'}><i className="bi bi-plus-lg" aria-hidden="true" />{t('tutor.newChat')}</button>
            </header>

            {courses.length === 0 ? (
                <EmptyState icon="bi-stars" title={t('common.createACourseFirst')} desc={t('tutor.theTutorAnswersFromA')}
                            action={<a href="#/courses" className={btn('primary')}>{t('common.createACourse')}</a>} />
            ) : (
                <div className="grid grid-cols-1 lg:grid-cols-[300px_minmax(0,1fr)] gap-6 items-start">
                    {showList && (
                        <aside className="glass rounded-3xl p-3 lg:sticky lg:top-24 flex flex-col" aria-label={t('tutor.chats')}
                               style={isWide && fitHeight ? { maxHeight: fitHeight } : undefined}>
                            <div className="relative mb-2">
                                <i className="bi bi-search absolute left-3 top-1/2 -translate-y-1/2 text-ink-muted text-sm" aria-hidden="true" />
                                <input value={query} onChange={e => setQuery(e.target.value)} placeholder={t('tutor.searchChats')} aria-label={t('tutor.searchChats')}
                                       className="w-full pl-9 pr-3 py-2 rounded-xl bg-white/5 border border-white/5 text-sm focus:border-accent focus:outline-none" />
                            </div>
                            <ul className="space-y-1 lg:flex-1 lg:min-h-0 overflow-y-auto" data-testid="chat-list">
                                {shown.length === 0 && <li className="text-sm text-ink-muted px-3 py-4">{t('tutor.noChatsYet')}</li>}
                                {shown.map(s => {
                                    const on = active && active.id === s.id;
                                    return (
                                        <li key={s.id} className={`group flex items-center rounded-xl transition ${on ? 'bg-violet/10' : 'hover:bg-white/5'}`}>
                                            <button onClick={() => setActive(s)} aria-current={on ? 'true' : undefined} className="flex-1 min-w-0 text-left px-3 py-2.5">
                                                <p className={`text-sm font-medium truncate ${on ? 'text-violet' : ''}`}>{s.title}</p>
                                                <p className="text-xs text-ink-muted truncate">{[s.course_code, t('tutor.countMessages', { count: s.message_count || 0 }), fmtDate(s.updated_at)].filter(Boolean).join(' · ')}</p>
                                            </button>
                                            {/* Shown on hover or keyboard focus (always on touch screens). */}
                                            <button onClick={() => removeSession(s)} aria-label={t('tutor.deleteChatTitle', { title: s.title })} title={t('common.delete')}
                                                    className={ICON_BTN_DANGER + ' row-action mr-1'} data-testid="chat-delete"><i className="bi bi-trash3" aria-hidden="true" /></button>
                                        </li>
                                    );
                                })}
                            </ul>
                        </aside>
                    )}
                    {showThread && (
                        <section ref={threadRef} className="glass rounded-3xl p-4 md:p-5 flex flex-col" aria-label={t('tutor.conversation')} data-testid="chat-conversation"
                                 style={{ height: fitHeight || undefined, minHeight: fitHeight ? undefined : 460 }}>
                            {active ? (
                                <>
                                    <div className="flex items-center gap-3 pb-3 mb-3 border-b border-white/5">
                                        {!isWide && <button onClick={() => setActive(null)} aria-label={t('tutor.backToChats')} className={ICON_BTN}><i className="bi bi-arrow-left" aria-hidden="true" /></button>}
                                        <div className="min-w-0 flex-1">
                                            <p className="font-medium truncate">{active.title}</p>
                                            <p className="text-xs text-ink-muted">{active.course_code}</p>
                                        </div>
                                        {active.document && (
                                            // A document's chat from the reader's tutor panel: back to reading it.
                                            <a href={`#/read/${active.document}`} className={btn('ghost', 'sm') + ' shrink-0'} data-testid="chat-open-reader">
                                                <i className="bi bi-book" aria-hidden="true" />{t('readerTutor.openReader')}
                                            </a>
                                        )}
                                    </div>
                                    <ChatThread key={active.id} session={active} courseId={active.course} className="flex-1"
                                                suggestions={[t('tutor.summarizeThisCourse'), t('tutor.quizMeOnTheMain'), t('tutor.whatAreTheKeyDefinitions')]} />
                                </>
                            ) : (
                                <div className="flex-1 flex flex-col items-center justify-center text-center">
                                    <span className="w-14 h-14 rounded-2xl bg-violet/15 text-violet flex items-center justify-center mb-4"><i className="bi bi-stars text-2xl" /></span>
                                    <p className="font-display text-2xl font-semibold mb-1">{t('tutor.pickAChat')}</p>
                                    <p className="text-ink-muted text-sm">{t('tutor.orStartANewOne')}</p>
                                </div>
                            )}
                        </section>
                    )}
                </div>
            )}

            {showNew && (
                <Modal title={t('tutor.newChat')} onClose={() => setShowNew(false)}>
                    <form onSubmit={createSession} className="space-y-4">
                        <div>
                            <label className={LABEL} htmlFor="chat-course">{t('common.course')}</label>
                            <select id="chat-course" value={newCourseId} onChange={e => setNewCourseId(e.target.value)} className={FIELD} required>
                                {courses.map(c => <option key={c.id} value={c.id}>{c.code} — {c.title}</option>)}
                            </select>
                        </div>
                        <div>
                            <label className={LABEL} htmlFor="chat-title">{t('common.titleOptional')}</label>
                            <input id="chat-title" value={newTitle} onChange={e => setNewTitle(e.target.value)} className={FIELD} placeholder={t('tutor.eGExamRevision')} />
                        </div>
                        <div className="flex gap-3 pt-2">
                            <button type="button" onClick={() => setShowNew(false)} className={btn('ghost') + ' flex-1'}>{t('common.cancel')}</button>
                            <button type="submit" disabled={creating || !newCourseId} className={btn('primary') + ' flex-1'}>{creating ? t('common.creating') : t('tutor.startChat')}</button>
                        </div>
                    </form>
                </Modal>
            )}
        </div>
    );
}
