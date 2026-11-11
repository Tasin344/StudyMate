import React, { useState, useEffect } from 'react';
import { DueChip, EYEBROW, FIELD, H1, ICON_BTN, ICON_BTN_DANGER, KIND_ICON, LABEL, LoadingSkeleton, Modal, ProgressRing, btn, cap, fmtDate, plural, ui } from '../components/ui';
import { API, getAll } from '../lib/api';

// ─── Planner ───────────────────────────────────────────────────────────────────
export const BOARD_COLUMNS = [
    { id: 'todo', label: 'To do', icon: 'bi-circle' },
    { id: 'in_progress', label: 'In progress', icon: 'bi-circle-half' },
    { id: 'done', label: 'Done', icon: 'bi-check-circle-fill' },
];

export const columnOf = (a) => (a.status === 'todo' ? 'todo' : a.status === 'in_progress' ? 'in_progress' : 'done');

export const STATUS_FOR_COLUMN = { todo: 'todo', in_progress: 'in_progress', done: 'submitted' };

export const TODO_KEY = 'studymate_todos';

export function loadTodos() {
    try {
        const raw = JSON.parse(localStorage.getItem(TODO_KEY) || '[]');
        // Older builds mirrored assignments into this list; assignments now
        // live on the board directly, so drop those copies.
        return Array.isArray(raw) ? raw.filter(t => !t.assignmentId) : [];
    } catch (e) { return []; }
}

export function PlannerPage() {
    const [deadlines, setDeadlines] = useState([]);
    const [assignments, setAssignments] = useState([]);
    const [notes, setNotes] = useState([]);
    const [courses, setCourses] = useState([]);
    const [loading, setLoading] = useState(true);
    const [modal, setModal] = useState(null);
    const [todos, setTodos] = useState(loadTodos);
    const [newTodo, setNewTodo] = useState('');
    const [editing, setEditing] = useState(null); // { key, text }
    const [dragOver, setDragOver] = useState(null);

    const saveTodos = (next) => {
        setTodos(next);
        try { localStorage.setItem(TODO_KEY, JSON.stringify(next)); } catch (e) { /* storage full or disabled */ }
    };

    useEffect(() => {
        saveTodos(loadTodos());
        let alive = true;
        Promise.all([
            getAll('/deadlines/').catch(() => []),
            getAll('/assignments/').catch(() => []),
            getAll('/notes/').catch(() => []),
            getAll('/courses/').catch(() => []),
        ]).then(([d, a, n, c]) => {
            if (!alive) return;
            setDeadlines(d); setAssignments(a); setNotes(n); setCourses(c); setLoading(false);
        });
        return () => { alive = false; };
    }, []);

    const codeOf = Object.fromEntries(courses.map(c => [c.id, c.code]));
    const items = [
        ...assignments.map(a => ({ kind: 'assignment', key: 'a:' + a.id, id: a.id, title: a.title, col: columnOf(a), due: a.due_at, course: codeOf[a.course], graded: a.status === 'graded' })),
        ...todos.map(t => ({ kind: 'todo', key: 't:' + t.id, id: t.id, title: t.text, col: t.status || 'todo' })),
    ];

    const moveItem = async (item, col) => {
        if (!item || item.col === col) return;
        if (item.kind === 'todo') { saveTodos(todos.map(t => (t.id === item.id ? { ...t, status: col } : t))); return; }
        const before = assignments;
        const status = STATUS_FOR_COLUMN[col];
        setAssignments(prev => prev.map(a => (a.id === item.id ? { ...a, status } : a)));
        try { await API.patch(`/assignments/${item.id}/`, { status }); }
        catch (e) { setAssignments(before); ui.toast(e.message, 'error'); }
    };

    const removeItem = async (item) => {
        if (item.kind === 'todo') { saveTodos(todos.filter(t => t.id !== item.id)); return; }
        const ok = await ui.confirm({ title: 'Delete this assignment?', body: `"${item.title}" will be removed from your plan.`, confirmLabel: 'Delete', danger: true });
        if (!ok) return;
        try { await API.delete(`/assignments/${item.id}/`); setAssignments(prev => prev.filter(a => a.id !== item.id)); ui.toast('Assignment deleted.', 'success'); }
        catch (e) { ui.toast(e.message, 'error'); }
    };

    const saveEdit = async () => {
        if (!editing) return;
        const { key, text } = editing;
        setEditing(null);
        const title = text.trim();
        if (!title) return;
        const [kind, id] = [key.slice(0, key.indexOf(':')), key.slice(key.indexOf(':') + 1)];
        if (kind === 't') { saveTodos(todos.map(t => (String(t.id) === id ? { ...t, text: title } : t))); return; }
        const target = kind === 'a' ? 'assignments' : 'deadlines';
        const setter = kind === 'a' ? setAssignments : setDeadlines;
        setter(prev => prev.map(x => (String(x.id) === id ? { ...x, title } : x)));
        try { await API.patch(`/${target}/${id}/`, { title }); } catch (e) { ui.toast(e.message, 'error'); }
    };

    const addTodo = (e) => {
        e.preventDefault();
        if (!newTodo.trim()) return;
        saveTodos([...todos, { id: Date.now(), text: newTodo.trim(), status: 'todo' }]);
        setNewTodo('');
    };

    const toggleDeadline = async (d) => {
        setDeadlines(prev => prev.map(x => (x.id === d.id ? { ...x, completed: !d.completed } : x)));
        try { await API.patch(`/deadlines/${d.id}/`, { completed: !d.completed }); }
        catch (e) { setDeadlines(prev => prev.map(x => (x.id === d.id ? { ...x, completed: d.completed } : x))); ui.toast(e.message, 'error'); }
    };

    const removeDeadline = async (d) => {
        const ok = await ui.confirm({ title: 'Delete this deadline?', body: `"${d.title}"`, confirmLabel: 'Delete', danger: true });
        if (!ok) return;
        try { await API.delete(`/deadlines/${d.id}/`); setDeadlines(prev => prev.filter(x => x.id !== d.id)); }
        catch (e) { ui.toast(e.message, 'error'); }
    };

    const removeNote = async (n) => {
        const ok = await ui.confirm({ title: 'Delete this note?', body: `"${n.title}"`, confirmLabel: 'Delete', danger: true });
        if (!ok) return;
        try { await API.delete(`/notes/${n.id}/`); setNotes(prev => prev.filter(x => x.id !== n.id)); }
        catch (e) { ui.toast(e.message, 'error'); }
    };

    const onDrop = (e, col) => {
        e.preventDefault();
        setDragOver(null);
        const key = e.dataTransfer.getData('text/plain');
        moveItem(items.find(i => i.key === key), col);
    };

    if (loading) return <LoadingSkeleton />;

    const sortedDeadlines = [...deadlines].sort((a, b) => (a.completed - b.completed) || (new Date(a.due_at) - new Date(b.due_at)));
    const openCount = items.filter(i => i.col !== 'done').length;
    const editInput = (cls) => (
        <input value={editing.text} autoFocus aria-label="Edit title" onChange={e => setEditing({ ...editing, text: e.target.value })}
               onBlur={saveEdit} onKeyDown={e => { if (e.key === 'Enter') saveEdit(); if (e.key === 'Escape') { e.stopPropagation(); setEditing(null); } }}
               className={'w-full px-2 py-1 rounded-lg bg-white/5 border border-accent text-ink text-sm focus:outline-none ' + (cls || '')} />
    );

    return (
        <div className="space-y-6">
            <header className="flex flex-col md:flex-row md:items-end justify-between gap-4">
                <div>
                    <p className={EYEBROW}>Planner</p>
                    <h1 className={H1}>Your plan</h1>
                    <p className="text-ink-muted mt-2">{plural(openCount, 'open task')} · {plural(deadlines.filter(d => !d.completed).length, 'upcoming deadline')}</p>
                </div>
                <div className="flex flex-wrap gap-2">
                    <button onClick={() => setModal('deadline')} className={btn('ghost')}><i className="bi bi-calendar-plus" />Deadline</button>
                    <a href="#/notes/new" className={btn('ghost')}><i className="bi bi-journal-plus" />Note</a>
                    <button onClick={() => setModal('assignment')} className={btn('primary')}><i className="bi bi-plus-lg" />Assignment</button>
                </div>
            </header>

            <div className="grid grid-cols-1 xl:grid-cols-[minmax(0,1fr)_360px] gap-6 items-start">
                <section aria-label="Task board" className="grid grid-cols-1 md:grid-cols-3 gap-4">
                    {BOARD_COLUMNS.map((col, ci) => {
                        const colItems = items.filter(i => i.col === col.id);
                        return (
                            <div key={col.id} onDragOver={e => { e.preventDefault(); setDragOver(col.id); }} onDragLeave={() => setDragOver(null)} onDrop={e => onDrop(e, col.id)}
                                 className={`rounded-3xl border p-3 min-h-[220px] transition board-col ${dragOver === col.id ? 'border-accent/50 bg-accent/5' : 'border-white/5'}`}>
                                <h2 className="flex items-center gap-2 px-2 pt-1 pb-3 text-sm font-semibold">
                                    <i className={`bi ${col.icon} ${col.id === 'done' ? 'text-emerald' : col.id === 'in_progress' ? 'text-accent' : 'text-ink-muted'}`} />
                                    {col.label}<span className="ml-auto text-xs font-normal text-ink-muted">{colItems.length}</span>
                                </h2>
                                {col.id === 'todo' && (
                                    <form onSubmit={addTodo} className="mb-2">
                                        <input value={newTodo} onChange={e => setNewTodo(e.target.value)} placeholder="+ Add a personal task"
                                               aria-label="Add a personal task" className="w-full px-3 py-2 rounded-xl bg-transparent border border-dashed border-white/15 text-sm text-ink placeholder-ink-muted/60 focus:border-accent focus:outline-none transition" />
                                    </form>
                                )}
                                <div className="space-y-2 stagger">
                                    {colItems.map((item, i) => (
                                        <article key={item.key} draggable={!editing}
                                                 onDragStart={e => { e.dataTransfer.setData('text/plain', item.key); e.dataTransfer.effectAllowed = 'move'; }}
                                                 style={{ '--i': i }} className="board-card group rounded-2xl p-3.5 cursor-grab active:cursor-grabbing">
                                            <div className="flex items-start gap-2">
                                                <div className="flex-1 min-w-0">
                                                    {editing && editing.key === item.key ? editInput() : (
                                                        <p className={`text-sm font-medium break-words ${item.col === 'done' ? 'line-through text-ink-muted' : ''}`}>{item.title}</p>
                                                    )}
                                                </div>
                                            </div>
                                            <div className="flex items-center gap-2 mt-2 flex-wrap">
                                                {item.kind === 'assignment'
                                                    ? <span className="text-[11px] font-mono text-accent">{item.course || 'Assignment'}</span>
                                                    : <span className="text-[11px] text-ink-muted"><i className="bi bi-person mr-1" />Personal</span>}
                                                {item.due && item.col !== 'done' && <DueChip iso={item.due} />}
                                                {item.graded && <span className="text-[11px] px-1.5 py-0.5 rounded-md bg-emerald/10 text-emerald">Graded</span>}
                                                <div className="hover-reveal ml-auto flex items-center -mr-1">
                                                    {ci > 0 && <button onClick={() => moveItem(item, BOARD_COLUMNS[ci - 1].id)} aria-label={`Move to ${BOARD_COLUMNS[ci - 1].label}`} className={ICON_BTN}><i className="bi bi-arrow-left-short text-lg" /></button>}
                                                    {ci < BOARD_COLUMNS.length - 1 && <button onClick={() => moveItem(item, BOARD_COLUMNS[ci + 1].id)} aria-label={`Move to ${BOARD_COLUMNS[ci + 1].label}`} className={ICON_BTN}><i className="bi bi-arrow-right-short text-lg" /></button>}
                                                    <button onClick={() => setEditing({ key: item.key, text: item.title })} aria-label="Rename" className={ICON_BTN}><i className="bi bi-pencil" /></button>
                                                    <button onClick={() => removeItem(item)} aria-label="Delete" className={ICON_BTN_DANGER}><i className="bi bi-trash3" /></button>
                                                </div>
                                            </div>
                                        </article>
                                    ))}
                                    {colItems.length === 0 && <p className="text-xs text-ink-muted/70 text-center py-6">{col.id === 'done' ? 'Finished work lands here.' : 'Drop tasks here.'}</p>}
                                </div>
                            </div>
                        );
                    })}
                </section>

                <aside className="space-y-6">
                    <section className="glass rounded-3xl p-5" aria-labelledby="deadlines-h">
                        <div className="flex items-center justify-between mb-3">
                            <h2 id="deadlines-h" className="font-display text-lg font-semibold">Deadlines</h2>
                            <button onClick={() => setModal('deadline')} aria-label="Add deadline" className={ICON_BTN}><i className="bi bi-plus-lg" /></button>
                        </div>
                        {sortedDeadlines.length === 0 ? <p className="text-sm text-ink-muted py-2">No deadlines yet.</p> : (
                            <ul className="space-y-1">
                                {sortedDeadlines.map(d => (
                                    <li key={d.id} className={`group flex items-start gap-3 p-2 rounded-xl hover:bg-white/5 transition ${d.completed ? 'opacity-60' : ''}`}>
                                        <input type="checkbox" checked={!!d.completed} onChange={() => toggleDeadline(d)} aria-label={`Mark "${d.title}" ${d.completed ? 'not done' : 'done'}`} className="mt-1 w-4 h-4 rounded shrink-0 cursor-pointer" />
                                        <div className="flex-1 min-w-0">
                                            {editing && editing.key === 'd:' + d.id ? editInput() : (
                                                <p className={`text-sm font-medium truncate ${d.completed ? 'line-through text-ink-muted' : ''}`}>{d.title}</p>
                                            )}
                                            <div className="flex items-center gap-2 mt-1 flex-wrap">
                                                <span className="text-[11px] text-ink-muted">{[cap(d.kind), codeOf[d.course]].filter(Boolean).join(' · ')}</span>
                                                {!d.completed && <DueChip iso={d.due_at} />}
                                            </div>
                                        </div>
                                        <div className="hover-reveal flex shrink-0">
                                            <button onClick={() => setEditing({ key: 'd:' + d.id, text: d.title })} aria-label="Rename deadline" className={ICON_BTN}><i className="bi bi-pencil" /></button>
                                            <button onClick={() => removeDeadline(d)} aria-label="Delete deadline" className={ICON_BTN_DANGER}><i className="bi bi-trash3" /></button>
                                        </div>
                                    </li>
                                ))}
                            </ul>
                        )}
                    </section>

                    <section className="glass rounded-3xl p-5" aria-labelledby="focus-h">
                        <h2 id="focus-h" className="font-display text-lg font-semibold mb-4">Focus timer</h2>
                        <PomodoroTimer />
                    </section>

                    <section className="glass rounded-3xl p-5" aria-labelledby="notes-h">
                        <div className="flex items-center justify-between mb-3">
                            <h2 id="notes-h" className="font-display text-lg font-semibold">Notes</h2>
                            <a href="#/notes/new" aria-label="New note" className={ICON_BTN}><i className="bi bi-plus-lg" /></a>
                        </div>
                        {notes.length === 0 ? (
                            <p className="text-sm text-ink-muted py-2">No notes yet. <a href="#/notes/new" className="text-accent hover:underline">Write your first one</a>.</p>
                        ) : (
                            <ul className="space-y-1">
                                {notes.slice(0, 8).map(n => (
                                    <li key={n.id} className="group flex items-center gap-2 rounded-xl hover:bg-white/5 transition">
                                        <a href={`#/notes/${n.id}`} className="flex-1 min-w-0 p-2">
                                            <p className="text-sm font-medium truncate">{n.title || 'Untitled'}</p>
                                            <p className="text-xs text-ink-muted truncate">{[codeOf[n.course], fmtDate(n.updated_at)].filter(Boolean).join(' · ')}</p>
                                        </a>
                                        <button onClick={() => removeNote(n)} aria-label={`Delete note ${n.title}`} className={ICON_BTN_DANGER + ' hover-reveal mr-1'}><i className="bi bi-trash3" /></button>
                                    </li>
                                ))}
                            </ul>
                        )}
                    </section>
                </aside>
            </div>

            {modal === 'deadline' && (
                <Modal title="New deadline" onClose={() => setModal(null)}>
                    <DeadlineForm courses={courses} onCancel={() => setModal(null)}
                                  onCreated={(d) => { setDeadlines(prev => [...prev, d]); setModal(null); ui.toast('Deadline added.', 'success'); }} />
                </Modal>
            )}
            {modal === 'assignment' && (
                <Modal title="New assignment" onClose={() => setModal(null)}>
                    <AssignmentForm courses={courses} onCancel={() => setModal(null)}
                                    onCreated={(a) => { setAssignments(prev => [a, ...prev]); setModal(null); ui.toast('Assignment added to To do.', 'success'); }} />
                </Modal>
            )}
        </div>
    );
}

export function PomodoroTimer() {
    const MODES = { focus: { label: 'Focus', minutes: 25, tone: 'accent' }, break: { label: 'Break', minutes: 5, tone: 'emerald' } };
    const [mode, setMode] = useState('focus');
    const total = MODES[mode].minutes * 60;
    const [secs, setSecs] = useState(total);
    const [running, setRunning] = useState(false);

    useEffect(() => {
        if (!running) return undefined;
        const iv = setInterval(() => setSecs(s => Math.max(0, s - 1)), 1000);
        return () => clearInterval(iv);
    }, [running]);

    useEffect(() => {
        if (secs > 0 || !running) return;
        setRunning(false);
        const next = mode === 'focus' ? 'break' : 'focus';
        ui.toast(mode === 'focus' ? 'Focus session done. Take a 5 minute break.' : 'Break over. Ready for another round?', 'success');
        setMode(next);
        setSecs(MODES[next].minutes * 60);
    }, [secs, running]);

    const switchMode = (m) => { setRunning(false); setMode(m); setSecs(MODES[m].minutes * 60); };
    const fmt = (s) => Math.floor(s / 60) + ':' + String(s % 60).padStart(2, '0');

    return (
        <div className="flex flex-col items-center">
            <div className="inline-flex p-1 rounded-xl bg-white/5 mb-5" role="group" aria-label="Timer mode">
                {Object.entries(MODES).map(([key, m]) => (
                    <button key={key} onClick={() => switchMode(key)} aria-pressed={mode === key}
                            className={`px-3 py-1 rounded-lg text-xs font-medium transition ${mode === key ? 'bg-accent/15 text-accent' : 'text-ink-muted hover:text-ink'}`}>
                        {m.label} {m.minutes}m
                    </button>
                ))}
            </div>
            <ProgressRing value={(1 - secs / total) * 100} size={156} stroke={10} tone={MODES[mode].tone} label={`${fmt(secs)} remaining`}>
                <div className="text-center">
                    <div className="font-display text-4xl font-semibold tabular-nums">{fmt(secs)}</div>
                    <div className="text-[11px] uppercase tracking-widest text-ink-muted mt-1">{running ? MODES[mode].label : 'Paused'}</div>
                </div>
            </ProgressRing>
            <div className="flex gap-2 mt-5">
                <button onClick={() => setRunning(r => !r)} className={btn('primary')}>
                    <i className={`bi ${running ? 'bi-pause-fill' : 'bi-play-fill'}`} />{running ? 'Pause' : 'Start'}
                </button>
                <button onClick={() => { setRunning(false); setSecs(total); }} className={btn('ghost')}><i className="bi bi-arrow-counterclockwise" />Reset</button>
            </div>
        </div>
    );
}

// ─── Planner forms ─────────────────────────────────────────────────────────────
export function DueFields({ value, onChange, required, idPrefix }) {
    const date = value ? value.split('T')[0] : '';
    const time = value && value.includes('T') ? value.split('T')[1] : '';
    return (
        <div className="grid grid-cols-2 gap-3">
            <div>
                <label className={LABEL} htmlFor={idPrefix + '-date'}>Due date</label>
                <input id={idPrefix + '-date'} type="date" value={date} required={required} className={FIELD}
                       onChange={e => onChange(e.target.value ? e.target.value + 'T' + (time || '23:59') : '')} />
            </div>
            <div>
                <label className={LABEL} htmlFor={idPrefix + '-time'}>Time</label>
                <input id={idPrefix + '-time'} type="time" value={time} disabled={!date} className={FIELD}
                       onChange={e => onChange(date + 'T' + (e.target.value || '23:59'))} />
            </div>
        </div>
    );
}

export function DeadlineForm({ courses, onCreated, onCancel }) {
    const [form, setForm] = useState({ title: '', kind: 'exam', due_at: '', notes: '', course: '' });
    const [loading, setLoading] = useState(false);
    const [error, setError] = useState('');
    const set = (k, v) => setForm(f => ({ ...f, [k]: v }));

    const submit = async (e) => {
        e.preventDefault();
        setLoading(true); setError('');
        try {
            const d = await API.post('/deadlines/', { ...form, course: form.course || null });
            if (d) onCreated(d);
        } catch (err) { setError(err.message); }
        finally { setLoading(false); }
    };

    return (
        <form onSubmit={submit} className="space-y-4">
            {error && <div className="px-4 py-3 rounded-xl bg-rose/10 border border-rose/20 text-rose text-sm" role="alert">{error}</div>}
            <div><label className={LABEL} htmlFor="dl-title">Title</label><input id="dl-title" autoFocus value={form.title} onChange={e => set('title', e.target.value)} className={FIELD} placeholder="e.g. Midterm exam" required /></div>
            <div>
                <span className={LABEL}>Type</span>
                <div className="flex flex-wrap gap-2" role="radiogroup" aria-label="Deadline type">
                    {['exam', 'quiz', 'assignment', 'project', 'other'].map(k => (
                        <button key={k} type="button" role="radio" aria-checked={form.kind === k} onClick={() => set('kind', k)}
                                className={`px-3 py-1.5 rounded-full text-xs font-medium border capitalize transition inline-flex items-center gap-1.5 ${form.kind === k ? 'bg-accent/15 border-accent/40 text-accent' : 'bg-white/5 border-white/10 text-ink-muted hover:text-ink'}`}>
                            <i className={`bi ${KIND_ICON[k]}`} />{k}
                        </button>
                    ))}
                </div>
            </div>
            <DueFields value={form.due_at} onChange={v => set('due_at', v)} required idPrefix="dl" />
            <div>
                <label className={LABEL} htmlFor="dl-course">Course</label>
                <select id="dl-course" value={form.course} onChange={e => set('course', e.target.value)} className={FIELD}>
                    <option value="">No course</option>
                    {courses.map(c => <option key={c.id} value={c.id}>{c.code} — {c.title}</option>)}
                </select>
            </div>
            <div className="flex gap-3 pt-2">
                <button type="button" onClick={onCancel} className={btn('ghost') + ' flex-1'}>Cancel</button>
                <button type="submit" disabled={loading} className={btn('primary') + ' flex-1'}>{loading ? 'Adding…' : 'Add deadline'}</button>
            </div>
        </form>
    );
}

export function AssignmentForm({ courses, onCreated, onCancel }) {
    const [form, setForm] = useState({ title: '', description: '', status: 'todo', due_at: '', course: courses[0] ? courses[0].id : '' });
    const [loading, setLoading] = useState(false);
    const [error, setError] = useState('');
    const set = (k, v) => setForm(f => ({ ...f, [k]: v }));

    const submit = async (e) => {
        e.preventDefault();
        setLoading(true); setError('');
        try {
            const a = await API.post('/assignments/', { ...form, due_at: form.due_at || null });
            if (a) onCreated(a);
        } catch (err) { setError(err.message); }
        finally { setLoading(false); }
    };

    if (!courses.length) {
        return (
            <div className="text-center py-4">
                <p className="text-ink-muted mb-4">Assignments belong to a course. Create one first.</p>
                <a href="#/courses" className={btn('primary')}>Create a course</a>
            </div>
        );
    }
    return (
        <form onSubmit={submit} className="space-y-4">
            {error && <div className="px-4 py-3 rounded-xl bg-rose/10 border border-rose/20 text-rose text-sm" role="alert">{error}</div>}
            <div><label className={LABEL} htmlFor="as-title">Title</label><input id="as-title" autoFocus value={form.title} onChange={e => set('title', e.target.value)} className={FIELD} placeholder="e.g. Lab report 3" required /></div>
            <div>
                <label className={LABEL} htmlFor="as-course">Course</label>
                <select id="as-course" value={form.course} onChange={e => set('course', e.target.value)} className={FIELD} required>
                    {courses.map(c => <option key={c.id} value={c.id}>{c.code} — {c.title}</option>)}
                </select>
            </div>
            <DueFields value={form.due_at} onChange={v => set('due_at', v)} idPrefix="as" />
            <div className="flex gap-3 pt-2">
                <button type="button" onClick={onCancel} className={btn('ghost') + ' flex-1'}>Cancel</button>
                <button type="submit" disabled={loading} className={btn('primary') + ' flex-1'}>{loading ? 'Adding…' : 'Add assignment'}</button>
            </div>
        </form>
    );
}
