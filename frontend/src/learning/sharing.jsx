// Sharing decks and quizzes: the share modal, the public #/shared/<token> page
// and the import controls (also used by study groups).
import React, { useEffect, useState } from 'react';
import { EYEBROW, FIELD, H1, LABEL, Logo, Modal, btn, fmtDate, ui } from '../components/ui';
import { API, getAll } from '../lib/api';
import { t } from '../lib/i18n';

const PENDING_KEY = 'sm.learning.pendingShare';
const ITEM_KEY = { deck: 'common.nCards', quiz: 'common.nQuestions' };
const KIND_ICON = { deck: 'bi-layers', quiz: 'bi-patch-question' };

export const shareUrl = (token) => `${window.location.origin}/#/shared/${token}`;

/** Copy text; falls back to selecting an input when the clipboard API is unavailable. */
export async function copyText(text, inputId) {
    try {
        await navigator.clipboard.writeText(text);
        return true;
    } catch {
        const el = inputId && document.getElementById(inputId);
        if (el) { el.focus(); el.select(); try { return document.execCommand('copy'); } catch { return false; } }
        return false;
    }
}

// ── import controls (course picker + Import) ────────────────────────────────
export function ImportControls({ token, kind, onImported, compact = false }) {
    const [courses, setCourses] = useState(null);
    const [course, setCourse] = useState('');
    const [busy, setBusy] = useState(false);
    const [done, setDone] = useState(null);

    useEffect(() => {
        let alive = true;
        getAll('/courses/').then((list) => { if (alive) { setCourses(list); if (list.length) setCourse(list[0].id); } })
            .catch(() => { if (alive) setCourses([]); });
        return () => { alive = false; };
    }, []);

    const submit = async (e) => {
        e.preventDefault();
        if (!course) return;
        setBusy(true);
        try {
            const res = await API.post(`/shares/${token}/import/`, { course });
            if (!res) return;
            setDone(res);
            ui.toast(t('sharing.importedIntoCourseCode', { course_code: res.course_code }), 'success');
            if (onImported) onImported(res);
        } catch (err) { ui.toast(err.message, 'error'); }
        finally { setBusy(false); }
    };

    if (done) {
        const open = done.kind === 'quiz' ? `#/quizzes/${done.id}` : '#/review';
        return (
            <div className="flex flex-wrap items-center gap-3 fade-in">
                <span className="text-sm text-emerald inline-flex items-center gap-1.5"><i className="bi bi-check-circle-fill" aria-hidden="true" />{t('sharing.importedIntoCourseCode2', { course_code: done.course_code })}</span>
                <a href={open} className={btn('primary', compact ? 'sm' : 'md')}>{done.kind === 'quiz' ? <><i className="bi bi-play-fill" />{t('common.startQuiz')}</> : <><i className="bi bi-layers" />{t('sharing.reviewCards')}</>}</a>
            </div>
        );
    }
    if (courses === null) return <div className="h-11 rounded-xl bg-white/5 animate-pulse" aria-busy="true" aria-label={t('sharing.loadingYourCourses')} />;
    if (!courses.length) {
        return <p className="text-sm text-ink-muted">{kind === 'deck' ? t('sharing.createCourseFirstDeck') : t('sharing.createCourseFirstQuiz')} <a href="#/courses" className="text-accent hover:underline">{t('common.goToCourses')}</a></p>;
    }
    const selectId = `import-course-${token}`;
    return (
        <form onSubmit={submit} className={`flex ${compact ? 'flex-row items-end' : 'flex-col sm:flex-row sm:items-end'} gap-2`}>
            <div className="flex-1 min-w-0">
                <label htmlFor={selectId} className={compact ? 'sr-only' : LABEL}>{t('sharing.importIntoCourse')}</label>
                <select id={selectId} value={course} onChange={e => setCourse(e.target.value)} className={FIELD + (compact ? ' py-2 text-sm' : '')}>
                    {courses.map(c => <option key={c.id} value={c.id}>{c.code} · {c.title}</option>)}
                </select>
            </div>
            <button type="submit" disabled={busy} className={btn('primary', compact ? 'sm' : 'md') + ' shrink-0'}>
                {busy ? <span className="spinner" aria-hidden="true" /> : <i className="bi bi-box-arrow-in-down" aria-hidden="true" />}{t('common.import')}
            </button>
        </form>
    );
}

// ── share modal ─────────────────────────────────────────────────────────────
export function ShareModal({ kind, id, title, onClose }) {
    const [link, setLink] = useState(null);
    const [error, setError] = useState('');
    const [groups, setGroups] = useState([]);
    const [group, setGroup] = useState('');
    const [busy, setBusy] = useState(false);

    useEffect(() => {
        let alive = true;
        API.post('/shares/', { kind, id }).then((l) => { if (alive && l) setLink(l); })
            .catch((e) => { if (alive) setError(e.message); });
        API.get('/groups/').then((g) => { if (alive && Array.isArray(g)) { setGroups(g); if (g.length) setGroup(g[0].id); } }).catch(() => {});
        return () => { alive = false; };
    }, [kind, id]);

    const copy = async () => {
        const ok = await copyText(shareUrl(link.token), 'share-link');
        ui.toast(ok ? t('sharing.linkCopied') : t('sharing.selectTheLinkAndCopy'), ok ? 'success' : 'info');
    };
    const revoke = async () => {
        const ok = await ui.confirm({ title: t('sharing.revokeThisLink'), body: t('sharing.peopleWhoHaveItCan'), confirmLabel: t('sharing.revoke'), danger: true });
        if (!ok) return;
        try { await API.delete(`/shares/${link.token}/`); ui.toast(t('sharing.linkRevoked'), 'success'); onClose(); }
        catch (e) { ui.toast(e.message, 'error'); }
    };
    const toGroup = async () => {
        setBusy(true);
        try {
            await API.post(`/groups/${group}/shares/`, { kind, id });
            const name = (groups.find(g => g.id === group) || {}).name;
            ui.toast((name ? t('sharing.sharedWithName', { name }) : t('sharing.sharedWithGroup')), 'success');
        } catch (e) { ui.toast(e.message, 'error'); }
        finally { setBusy(false); }
    };

    return (
        <Modal title={kind === 'deck' ? t('sharing.shareDeck') : t('sharing.shareQuiz')} onClose={onClose} width="max-w-lg">
            <p className="text-sm text-ink-muted mb-5">{t('sharing.anyoneCanPreview', { title: <span className="text-ink font-medium">{title}</span> })}</p>
            {error ? <p role="alert" className="px-4 py-3 rounded-xl bg-rose/10 border border-rose/20 text-rose text-sm">{error}</p> : !link ? (
                <div className="h-12 rounded-xl bg-white/5 animate-pulse" aria-busy="true" aria-label={t('sharing.creatingLink')} />
            ) : (
                <div className="space-y-5 fade-in">
                    <div>
                        <label htmlFor="share-link" className={LABEL}>{t('sharing.shareLink')}</label>
                        <div className="flex gap-2">
                            <input id="share-link" readOnly value={shareUrl(link.token)} onFocus={e => e.target.select()} className={FIELD + ' font-mono text-xs'} />
                            <button type="button" onClick={copy} className={btn('primary') + ' shrink-0'}><i className="bi bi-clipboard" aria-hidden="true" />{t('common.copy')}</button>
                        </div>
                        <p className="text-xs text-ink-muted mt-2">{t('sharing.importsCreated', { count: link.import_count, date: fmtDate(link.created_at) })}{link.expires_at ? ' · ' + t('sharing.expires', { date: fmtDate(link.expires_at) }) : ''}</p>
                    </div>
                    <div className="border-t border-white/10 pt-5">
                        <p className={LABEL}>{t('common.studyGroup')}</p>
                        {groups.length ? (
                            <div className="flex gap-2">
                                <label htmlFor="share-group" className="sr-only">{t('common.studyGroup')}</label>
                                <select id="share-group" value={group} onChange={e => setGroup(e.target.value)} className={FIELD}>
                                    {groups.map(g => <option key={g.id} value={g.id}>{g.name}</option>)}
                                </select>
                                <button type="button" onClick={toGroup} disabled={busy} className={btn('ghost') + ' shrink-0'}><i className="bi bi-people" aria-hidden="true" />{t('sharing.post')}</button>
                            </div>
                        ) : <p className="text-sm text-ink-muted">{t('sharing.postToGroup', { group: <a href="#/groups" onClick={onClose} className="text-accent hover:underline">{t('sharing.studyGroup')}</a> })}</p>}
                    </div>
                    <div className="flex justify-between items-center gap-3 border-t border-white/10 pt-5">
                        <button type="button" onClick={revoke} className={btn('danger', 'sm')}><i className="bi bi-slash-circle" aria-hidden="true" />{t('sharing.revokeLink')}</button>
                        <button type="button" onClick={onClose} className={btn('ghost', 'sm')}>{t('common.done')}</button>
                    </div>
                </div>
            )}
        </Modal>
    );
}

// ── #/shared/<token> ───────────────────────────────────────────────────────
function SharedPreview({ token, user }) {
    const [data, setData] = useState(null);
    const [error, setError] = useState('');

    useEffect(() => {
        let alive = true;
        API.get(`/shares/${token}/`).then((d) => { if (alive && d) setData(d); })
            .catch((e) => { if (alive) setError(e.message || t('sharing.thisShareLinkIsNo')); });
        return () => { alive = false; };
    }, [token]);

    const signIn = (route) => {
        try { window.sessionStorage.setItem(PENDING_KEY, token); } catch { /* private mode: user reopens the link */ }
        window.location.hash = route;
    };

    if (error) {
        return (
            <div className="glass rounded-3xl p-8 text-center max-w-lg mx-auto fade-in">
                <span className="w-14 h-14 rounded-2xl bg-white/5 text-ink-muted flex items-center justify-center mx-auto mb-4"><i className="bi bi-link-45deg text-2xl" aria-hidden="true" /></span>
                <h1 className="font-display text-2xl font-semibold mb-2">{t('sharing.linkUnavailable')}</h1>
                <p className="text-ink-muted text-sm">{t('sharing.errorAskWhoeverSentIt', { error })}</p>
                <a href="#/" className={btn('ghost') + ' mt-6'}>{user ? t('common.dashboard') : t('sharing.studymateHome')}</a>
            </div>
        );
    }
    if (!data) return <div className="max-w-2xl mx-auto glass rounded-3xl p-8 space-y-4 animate-pulse" aria-busy="true" aria-label={t('sharing.loadingTheSharedItem')}>{[0, 1, 2].map(i => <div key={i} className="h-5 rounded bg-white/5" />)}</div>;

    return (
        <article className="max-w-2xl mx-auto space-y-5 page-enter">
            <header>
                <p className={EYEBROW}><i className={`bi ${KIND_ICON[data.kind]} mr-1.5`} aria-hidden="true" />{data.kind === 'deck' ? t('sharing.sharedDeck') : t('sharing.sharedQuiz')}</p>
                <h1 className={H1}>{data.title}</h1>
                <p className="text-ink-muted mt-2">{data.is_owner ? t('sharing.youSharedThis') : t('sharing.ownerNameSharedThis', { owner_name: data.owner_name })} · {t(ITEM_KEY[data.kind] || 'sharing.nItems', { count: data.item_count })}{data.import_count ? ' ' + t('sharing.importedCountTimes', { count: data.import_count }) : ''}</p>
            </header>
            <div className="glass rounded-3xl p-5 md:p-6 space-y-5">
                {data.description && <p className="text-sm text-ink-muted">{data.description}</p>}
                {data.topics.length > 0 && (
                    <div className="flex flex-wrap gap-2" aria-label={t('common.topics')}>
                        {data.topics.map(t => <span key={t} className="px-2.5 py-1 rounded-full text-xs bg-violet/10 text-violet border border-violet/20">{t}</span>)}
                    </div>
                )}
                {data.sample.length > 0 && (
                    <div>
                        <p className={LABEL}>{t('sharing.aFirstLook')}</p>
                        <ol className="space-y-2">
                            {data.sample.map((s, i) => (
                                <li key={i} className="flex gap-3 text-sm rounded-xl bg-white/5 border border-white/10 px-4 py-3">
                                    <span className="font-mono text-xs text-accent pt-0.5">{String(i + 1).padStart(2, '0')}</span><span className="min-w-0 break-words">{s}</span>
                                </li>
                            ))}
                        </ol>
                        <p className="text-xs text-ink-muted mt-2"><i className="bi bi-lock mr-1" aria-hidden="true" />{t('sharing.answersAreHiddenUntilYou')}</p>
                    </div>
                )}
                <div className="border-t border-white/10 pt-5">
                    {user ? (
                        <ImportControls token={token} kind={data.kind} />
                    ) : (
                        <div className="flex flex-col sm:flex-row sm:items-center gap-3">
                            <p className="text-sm text-ink-muted flex-1">{data.kind === 'deck' ? t('sharing.signInImportDeck') : t('sharing.signInImport')}</p>
                            <div className="flex gap-2">
                                <button type="button" onClick={() => signIn('#/login')} className={btn('primary')}><i className="bi bi-box-arrow-in-right" aria-hidden="true" />{t('sharing.signInToImport')}</button>
                                <button type="button" onClick={() => signIn('#/register')} className={btn('ghost')}>{t('common.createAccount')}</button>
                            </div>
                        </div>
                    )}
                </div>
            </div>
        </article>
    );
}

export function SharedPage({ token, user }) {
    if (user) return <SharedPreview token={token} user={user} />;
    // Signed out there is no app shell: a minimal frame around the preview.
    return (
        <div className="min-h-screen relative overflow-hidden">
            <div className="mesh-bg" />
            <div className="relative z-10 px-4 py-8 md:py-14">
                <a href="#/" className="flex items-center justify-center gap-2 mb-8 md:mb-12" aria-label="StudyMate"><Logo size={36} /><span className="font-display text-xl font-semibold">StudyMate</span></a>
                <SharedPreview token={token} user={null} />
            </div>
        </div>
    );
}

/** After signing in from a share link, return to it once. */
export function PendingShareRedirect() {
    useEffect(() => {
        let token = null;
        try { token = window.sessionStorage.getItem(PENDING_KEY); window.sessionStorage.removeItem(PENDING_KEY); } catch { /* storage disabled */ }
        if (token && /^[A-Za-z0-9_-]{8,64}$/.test(token) && !window.location.hash.startsWith('#/shared/')) window.location.hash = `#/shared/${token}`;
    }, []);
    return null;
}
