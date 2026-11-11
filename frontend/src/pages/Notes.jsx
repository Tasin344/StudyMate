import React, { useState, useEffect } from 'react';
import { EmptyState, ICON_BTN_DANGER, LoadingSkeleton, btn, plural, ui } from '../components/ui';
import { API, getAll } from '../lib/api';

// ─── Notes ─────────────────────────────────────────────────────────────────────
export function NoteEditorPage({ noteId }) {
    const isNew = !noteId || noteId === 'new';
    const [courses, setCourses] = useState([]);
    const [note, setNote] = useState({ title: '', body: '', course: '' });
    const [loading, setLoading] = useState(true);
    const [saving, setSaving] = useState(false);
    const [dirty, setDirty] = useState(false);

    useEffect(() => {
        let alive = true;
        Promise.all([getAll('/courses/').catch(() => []), isNew ? Promise.resolve(null) : API.get('/notes/' + noteId + '/').catch(() => null)]).then(([c, n]) => {
            if (!alive) return;
            setCourses(c);
            if (n) setNote({ title: n.title || '', body: n.body || '', course: n.course });
            else if (isNew) setNote(prev => ({ ...prev, course: c[0] ? c[0].id : '' }));
            else setNote(null);
            setLoading(false);
        });
        return () => { alive = false; };
    }, [noteId]);

    const set = (k, v) => { setNote(n => ({ ...n, [k]: v })); setDirty(true); };

    const save = async (e) => {
        if (e) e.preventDefault();
        if (!note.title.trim()) { ui.toast('Give the note a title.', 'error'); return; }
        setSaving(true);
        try {
            const body = { title: note.title.trim(), body: note.body, course: note.course, kind: 'note' };
            const saved = isNew ? await API.post('/notes/', body) : await API.patch('/notes/' + noteId + '/', body);
            setDirty(false);
            ui.toast('Note saved.', 'success');
            if (isNew && saved) window.location.hash = '#/notes/' + saved.id;
        } catch (err) { ui.toast(err.message, 'error'); }
        finally { setSaving(false); }
    };

    const remove = async () => {
        const ok = await ui.confirm({ title: 'Delete this note?', body: 'This cannot be undone.', confirmLabel: 'Delete', danger: true });
        if (!ok) return;
        try { await API.delete('/notes/' + noteId + '/'); ui.toast('Note deleted.', 'success'); window.location.hash = '#/planner'; }
        catch (err) { ui.toast(err.message, 'error'); }
    };

    useEffect(() => {
        const onKey = (e) => { if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 's') { e.preventDefault(); save(); } };
        window.addEventListener('keydown', onKey);
        return () => window.removeEventListener('keydown', onKey);
    });

    if (loading) return <LoadingSkeleton />;
    if (!note) return <EmptyState icon="bi-journal-x" title="Note not found" desc="It may have been deleted." action={<a href="#/planner" className={btn('primary')}>Back to planner</a>} />;
    if (!courses.length) return <EmptyState icon="bi-journal-plus" title="Create a course first" desc="Notes are filed under a course." action={<a href="#/courses" className={btn('primary')}>Create a course</a>} />;

    const words = note.body.trim() ? note.body.trim().split(/\s+/).length : 0;
    return (
        <form onSubmit={save} className="max-w-3xl mx-auto space-y-5">
            <div className="flex items-center justify-between gap-3">
                <a href="#/planner" className="text-sm text-ink-muted hover:text-ink inline-flex items-center gap-2"><i className="bi bi-arrow-left" />Planner</a>
                <div className="flex items-center gap-2">
                    <span className="text-xs text-ink-muted hidden sm:inline">{dirty ? 'Unsaved changes' : (isNew ? '' : 'Saved')}</span>
                    {!isNew && <button type="button" onClick={remove} aria-label="Delete note" className={ICON_BTN_DANGER}><i className="bi bi-trash3" /></button>}
                    <button type="submit" disabled={saving} className={btn('primary')}>{saving ? 'Saving…' : 'Save'}</button>
                </div>
            </div>
            <div className="glass rounded-3xl p-6 md:p-8 space-y-4">
                <div className="flex flex-wrap items-center gap-3">
                    <label htmlFor="note-course" className="sr-only">Course</label>
                    <select id="note-course" value={note.course} onChange={e => set('course', e.target.value)}
                            className="px-3 py-1.5 rounded-full bg-accent/10 border border-accent/30 text-accent text-xs font-mono focus:outline-none">
                        {courses.map(c => <option key={c.id} value={c.id}>{c.code}</option>)}
                    </select>
                    <span className="text-xs text-ink-muted">{plural(words, 'word')}</span>
                </div>
                <input value={note.title} onChange={e => set('title', e.target.value)} placeholder="Untitled note" aria-label="Note title" autoFocus={isNew}
                       className="w-full bg-transparent font-display text-3xl md:text-4xl font-semibold tracking-tight placeholder-ink-muted/40 focus:outline-none" />
                <textarea value={note.body} onChange={e => set('body', e.target.value)} placeholder="Start writing…  (Ctrl+S saves)" aria-label="Note body"
                          className="w-full min-h-[50vh] bg-transparent text-ink leading-relaxed resize-y placeholder-ink-muted/40 focus:outline-none" />
            </div>
        </form>
    );
}
