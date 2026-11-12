import React, { useState, useEffect, useRef } from 'react';
import { EmptyState, ICON_BTN_DANGER, LoadingSkeleton, Markdown, Tabs, btn, ui } from '../components/ui';
import { API, getAll } from '../lib/api';
import { locale, t } from '../lib/i18n';

// ─── Notes ─────────────────────────────────────────────────────────────────────
const DRAFT_PREFIX = 'studymate_note_draft:';
const AUTOSAVE_MS = 800;

export const draftKey = (noteId) => DRAFT_PREFIX + (noteId || 'new');

export function readDraft(noteId) {
    try {
        const d = JSON.parse(localStorage.getItem(draftKey(noteId)) || 'null');
        return d && typeof d === 'object' && typeof d.savedAt === 'number' ? d : null;
    } catch (e) { return null; }
}
const writeDraft = (noteId, note) => {
    try { localStorage.setItem(draftKey(noteId), JSON.stringify({ title: note.title, body: note.body, course: note.course, savedAt: Date.now() })); return true; }
    catch (e) { return false; }
};
const clearDraft = (noteId) => { try { localStorage.removeItem(draftKey(noteId)); } catch (e) { /* storage disabled */ } };
const sameContent = (a, b) => a.title === b.title && a.body === b.body && String(a.course || '') === String(b.course || '');

// A local draft wins when it is newer than the server copy and differs from it.
export function pickDraft(draft, server) {
    if (!draft) return null;
    if (!server) return (draft.title || draft.body) ? draft : null;
    const serverTime = Date.parse(server.updated_at || '') || 0;
    return draft.savedAt > serverTime && !sameContent(draft, server) ? draft : null;
}

// Unsaved-changes guard for in-app navigation.  The router re-renders on
// ``hashchange`` and React flushes that render before later listeners run,
// so a listener added by the mounted editor would fire too late.  This one is
// added when the module loads - before the router's own listener - and can
// therefore veto the change: it puts the editor's hash back and asks first.
let guard = null; // { here, isDirty(), release() } of the open editor
window.addEventListener('hashchange', (e) => {
    const g = guard;
    const target = window.location.hash;
    if (!g || !g.isDirty() || target === g.here) return;
    e.stopImmediatePropagation();
    window.location.hash = g.here;
    ui.confirm({
        title: t('notes.leaveWithoutSaving'),
        body: t('notes.yourChangesAreNotSaved'),
        confirmLabel: t('common.leave'), danger: true,
    }).then((leave) => { if (leave && guard === g) { g.release(); window.location.hash = target; } });
});

export const countWords = (text) => (text.trim() ? text.trim().split(/\s+/).length : 0);

export function NoteEditorPage({ noteId }) {
    const isNew = !noteId || noteId === 'new';
    const [courses, setCourses] = useState([]);
    const [note, setNote] = useState({ title: '', body: '', course: '' });
    const [server, setServer] = useState(null); // last saved copy
    const [restored, setRestored] = useState(null); // savedAt of a restored draft
    const [loading, setLoading] = useState(true);
    const [saving, setSaving] = useState(false);
    const [dirty, setDirty] = useState(false);
    const [draftSaved, setDraftSaved] = useState(false);
    const [mode, setMode] = useState('write');
    const dirtyRef = useRef(false);
    const markDirty = (v) => { dirtyRef.current = v; setDirty(v); };

    useEffect(() => {
        let alive = true;
        Promise.all([getAll('/courses/').catch(() => []), isNew ? Promise.resolve(null) : API.get('/notes/' + noteId + '/').catch(() => null)]).then(([c, n]) => {
            if (!alive) return;
            setCourses(c);
            if (!isNew && !n) { setNote(null); setLoading(false); return; }
            const saved = n ? { title: n.title || '', body: n.body || '', course: n.course, updated_at: n.updated_at } : null;
            const draft = pickDraft(readDraft(noteId), saved);
            setServer(saved);
            if (draft) {
                setNote({ title: draft.title || '', body: draft.body || '', course: draft.course || (saved ? saved.course : (c[0] ? c[0].id : '')) });
                setRestored(draft.savedAt);
                markDirty(true);
            } else {
                if (!isNew) clearDraft(noteId);
                setNote(saved ? { title: saved.title, body: saved.body, course: saved.course } : { title: '', body: '', course: c[0] ? c[0].id : '' });
            }
            setLoading(false);
        });
        return () => { alive = false; };
    }, [noteId]);

    // Autosave a local draft shortly after typing stops.
    useEffect(() => {
        if (!dirty || !note) return undefined;
        setDraftSaved(false);
        const t = setTimeout(() => setDraftSaved(writeDraft(noteId, note)), AUTOSAVE_MS);
        return () => clearTimeout(t);
    }, [note, dirty]);

    // Unsaved-changes guard (see ``guard`` above); closing or reloading the
    // tab gets the browser's own prompt.
    useEffect(() => {
        const g = {
            here: window.location.hash,
            isDirty: () => dirtyRef.current,
            release: () => { dirtyRef.current = false; },
        };
        guard = g;
        const onUnload = (e) => { if (dirtyRef.current) { e.preventDefault(); e.returnValue = ''; } };
        window.addEventListener('beforeunload', onUnload);
        return () => { if (guard === g) guard = null; window.removeEventListener('beforeunload', onUnload); };
    }, []);

    const set = (k, v) => { setNote(n => ({ ...n, [k]: v })); markDirty(true); };

    const save = async (e) => {
        if (e) e.preventDefault();
        if (!note || saving) return;
        if (!note.title.trim()) { ui.toast(t('notes.giveTheNoteATitle'), 'error'); return; }
        setSaving(true);
        try {
            const body = { title: note.title.trim(), body: note.body, course: note.course, kind: 'note' };
            const saved = isNew ? await API.post('/notes/', body) : await API.patch('/notes/' + noteId + '/', body);
            if (!saved) return;
            clearDraft(noteId);
            markDirty(false);
            setRestored(null);
            setServer({ title: saved.title, body: saved.body, course: saved.course, updated_at: saved.updated_at });
            ui.toast(t('notes.noteSaved'), 'success');
            if (isNew) window.location.hash = '#/notes/' + saved.id;
        } catch (err) { ui.toast(err.message, 'error'); }
        finally { setSaving(false); }
    };

    const discardDraft = () => {
        clearDraft(noteId);
        setRestored(null);
        markDirty(false);
        setNote(server ? { title: server.title, body: server.body, course: server.course } : { title: '', body: '', course: courses[0] ? courses[0].id : '' });
        ui.toast(t('notes.draftDiscarded'), 'info');
    };

    const remove = async () => {
        const ok = await ui.confirm({ title: t('common.deleteThisNote'), body: t('notes.thisCannotBeUndone'), confirmLabel: t('common.delete'), danger: true });
        if (!ok) return;
        try {
            await API.delete('/notes/' + noteId + '/');
            clearDraft(noteId);
            markDirty(false);
            ui.toast(t('notes.noteDeleted'), 'success');
            window.location.hash = '#/planner';
        } catch (err) { ui.toast(err.message, 'error'); }
    };

    useEffect(() => {
        const onKey = (e) => { if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 's') { e.preventDefault(); save(); } };
        window.addEventListener('keydown', onKey);
        return () => window.removeEventListener('keydown', onKey);
    });

    if (loading) return <LoadingSkeleton />;
    if (!note) return <EmptyState icon="bi-journal-x" title={t('notes.noteNotFound')} desc={t('common.itMayHaveBeenDeleted')} action={<a href="#/planner" className={btn('primary')}>{t('notes.backToPlanner')}</a>} />;
    if (!courses.length) return <EmptyState icon="bi-journal-plus" title={t('common.createACourseFirst')} desc={t('notes.notesAreFiledUnderA')} action={<a href="#/courses" className={btn('primary')}>{t('common.createACourse')}</a>} />;

    const words = countWords(note.body);
    const status = dirty ? (draftSaved ? t('notes.unsavedDraftKeptOnThis') : t('notes.unsavedChanges')) : (isNew ? '' : t('common.saved'));
    return (
        <div className="max-w-3xl mx-auto space-y-5 page-enter">
            <h1 className="sr-only">{isNew ? t('common.newNote') : t('notes.editNoteTitle', { title: note.title || t('notes.untitled') })}</h1>
            <div className="flex items-center justify-between gap-3">
                <a href="#/planner" className="text-sm text-ink-muted hover:text-ink inline-flex items-center gap-2"><i className="bi bi-arrow-left" />{t('common.planner')}</a>
                <div className="flex items-center gap-2">
                    <span className="text-xs text-ink-muted hidden sm:inline" aria-live="polite">{status}</span>
                    {!isNew && <button type="button" onClick={remove} aria-label={t('notes.deleteNote')} className={ICON_BTN_DANGER}><i className="bi bi-trash3" /></button>}
                    <button type="button" onClick={save} disabled={saving} className={btn('primary')}>{saving ? t('common.saving') : t('common.save')}</button>
                </div>
            </div>
            {restored && (
                <div className="flex flex-wrap items-center gap-3 px-4 py-3 rounded-2xl bg-accent/10 border border-accent/20 text-sm fade-in" role="status">
                    <i className="bi bi-clock-history text-accent" aria-hidden="true" />
                    <span className="flex-1 min-w-0">{t('notes.restoredAnUnsavedDraftFrom', { value: new Date(restored).toLocaleString(locale(), { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' }) })}</span>
                    <button type="button" onClick={discardDraft} className={btn('subtle', 'sm')}>{t('notes.discardDraft')}</button>
                </div>
            )}
            <div className="glass rounded-3xl p-6 md:p-8 space-y-4">
                <div className="flex flex-wrap items-center gap-3">
                    <label htmlFor="note-course" className="sr-only">{t('common.course')}</label>
                    <select id="note-course" value={note.course} onChange={e => set('course', e.target.value)}
                            className="px-3 py-1.5 rounded-full bg-accent/10 border border-accent/30 text-accent text-xs font-mono focus:outline-none">
                        {courses.map(c => <option key={c.id} value={c.id}>{c.code}</option>)}
                    </select>
                    <span className="text-xs text-ink-muted">{t('notes.nWords', { count: words })}{words >= 200 ? ' · ' + t('notes.minRead', { count: Math.round(words / 200) }) : ''}</span>
                    <span className="ml-auto"><Tabs label={t('notes.editorMode')} value={mode} onChange={setMode} tabs={[{ id: 'write', label: t('notes.write'), icon: 'bi-pencil' }, { id: 'preview', label: t('notes.preview'), icon: 'bi-eye' }]} /></span>
                </div>
                <input value={note.title} onChange={e => set('title', e.target.value)} placeholder={t('notes.untitledNote')} aria-label={t('notes.noteTitle')} autoFocus={isNew} maxLength={200}
                       className="w-full bg-transparent font-display text-3xl md:text-4xl font-semibold tracking-tight placeholder-ink-muted/40 focus:outline-none" />
                {mode === 'write' ? (
                    <textarea value={note.body} onChange={e => set('body', e.target.value)} placeholder={t('notes.startWritingMarkdownWorksHeadings')} aria-label={t('notes.noteBody')}
                              className="w-full min-h-[50vh] bg-transparent text-ink leading-relaxed resize-y placeholder-ink-muted/40 focus:outline-none" />
                ) : (
                    <div className="min-h-[50vh] fade-in" aria-label={t('notes.notePreview')}>
                        {note.body.trim() ? <Markdown text={note.body} /> : <p className="text-ink-muted text-sm">{t('notes.nothingToPreviewYet')}</p>}
                    </div>
                )}
            </div>
        </div>
    );
}
