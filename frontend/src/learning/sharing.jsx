// Sharing decks and quizzes: the share modal, the public #/shared/<token> page
// and the import controls (also used by study groups).
import React, { useEffect, useState } from 'react';
import { EYEBROW, FIELD, H1, LABEL, Logo, Modal, btn, fmtDate, plural, ui } from '../components/ui';
import { API, getAll } from '../lib/api';

const PENDING_KEY = 'sm.learning.pendingShare';
const ITEM_WORD = { deck: ['card', 'cards'], quiz: ['question', 'questions'] };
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
            ui.toast(`Imported into ${res.course_code}.`, 'success');
            if (onImported) onImported(res);
        } catch (err) { ui.toast(err.message, 'error'); }
        finally { setBusy(false); }
    };

    if (done) {
        const open = done.kind === 'quiz' ? `#/quizzes/${done.id}` : '#/review';
        return (
            <div className="flex flex-wrap items-center gap-3 fade-in">
                <span className="text-sm text-emerald inline-flex items-center gap-1.5"><i className="bi bi-check-circle-fill" aria-hidden="true" />Imported into {done.course_code}</span>
                <a href={open} className={btn('primary', compact ? 'sm' : 'md')}>{done.kind === 'quiz' ? <><i className="bi bi-play-fill" />Start quiz</> : <><i className="bi bi-layers" />Review cards</>}</a>
            </div>
        );
    }
    if (courses === null) return <div className="h-11 rounded-xl bg-white/5 animate-pulse" aria-busy="true" aria-label="Loading your courses" />;
    if (!courses.length) {
        return <p className="text-sm text-ink-muted">Create a course first, then import this {kind} into it. <a href="#/courses" className="text-accent hover:underline">Go to courses</a></p>;
    }
    const selectId = `import-course-${token}`;
    return (
        <form onSubmit={submit} className={`flex ${compact ? 'flex-row items-end' : 'flex-col sm:flex-row sm:items-end'} gap-2`}>
            <div className="flex-1 min-w-0">
                <label htmlFor={selectId} className={compact ? 'sr-only' : LABEL}>Import into course</label>
                <select id={selectId} value={course} onChange={e => setCourse(e.target.value)} className={FIELD + (compact ? ' py-2 text-sm' : '')}>
                    {courses.map(c => <option key={c.id} value={c.id}>{c.code} · {c.title}</option>)}
                </select>
            </div>
            <button type="submit" disabled={busy} className={btn('primary', compact ? 'sm' : 'md') + ' shrink-0'}>
                {busy ? <span className="spinner" aria-hidden="true" /> : <i className="bi bi-box-arrow-in-down" aria-hidden="true" />}Import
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
        ui.toast(ok ? 'Link copied.' : 'Select the link and copy it.', ok ? 'success' : 'info');
    };
    const revoke = async () => {
        const ok = await ui.confirm({ title: 'Revoke this link?', body: 'People who have it can no longer preview or import. Copies already imported stay with their owners.', confirmLabel: 'Revoke', danger: true });
        if (!ok) return;
        try { await API.delete(`/shares/${link.token}/`); ui.toast('Link revoked.', 'success'); onClose(); }
        catch (e) { ui.toast(e.message, 'error'); }
    };
    const toGroup = async () => {
        setBusy(true);
        try {
            await API.post(`/groups/${group}/shares/`, { kind, id });
            const name = (groups.find(g => g.id === group) || {}).name;
            ui.toast(`Shared with ${name || 'the group'}.`, 'success');
        } catch (e) { ui.toast(e.message, 'error'); }
        finally { setBusy(false); }
    };

    return (
        <Modal title={`Share ${kind === 'deck' ? 'deck' : 'quiz'}`} onClose={onClose} width="max-w-lg">
            <p className="text-sm text-ink-muted mb-5">Anyone with the link can preview <span className="text-ink font-medium">{title}</span> and import a copy into their own course. Your answers, scores and review history stay private.</p>
            {error ? <p role="alert" className="px-4 py-3 rounded-xl bg-rose/10 border border-rose/20 text-rose text-sm">{error}</p> : !link ? (
                <div className="h-12 rounded-xl bg-white/5 animate-pulse" aria-busy="true" aria-label="Creating link" />
            ) : (
                <div className="space-y-5 fade-in">
                    <div>
                        <label htmlFor="share-link" className={LABEL}>Share link</label>
                        <div className="flex gap-2">
                            <input id="share-link" readOnly value={shareUrl(link.token)} onFocus={e => e.target.select()} className={FIELD + ' font-mono text-xs'} />
                            <button type="button" onClick={copy} className={btn('primary') + ' shrink-0'}><i className="bi bi-clipboard" aria-hidden="true" />Copy</button>
                        </div>
                        <p className="text-xs text-ink-muted mt-2">{plural(link.import_count, 'import')} · created {fmtDate(link.created_at)}{link.expires_at ? ` · expires ${fmtDate(link.expires_at)}` : ''}</p>
                    </div>
                    <div className="border-t border-white/10 pt-5">
                        <p className={LABEL}>Study group</p>
                        {groups.length ? (
                            <div className="flex gap-2">
                                <label htmlFor="share-group" className="sr-only">Study group</label>
                                <select id="share-group" value={group} onChange={e => setGroup(e.target.value)} className={FIELD}>
                                    {groups.map(g => <option key={g.id} value={g.id}>{g.name}</option>)}
                                </select>
                                <button type="button" onClick={toGroup} disabled={busy} className={btn('ghost') + ' shrink-0'}><i className="bi bi-people" aria-hidden="true" />Post</button>
                            </div>
                        ) : <p className="text-sm text-ink-muted">Post it to a <a href="#/groups" onClick={onClose} className="text-accent hover:underline">study group</a> so classmates find it there.</p>}
                    </div>
                    <div className="flex justify-between items-center gap-3 border-t border-white/10 pt-5">
                        <button type="button" onClick={revoke} className={btn('danger', 'sm')}><i className="bi bi-slash-circle" aria-hidden="true" />Revoke link</button>
                        <button type="button" onClick={onClose} className={btn('ghost', 'sm')}>Done</button>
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
            .catch((e) => { if (alive) setError(e.message || 'This share link is no longer available.'); });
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
                <h1 className="font-display text-2xl font-semibold mb-2">Link unavailable</h1>
                <p className="text-ink-muted text-sm">{error} Ask whoever sent it for a new one.</p>
                <a href="#/" className={btn('ghost') + ' mt-6'}>{user ? 'Dashboard' : 'StudyMate home'}</a>
            </div>
        );
    }
    if (!data) return <div className="max-w-2xl mx-auto glass rounded-3xl p-8 space-y-4 animate-pulse" aria-busy="true" aria-label="Loading the shared item">{[0, 1, 2].map(i => <div key={i} className="h-5 rounded bg-white/5" />)}</div>;

    const [one, many] = ITEM_WORD[data.kind] || ['item', 'items'];
    return (
        <article className="max-w-2xl mx-auto space-y-5 page-enter">
            <header>
                <p className={EYEBROW}><i className={`bi ${KIND_ICON[data.kind]} mr-1.5`} aria-hidden="true" />Shared {data.kind_display.toLowerCase()}</p>
                <h1 className={H1}>{data.title}</h1>
                <p className="text-ink-muted mt-2">{data.is_owner ? 'You shared this' : `${data.owner_name} shared this`} · {plural(data.item_count, one, many)}{data.import_count ? ` · imported ${plural(data.import_count, 'time')}` : ''}</p>
            </header>
            <div className="glass rounded-3xl p-5 md:p-6 space-y-5">
                {data.description && <p className="text-sm text-ink-muted">{data.description}</p>}
                {data.topics.length > 0 && (
                    <div className="flex flex-wrap gap-2" aria-label="Topics">
                        {data.topics.map(t => <span key={t} className="px-2.5 py-1 rounded-full text-xs bg-violet/10 text-violet border border-violet/20">{t}</span>)}
                    </div>
                )}
                {data.sample.length > 0 && (
                    <div>
                        <p className={LABEL}>A first look</p>
                        <ol className="space-y-2">
                            {data.sample.map((s, i) => (
                                <li key={i} className="flex gap-3 text-sm rounded-xl bg-white/5 border border-white/10 px-4 py-3">
                                    <span className="font-mono text-xs text-accent pt-0.5">{String(i + 1).padStart(2, '0')}</span><span className="min-w-0 break-words">{s}</span>
                                </li>
                            ))}
                        </ol>
                        <p className="text-xs text-ink-muted mt-2"><i className="bi bi-lock mr-1" aria-hidden="true" />Answers are hidden until you import.</p>
                    </div>
                )}
                <div className="border-t border-white/10 pt-5">
                    {user ? (
                        <ImportControls token={token} kind={data.kind} />
                    ) : (
                        <div className="flex flex-col sm:flex-row sm:items-center gap-3">
                            <p className="text-sm text-ink-muted flex-1">Sign in to import a copy into one of your courses{data.kind === 'deck' ? ' with its own review schedule' : ''}.</p>
                            <div className="flex gap-2">
                                <button type="button" onClick={() => signIn('#/login')} className={btn('primary')}><i className="bi bi-box-arrow-in-right" aria-hidden="true" />Sign in to import</button>
                                <button type="button" onClick={() => signIn('#/register')} className={btn('ghost')}>Create account</button>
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
