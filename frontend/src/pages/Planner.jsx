import React, { useState, useEffect } from 'react';
import { DueChip, EYEBROW, FIELD, H1, ICON_BTN, ICON_BTN_DANGER, KIND_ICON, LABEL, LoadingSkeleton, MenuButton, Modal, PANEL, PanelHeader, ProgressRing, Tabs, btn, fmtDate, ui } from '../components/ui';
import { useMediaQuery } from '../lib/hooks';
import { API, getAll } from '../lib/api';
import { CalendarSyncCard } from '../planner/CalendarSync';
import { TodayStudyCard } from '../planner/ExamPrep';
import { migrateLegacyTodos, reorderColumn, tasksIn } from '../planner/tasks';
import { t, tEnum } from '../lib/i18n';

// ─── Planner ───────────────────────────────────────────────────────────────────
export const BOARD_COLUMNS = [
    { id: 'todo', get label() { return t('planner.toDo'); }, icon: 'bi-circle' },
    { id: 'in_progress', get label() { return t('common.inProgress'); }, icon: 'bi-circle-half' },
    { id: 'done', get label() { return t('common.done'); }, icon: 'bi-check-circle-fill' },
];

export const columnOf = (a) => (a.status === 'todo' ? 'todo' : a.status === 'in_progress' ? 'in_progress' : 'done');

export const STATUS_FOR_COLUMN = { todo: 'todo', in_progress: 'in_progress', done: 'submitted' };

const dueTime = (iso) => (iso ? new Date(iso).getTime() : Number.MAX_SAFE_INTEGER);
const nextPosition = (tasks, status) => tasksIn(tasks, status).reduce((m, t) => Math.max(m, t.position + 1), 0);

// ``datetime-local`` style value (local time) <-> ISO string with offset.
export const toLocalInput = (iso) => {
    if (!iso) return '';
    const d = new Date(iso);
    const p = (n) => String(n).padStart(2, '0');
    return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}`;
};
export const localInputToISO = (value) => (value ? new Date(value).toISOString() : null);

export function PlannerPage() {
    const [deadlines, setDeadlines] = useState([]);
    const [assignments, setAssignments] = useState([]);
    const [tasks, setTasks] = useState([]);
    const [notes, setNotes] = useState([]);
    const [courses, setCourses] = useState([]);
    const [loading, setLoading] = useState(true);
    const [modal, setModal] = useState(null); // 'deadline' | 'assignment' | { task }
    const [newTask, setNewTask] = useState('');
    const [editing, setEditing] = useState(null); // { key, text }
    // A card moved with Alt+arrow re-mounts in its new column (or moves within it when the
    // server's order arrives), which drops keyboard focus: keep focus on it until the user
    // focuses something else or uses the pointer.
    const refocusCard = React.useRef(null);
    useEffect(() => {
        const key = refocusCard.current;
        if (!key) return;
        const el = Array.from(document.querySelectorAll('[data-card-key]')).find(n => n.dataset.cardKey === key);
        if (!el) return;
        const active = document.activeElement;
        if (active && active !== document.body && active !== el) { refocusCard.current = null; return; }
        if (active !== el) el.focus();
    });
    useEffect(() => {
        const forget = () => { refocusCard.current = null; };
        document.addEventListener('pointerdown', forget);
        return () => document.removeEventListener('pointerdown', forget);
    }, []);
    const [dragOver, setDragOver] = useState(null); // { col, before }
    // Phones show one board column at a time (tabs); a card moved with the keyboard takes its tab along.
    const tabbed = !useMediaQuery('(min-width: 768px)');
    const [boardTab, setBoardTab] = useState('todo');

    useEffect(() => {
        let alive = true;
        // Tasks kept in this browser by older builds move to the account first.
        const loadTasks = migrateLegacyTodos()
            .then(n => { if (n && alive) ui.toast(t('planner.movedCountTasksFromThis', { count: n }), 'success'); })
            .catch(() => { if (alive) ui.toast(t('planner.couldNotMoveTheTasks'), 'error'); })
            .then(() => getAll('/tasks/'));
        Promise.all([
            getAll('/deadlines/').catch(() => []),
            getAll('/assignments/').catch(() => []),
            getAll('/notes/').catch(() => []),
            getAll('/courses/').catch(() => []),
            loadTasks.catch(() => null),
        ]).then(([d, a, n, c, loadedTasks]) => {
            if (!alive) return;
            if (loadedTasks === null) ui.toast(t('planner.couldNotLoadYourTasks'), 'error');
            setDeadlines(d); setAssignments(a); setNotes(n); setCourses(c); setTasks(loadedTasks || []); setLoading(false);
        });
        return () => { alive = false; };
    }, []);

    const codeOf = Object.fromEntries(courses.map(c => [c.id, c.code]));
    const items = [
        ...tasks.map(t => ({ kind: 'task', key: 't:' + t.id, id: t.id, title: t.title, col: t.status, due: t.due_at, course: t.course_code, position: t.position, pending: !!t.pending })),
        ...assignments.map(a => ({ kind: 'assignment', key: 'a:' + a.id, id: a.id, title: a.title, col: columnOf(a), due: a.due_at, course: codeOf[a.course], graded: a.status === 'graded' })),
    ];
    // Personal tasks keep their manual order; assignments follow by due date.
    const columnItems = (col) => [
        ...items.filter(i => i.kind === 'task' && i.col === col).sort((a, b) => a.position - b.position),
        ...items.filter(i => i.kind === 'assignment' && i.col === col).sort((a, b) => dueTime(a.due) - dueTime(b.due)),
    ];

    // ── personal tasks (optimistic, rolled back on failure) ──
    const replaceTask = (id, next) => setTasks(prev => prev.map(t => (t.id === id ? next : t)));
    const restoreTasks = (originals) => setTasks(prev => {
        const byId = new Map(originals.map(t => [t.id, t]));
        const kept = prev.map(t => byId.get(t.id) || t);
        return kept.concat(originals.filter(t => !prev.some(p => p.id === t.id)));
    });

    const addTask = async (e) => {
        e.preventDefault();
        const title = newTask.trim().replace(/\s+/g, ' ').slice(0, 200);
        if (!title) return;
        const tempId = 'tmp-' + Date.now();
        setTasks(prev => [...prev, { id: tempId, title, status: 'todo', position: nextPosition(prev, 'todo'), due_at: null, course: null, pending: true }]);
        setNewTask('');
        try {
            const saved = await API.post('/tasks/', { title });
            if (saved) replaceTask(tempId, saved); else setTasks(prev => prev.filter(t => t.id !== tempId));
        } catch (err) {
            setTasks(prev => prev.filter(t => t.id !== tempId));
            setNewTask(title);
            ui.toast(err.message, 'error');
        }
    };

    // Quick successive changes of one task (Alt+arrow twice) reach the server in order,
    // and only the newest one applies its answer, so an older response never pulls the card back.
    const patchSeq = React.useRef({});
    const patchQueue = React.useRef({});
    const patchTask = async (id, changes, local = {}) => {
        const original = tasks.find(t => t.id === id);
        if (!original || original.pending) return false;
        const seq = (patchSeq.current[id] || 0) + 1;
        patchSeq.current[id] = seq;
        const latest = () => patchSeq.current[id] === seq;
        replaceTask(id, { ...original, ...changes, ...local });
        const request = (patchQueue.current[id] || Promise.resolve()).catch(() => {}).then(() => API.patch(`/tasks/${id}/`, changes));
        patchQueue.current[id] = request;
        try {
            const saved = await request;
            if (saved && latest()) replaceTask(id, saved);
            return true;
        } catch (err) {
            if (latest()) restoreTasks([original]);
            ui.toast(err.message, 'error');
            return false;
        }
    };

    const dropTask = async (id, col, beforeId) => {
        const saved = tasks.filter(t => !t.pending);
        const task = saved.find(t => t.id === id);
        if (!task) return;
        const order = reorderColumn(saved, task, col, beforeId);
        const originals = saved.filter(t => order.some(o => o.id === t.id));
        if (order.every(o => { const t = originals.find(x => x.id === o.id); return t.status === o.status && t.position === o.position; })) return;
        setTasks(prev => prev.map(t => { const o = order.find(x => x.id === t.id); return o ? { ...t, status: o.status, position: o.position } : t; }));
        try {
            const res = await API.post('/tasks/reorder/', { items: order });
            if (res && res.results) setTasks(prev => [...res.results, ...prev.filter(t => t.pending)]);
        } catch (err) { restoreTasks(originals); ui.toast(err.message, 'error'); }
    };

    const deleteTask = async (id) => {
        const original = tasks.find(t => t.id === id);
        if (!original || original.pending) return;
        setTasks(prev => prev.filter(t => t.id !== id));
        try { await API.delete(`/tasks/${id}/`); ui.toast(t('planner.taskDeleted'), 'success'); }
        catch (err) { restoreTasks([original]); ui.toast(err.message, 'error'); }
    };

    // ── board items (tasks + assignments) ──
    const moveItem = async (item, col) => {
        if (!item || item.col === col || item.pending) return;
        if (item.kind === 'task') { await patchTask(item.id, { status: col }, { position: nextPosition(tasks, col) }); return; }
        const before = assignments.find(a => a.id === item.id);
        const status = STATUS_FOR_COLUMN[col];
        setAssignments(prev => prev.map(a => (a.id === item.id ? { ...a, status } : a)));
        try { await API.patch(`/assignments/${item.id}/`, { status }); }
        catch (e) { setAssignments(prev => prev.map(a => (a.id === item.id ? before : a))); ui.toast(e.message, 'error'); }
    };

    const removeItem = async (item) => {
        if (item.kind === 'task') { deleteTask(item.id); return; }
        const ok = await ui.confirm({ title: t('planner.deleteThisAssignment'), body: t('planner.titleWillBeRemovedFrom', { title: item.title }), confirmLabel: t('common.delete'), danger: true });
        if (!ok) return;
        try { await API.delete(`/assignments/${item.id}/`); setAssignments(prev => prev.filter(a => a.id !== item.id)); ui.toast(t('planner.assignmentDeleted'), 'success'); }
        catch (e) { ui.toast(e.message, 'error'); }
    };

    const saveEdit = async () => {
        if (!editing) return;
        const { key, text } = editing;
        setEditing(null);
        const title = text.trim();
        if (!title) return;
        const [kind, id] = [key.slice(0, key.indexOf(':')), key.slice(key.indexOf(':') + 1)];
        const target = kind === 'a' ? 'assignments' : 'deadlines';
        const setter = kind === 'a' ? setAssignments : setDeadlines;
        const list = kind === 'a' ? assignments : deadlines;
        const before = list.find(x => String(x.id) === id);
        setter(prev => prev.map(x => (String(x.id) === id ? { ...x, title } : x)));
        try { await API.patch(`/${target}/${id}/`, { title }); }
        catch (e) { setter(prev => prev.map(x => (String(x.id) === id ? before : x))); ui.toast(e.message, 'error'); }
    };

    const onCardKey = (e, item, colIndex) => {
        if (!e.altKey || editing) return;
        if (e.key.startsWith('Arrow')) refocusCard.current = item.key;
        const target = e.key === 'ArrowLeft' && colIndex > 0 ? BOARD_COLUMNS[colIndex - 1].id
            : e.key === 'ArrowRight' && colIndex < BOARD_COLUMNS.length - 1 ? BOARD_COLUMNS[colIndex + 1].id : null;
        if (target) { e.preventDefault(); if (tabbed) setBoardTab(target); moveItem(item, target); }
        else if (item.kind === 'task' && (e.key === 'ArrowUp' || e.key === 'ArrowDown')) {
            e.preventDefault();
            const col = tasksIn(tasks.filter(t => !t.pending), item.col);
            const idx = col.findIndex(t => t.id === item.id);
            if (e.key === 'ArrowUp' && idx > 0) dropTask(item.id, item.col, col[idx - 1].id);
            if (e.key === 'ArrowDown' && idx < col.length - 1) dropTask(item.id, item.col, col[idx + 2] ? col[idx + 2].id : null);
        }
    };

    const onDrop = (e, col) => {
        e.preventDefault();
        const before = dragOver && dragOver.col === col ? dragOver.before : null;
        setDragOver(null);
        const item = items.find(i => i.key === e.dataTransfer.getData('text/plain'));
        if (!item || item.pending) return;
        if (item.kind === 'task') dropTask(item.id, col, before && before !== item.id ? before : null);
        else moveItem(item, col);
    };

    const toggleDeadline = async (d) => {
        setDeadlines(prev => prev.map(x => (x.id === d.id ? { ...x, completed: !d.completed } : x)));
        try { await API.patch(`/deadlines/${d.id}/`, { completed: !d.completed }); }
        catch (e) { setDeadlines(prev => prev.map(x => (x.id === d.id ? { ...x, completed: d.completed } : x))); ui.toast(e.message, 'error'); }
    };

    const removeDeadline = async (d) => {
        const ok = await ui.confirm({ title: t('planner.deleteThisDeadline'), body: `"${d.title}"`, confirmLabel: t('common.delete'), danger: true });
        if (!ok) return;
        try { await API.delete(`/deadlines/${d.id}/`); setDeadlines(prev => prev.filter(x => x.id !== d.id)); }
        catch (e) { ui.toast(e.message, 'error'); }
    };

    const removeNote = async (n) => {
        const ok = await ui.confirm({ title: t('common.deleteThisNote'), body: `"${n.title}"`, confirmLabel: t('common.delete'), danger: true });
        if (!ok) return;
        try { await API.delete(`/notes/${n.id}/`); setNotes(prev => prev.filter(x => x.id !== n.id)); }
        catch (e) { ui.toast(e.message, 'error'); }
    };

    if (loading) return <LoadingSkeleton />;

    const sortedDeadlines = [...deadlines].sort((a, b) => (a.completed - b.completed) || (new Date(a.due_at) - new Date(b.due_at)));
    const openCount = items.filter(i => i.col !== 'done').length;
    const editInput = (cls) => (
        <input value={editing.text} autoFocus aria-label={t('planner.editTitle')} onChange={e => setEditing({ ...editing, text: e.target.value })}
               onBlur={saveEdit} onKeyDown={e => { if (e.key === 'Enter') saveEdit(); if (e.key === 'Escape') { e.stopPropagation(); setEditing(null); } }}
               className={'w-full px-2 py-1 rounded-lg bg-white/5 border border-accent text-ink text-sm focus:outline-none ' + (cls || '')} />
    );
    const editingTask = modal && modal.task ? tasks.find(t => t.id === modal.task) : null;

    const deadlinesOpen = deadlines.filter(d => !d.completed).length;
    const boardEmpty = items.length === 0;
    const tabFor = (id) => `board-tab-${id}`;
    const columnId = (id) => `board-col-${id}`;
    return (
        <div className="space-y-6">
            <header className="flex flex-col md:flex-row md:items-end justify-between gap-4">
                <div>
                    <p className={EYEBROW}>{t('common.planner')}</p>
                    <h1 className={H1}>{t('planner.yourPlan')}</h1>
                    <p className="text-ink-muted mt-2">{t('planner.openTasks', { count: openCount })} · {t('planner.upcomingDeadlines', { count: deadlinesOpen })}</p>
                </div>
                {/* One primary action; the other additions sit in an icon-only options menu. */}
                <div className="flex items-center gap-2">
                    <button type="button" onClick={() => setModal('assignment')} className={btn('primary') + ' flex-1 sm:flex-none'}><i className="bi bi-plus-lg" aria-hidden="true" />{t('common.assignment')}</button>
                    <MenuButton label={t('planner.moreToAdd')} icon="bi-three-dots" iconOnly testId="planner-more"
                                items={[
                                    { icon: 'bi-calendar-plus', label: t('planner.addDeadline'), onSelect: () => setModal('deadline') },
                                    { icon: 'bi-journal-plus', label: t('common.newNote'), href: '#/notes/new' },
                                ]} />
                </div>
            </header>

            {/* xl: board and tools on the left, the lists on the right; narrower: board, lists, tools. */}
            <div className="grid grid-cols-1 xl:grid-cols-[minmax(0,1fr)_360px] gap-6 items-start">
                <section aria-label={t('planner.taskBoard')} aria-describedby="board-help" className="xl:col-start-1 xl:row-start-1">
                    <p id="board-help" className="sr-only">{t('planner.dragCardsBetweenColumnsOr')}</p>
                    {boardEmpty ? (
                        // Nothing to plan yet: one friendly start instead of three empty columns.
                        <div className={`${PANEL} min-h-[260px] flex flex-col items-center justify-center text-center px-6 py-10`} data-testid="planner-empty">
                            <span className="w-14 h-14 rounded-2xl bg-accent/10 text-accent flex items-center justify-center" aria-hidden="true"><i className="bi bi-kanban text-2xl" /></span>
                            <h2 className="font-display text-2xl font-semibold mt-4">{t('planner.emptyTitle')}</h2>
                            <p className="text-sm text-ink-muted mt-2 max-w-md">{t('planner.emptyDesc')}</p>
                            <form onSubmit={addTask} className="mt-6 w-full max-w-md flex flex-col sm:flex-row gap-2">
                                <input value={newTask} onChange={e => setNewTask(e.target.value)} placeholder={t('planner.addAPersonalTask')} maxLength={200}
                                       aria-label={t('planner.addAPersonalTask2')} className={FIELD + ' py-2.5 text-sm'} />
                                <button type="submit" className={btn('primary') + ' shrink-0'}><i className="bi bi-plus-lg" aria-hidden="true" />{t('planner.addTask')}</button>
                            </form>
                            <button type="button" onClick={() => setModal('assignment')} className="mt-4 text-sm font-medium text-accent hover:underline">{t('planner.orAddAssignment')}</button>
                        </div>
                    ) : <>
                    {tabbed && (
                        <div className="mb-3">
                            <Tabs stretch label={t('planner.taskBoard')} value={boardTab} onChange={setBoardTab}
                                  tabs={BOARD_COLUMNS.map(col => ({ id: col.id, label: col.label, icon: col.icon, count: columnItems(col.id).length, tabId: tabFor(col.id), controls: columnId(col.id) }))} />
                        </div>
                    )}
                    <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
                    {BOARD_COLUMNS.map((col, ci) => {
                        const colItems = columnItems(col.id);
                        const shown = !tabbed || boardTab === col.id;
                        return (
                            <div key={col.id} id={columnId(col.id)} hidden={!shown}
                                 role={tabbed ? 'tabpanel' : undefined} aria-labelledby={tabbed ? tabFor(col.id) : undefined}
                                 onDragOver={e => { e.preventDefault(); if (!dragOver || dragOver.col !== col.id || dragOver.before) setDragOver({ col: col.id, before: null }); }}
                                 onDragLeave={e => { if (!e.currentTarget.contains(e.relatedTarget)) setDragOver(null); }} onDrop={e => onDrop(e, col.id)}
                                 className={`${PANEL} board-col min-h-[180px] md:min-h-[260px] transition ${dragOver && dragOver.col === col.id ? 'ring-2 ring-accent/50' : ''}`}>
                                <PanelHeader title={col.label} count={colItems.length} icon={col.icon}
                                             tone={col.id === 'done' ? 'text-emerald' : col.id === 'in_progress' ? 'text-accent' : 'text-ink-muted'}
                                             className={tabbed ? 'sr-only' : 'mb-4'} />
                                {col.id === 'todo' && (
                                    <form onSubmit={addTask} className="mb-3">
                                        <input value={newTask} onChange={e => setNewTask(e.target.value)} placeholder={t('planner.addAPersonalTask')} maxLength={200}
                                               aria-label={t('planner.addAPersonalTask2')} className="w-full px-3 py-2.5 rounded-xl bg-transparent border border-dashed border-white/15 text-sm text-ink placeholder-ink-muted/60 focus:border-accent focus:outline-none transition" />
                                    </form>
                                )}
                                <div className="space-y-2 stagger">
                                    {colItems.map((item, i) => (
                                        <article key={item.key} data-card-key={item.key} draggable={!editing && !item.pending} tabIndex={0} aria-label={t('planner.cardAria', { title: item.title, kind: item.kind === 'task' ? t('planner.personalTask') : t('planner.assignmentLower') })}
                                                 onKeyDown={e => onCardKey(e, item, ci)}
                                                 onDragStart={e => { e.dataTransfer.setData('text/plain', item.key); e.dataTransfer.effectAllowed = 'move'; }}
                                                 onDragOver={item.kind === 'task' ? (e => { e.preventDefault(); e.stopPropagation(); if (!dragOver || dragOver.before !== item.id) setDragOver({ col: col.id, before: item.id }); }) : undefined}
                                                 style={{ '--i': i }}
                                                 className={`board-card group rounded-2xl p-3.5 cursor-grab active:cursor-grabbing focus:outline-none focus-visible:ring-2 focus-visible:ring-accent/60 ${item.pending ? 'opacity-60' : ''} ${dragOver && dragOver.before === item.id ? 'shadow-[0_-3px_0_0_#f97316]' : ''}`}>
                                            {editing && editing.key === item.key ? editInput() : (
                                                <p className={`text-sm font-medium break-words ${item.col === 'done' ? 'line-through text-ink-muted' : ''}`}>{item.title}</p>
                                            )}
                                            <div className="flex items-center gap-2 mt-2 flex-wrap">
                                                {item.kind === 'assignment'
                                                    ? <span className="text-[11px] font-mono text-accent">{item.course || t('common.assignment')}</span>
                                                    : <span className="text-[11px] text-ink-muted">{item.course ? <span className="font-mono text-accent">{item.course}</span> : <><i className="bi bi-person mr-1" aria-hidden="true" />{t('planner.personal')}</>}</span>}
                                                {item.due && item.col !== 'done' && <DueChip iso={item.due} />}
                                                {item.graded && <span className="text-[11px] px-1.5 py-0.5 rounded-md bg-emerald/10 text-emerald">{t('planner.graded')}</span>}
                                            </div>
                                            {/* The actions always on their own row: every card of a column has the same shape. */}
                                            {!item.pending && (
                                                <div className="hover-reveal flex items-center justify-end mt-1.5 -mr-1.5 -mb-1.5">
                                                    {ci > 0 && <button onClick={() => moveItem(item, BOARD_COLUMNS[ci - 1].id)} aria-label={t('planner.moveToLabel', { label: BOARD_COLUMNS[ci - 1].label })} className={ICON_BTN}><i className="bi bi-arrow-left-short text-lg" aria-hidden="true" /></button>}
                                                    {ci < BOARD_COLUMNS.length - 1 && <button onClick={() => moveItem(item, BOARD_COLUMNS[ci + 1].id)} aria-label={t('planner.moveToLabel', { label: BOARD_COLUMNS[ci + 1].label })} className={ICON_BTN}><i className="bi bi-arrow-right-short text-lg" aria-hidden="true" /></button>}
                                                    {item.kind === 'task'
                                                        ? <button onClick={() => setModal({ task: item.id })} aria-label={t('planner.editTaskTitle', { title: item.title })} className={ICON_BTN}><i className="bi bi-pencil" aria-hidden="true" /></button>
                                                        : <button onClick={() => setEditing({ key: item.key, text: item.title })} aria-label={t('planner.rename')} className={ICON_BTN}><i className="bi bi-pencil" aria-hidden="true" /></button>}
                                                    <button onClick={() => removeItem(item)} aria-label={t('common.delete')} className={ICON_BTN_DANGER}><i className="bi bi-trash3" aria-hidden="true" /></button>
                                                </div>
                                            )}
                                        </article>
                                    ))}
                                    {colItems.length === 0 && (
                                        <p className="text-xs text-ink-muted text-center py-8 rounded-2xl border border-dashed border-white/10">
                                            {col.id === 'done' ? t('planner.finishedWorkLandsHere') : t('planner.dropTasksHere')}
                                        </p>
                                    )}
                                </div>
                            </div>
                        );
                    })}
                    </div>
                    </>}
                </section>

                <aside className="space-y-6 xl:col-start-2 xl:row-start-1 xl:row-span-2">
                    <section className={PANEL} aria-labelledby="deadlines-h">
                        <PanelHeader id="deadlines-h" icon="bi-calendar-event" title={t('common.deadlines')} count={deadlinesOpen}
                                     action={<button onClick={() => setModal('deadline')} aria-label={t('planner.addDeadline')} className={ICON_BTN}><i className="bi bi-plus-lg" aria-hidden="true" /></button>} />
                        {sortedDeadlines.length === 0 ? <p className="text-sm text-ink-muted">{t('planner.noDeadlinesYet')}</p> : (
                            <ul className="space-y-1 -mx-2">
                                {sortedDeadlines.map(d => (
                                    <li key={d.id} className="group flex items-start gap-3 p-2 rounded-xl hover:bg-white/5 transition">
                                        <input type="checkbox" checked={!!d.completed} onChange={() => toggleDeadline(d)} aria-label={d.completed ? t('planner.markNotDone', { title: d.title }) : t('planner.markDone', { title: d.title })} className="mt-1 w-4 h-4 rounded shrink-0 cursor-pointer" />
                                        <div className="flex-1 min-w-0">
                                            {editing && editing.key === 'd:' + d.id ? editInput() : (
                                                <p className={`text-sm font-medium truncate ${d.completed ? 'line-through text-ink-muted' : ''}`}>{d.title}</p>
                                            )}
                                            <div className="flex items-center gap-2 mt-1 flex-wrap">
                                                <span className="text-[11px] text-ink-muted">{[tEnum('deadlineKind', d.kind), codeOf[d.course]].filter(Boolean).join(' · ')}</span>
                                                {!d.completed && <DueChip iso={d.due_at} />}
                                            </div>
                                        </div>
                                        <div className="hover-reveal flex shrink-0">
                                            <button onClick={() => setEditing({ key: 'd:' + d.id, text: d.title })} aria-label={t('planner.renameDeadline')} className={ICON_BTN}><i className="bi bi-pencil" aria-hidden="true" /></button>
                                            <button onClick={() => removeDeadline(d)} aria-label={t('planner.deleteDeadline')} className={ICON_BTN_DANGER}><i className="bi bi-trash3" aria-hidden="true" /></button>
                                        </div>
                                    </li>
                                ))}
                            </ul>
                        )}
                    </section>

                    <TodayStudyCard />

                    <section className={PANEL} aria-labelledby="notes-h">
                        <PanelHeader id="notes-h" icon="bi-journal-text" title={t('planner.notes')} count={notes.length || null}
                                     action={<a href="#/notes/new" aria-label={t('common.newNote')} className={ICON_BTN}><i className="bi bi-plus-lg" aria-hidden="true" /></a>} />
                        {notes.length === 0 ? (
                            <p className="text-sm text-ink-muted">{t('planner.noNotesYet')} <a href="#/notes/new" className="text-accent hover:underline">{t('planner.writeYourFirstOne')}</a>.</p>
                        ) : (
                            <ul className="space-y-1 -mx-2">
                                {notes.slice(0, 8).map(n => (
                                    <li key={n.id} className="group flex items-center gap-2 rounded-xl hover:bg-white/5 transition">
                                        <a href={`#/notes/${n.id}`} className="flex-1 min-w-0 p-2">
                                            <p className="text-sm font-medium truncate">{n.title || t('planner.untitled')}</p>
                                            <p className="text-[11px] text-ink-muted truncate mt-1">{[codeOf[n.course], fmtDate(n.updated_at)].filter(Boolean).join(' · ')}</p>
                                        </a>
                                        <button onClick={() => removeNote(n)} aria-label={t('planner.deleteNoteTitle', { title: n.title })} className={ICON_BTN_DANGER + ' hover-reveal mr-1'}><i className="bi bi-trash3" aria-hidden="true" /></button>
                                    </li>
                                ))}
                            </ul>
                        )}
                    </section>
                </aside>

                <div className="grid grid-cols-1 md:grid-cols-2 gap-6 items-stretch xl:col-start-1 xl:row-start-2">
                    <section className={PANEL} aria-labelledby="focus-h">
                        <PanelHeader id="focus-h" icon="bi-stopwatch" title={t('planner.focusTimer')} />
                        <PomodoroTimer />
                    </section>
                    <CalendarSyncCard />
                </div>
            </div>

            {modal === 'deadline' && (
                <Modal title={t('planner.newDeadline')} onClose={() => setModal(null)}>
                    <DeadlineForm courses={courses} onCancel={() => setModal(null)}
                                  onCreated={(d) => { setDeadlines(prev => [...prev, d]); setModal(null); ui.toast(t('planner.deadlineAdded'), 'success'); }} />
                </Modal>
            )}
            {modal === 'assignment' && (
                <Modal title={t('planner.newAssignment')} onClose={() => setModal(null)}>
                    <AssignmentForm courses={courses} onCancel={() => setModal(null)}
                                    onCreated={(a) => { setAssignments(prev => [a, ...prev]); setModal(null); ui.toast(t('planner.assignmentAddedToToDo'), 'success'); }} />
                </Modal>
            )}
            {editingTask && (
                <Modal title={t('planner.editTask')} onClose={() => setModal(null)}>
                    <TaskForm task={editingTask} courses={courses} onCancel={() => setModal(null)}
                              onSave={async (changes) => { setModal(null); if (await patchTask(editingTask.id, changes, { course_code: codeOf[changes.course] || null })) ui.toast(t('planner.taskUpdated'), 'success'); }} />
                </Modal>
            )}
        </div>
    );
}

export function TaskForm({ task, courses, onSave, onCancel }) {
    const [title, setTitle] = useState(task.title);
    const [due, setDue] = useState(toLocalInput(task.due_at));
    const [course, setCourse] = useState(task.course || '');
    const submit = (e) => {
        e.preventDefault();
        const clean = title.trim();
        if (!clean) { ui.toast(t('planner.giveTheTaskATitle'), 'error'); return; }
        onSave({ title: clean, due_at: localInputToISO(due), course: course || null });
    };
    return (
        <form onSubmit={submit} className="space-y-4">
            <div><label className={LABEL} htmlFor="tk-title">{t('common.title')}</label><input id="tk-title" autoFocus value={title} maxLength={200} onChange={e => setTitle(e.target.value)} className={FIELD} required /></div>
            <DueFields value={due} onChange={setDue} idPrefix="tk" />
            {due && <button type="button" onClick={() => setDue('')} className="text-xs text-ink-muted hover:text-ink underline">{t('planner.clearDueDate')}</button>}
            <div>
                <label className={LABEL} htmlFor="tk-course">{t('common.course')}</label>
                <select id="tk-course" value={course} onChange={e => setCourse(e.target.value)} className={FIELD}>
                    <option value="">{t('planner.noCourse')}</option>
                    {courses.map(c => <option key={c.id} value={c.id}>{c.code} — {c.title}</option>)}
                </select>
            </div>
            <div className="flex gap-3 pt-2">
                <button type="button" onClick={onCancel} className={btn('ghost') + ' flex-1'}>{t('common.cancel')}</button>
                <button type="submit" className={btn('primary') + ' flex-1'}>{t('common.save')}</button>
            </div>
        </form>
    );
}

export function PomodoroTimer() {
    const MODES = { focus: { label: t('planner.focus'), minutes: 25, tone: 'accent' }, break: { label: t('planner.break'), minutes: 5, tone: 'emerald' } };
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
        ui.toast(mode === 'focus' ? t('planner.focusSessionDoneTakeA') : t('planner.breakOverReadyForAnother'), 'success');
        setMode(next);
        setSecs(MODES[next].minutes * 60);
    }, [secs, running]);

    const switchMode = (m) => { setRunning(false); setMode(m); setSecs(MODES[m].minutes * 60); };
    const fmt = (s) => Math.floor(s / 60) + ':' + String(s % 60).padStart(2, '0');

    // Compact: the ring beside its controls (the card is a tool, not a page).
    return (
        <div className="flex items-center gap-5">
            <ProgressRing value={(1 - secs / total) * 100} size={112} stroke={8} tone={MODES[mode].tone} label={t('planner.valueRemaining', { value: fmt(secs) })}>
                <div className="text-center">
                    <div className="font-display text-2xl font-semibold tabular-nums">{fmt(secs)}</div>
                    <div className="text-[10px] uppercase tracking-widest text-ink-muted mt-0.5">{running ? MODES[mode].label : t('planner.paused')}</div>
                </div>
            </ProgressRing>
            <div className="flex-1 min-w-0 flex flex-col items-start gap-3">
            <div className="inline-flex p-1 rounded-xl bg-white/5" role="group" aria-label={t('planner.timerMode')}>
                {Object.entries(MODES).map(([key, m]) => (
                    <button key={key} onClick={() => switchMode(key)} aria-pressed={mode === key}
                            className={`px-3 py-1 rounded-lg text-xs font-medium transition ${mode === key ? 'bg-accent/15 text-accent' : 'text-ink-muted hover:text-ink'}`}>
                        {t('planner.labelMinutesM', { label: m.label, minutes: m.minutes })}
                    </button>
                ))}
            </div>
            <div className="flex gap-2">
                <button type="button" onClick={() => setRunning(r => !r)} className={btn('ghost', 'sm')}>
                    <i className={`bi ${running ? 'bi-pause-fill' : 'bi-play-fill'}`} aria-hidden="true" />{running ? t('planner.pause') : t('common.start')}
                </button>
                <button type="button" onClick={() => { setRunning(false); setSecs(total); }} className={btn('subtle', 'sm')} aria-label={t('planner.reset')} title={t('planner.reset')}><i className="bi bi-arrow-counterclockwise" aria-hidden="true" /></button>
            </div>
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
                <label className={LABEL} htmlFor={idPrefix + '-date'}>{t('planner.dueDate')}</label>
                <input id={idPrefix + '-date'} type="date" value={date} required={required} className={FIELD}
                       onChange={e => onChange(e.target.value ? e.target.value + 'T' + (time || '23:59') : '')} />
            </div>
            <div>
                <label className={LABEL} htmlFor={idPrefix + '-time'}>{t('planner.time')}</label>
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
            const d = await API.post('/deadlines/', { ...form, due_at: localInputToISO(form.due_at), course: form.course || null });
            if (d) onCreated(d);
        } catch (err) { setError(err.message); }
        finally { setLoading(false); }
    };

    return (
        <form onSubmit={submit} className="space-y-4">
            {error && <div className="px-4 py-3 rounded-xl bg-rose/10 border border-rose/20 text-rose text-sm" role="alert">{error}</div>}
            <div><label className={LABEL} htmlFor="dl-title">{t('common.title')}</label><input id="dl-title" autoFocus value={form.title} onChange={e => set('title', e.target.value)} className={FIELD} placeholder={t('planner.eGMidtermExam')} required /></div>
            <div>
                <span className={LABEL}>{t('planner.type')}</span>
                <div className="flex flex-wrap gap-2" role="radiogroup" aria-label={t('planner.deadlineType')}>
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
                <label className={LABEL} htmlFor="dl-course">{t('common.course')}</label>
                <select id="dl-course" value={form.course} onChange={e => set('course', e.target.value)} className={FIELD}>
                    <option value="">{t('planner.noCourse')}</option>
                    {courses.map(c => <option key={c.id} value={c.id}>{c.code} — {c.title}</option>)}
                </select>
            </div>
            <div className="flex gap-3 pt-2">
                <button type="button" onClick={onCancel} className={btn('ghost') + ' flex-1'}>{t('common.cancel')}</button>
                <button type="submit" disabled={loading} className={btn('primary') + ' flex-1'}>{loading ? t('planner.adding') : t('planner.addDeadline')}</button>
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
            const a = await API.post('/assignments/', { ...form, due_at: localInputToISO(form.due_at) });
            if (a) onCreated(a);
        } catch (err) { setError(err.message); }
        finally { setLoading(false); }
    };

    if (!courses.length) {
        return (
            <div className="text-center py-4">
                <p className="text-ink-muted mb-4">{t('planner.assignmentsBelongToACourse')}</p>
                <a href="#/courses" className={btn('primary')}>{t('common.createACourse')}</a>
            </div>
        );
    }
    return (
        <form onSubmit={submit} className="space-y-4">
            {error && <div className="px-4 py-3 rounded-xl bg-rose/10 border border-rose/20 text-rose text-sm" role="alert">{error}</div>}
            <div><label className={LABEL} htmlFor="as-title">{t('common.title')}</label><input id="as-title" autoFocus value={form.title} onChange={e => set('title', e.target.value)} className={FIELD} placeholder={t('planner.eGLabReport3')} required /></div>
            <div>
                <label className={LABEL} htmlFor="as-course">{t('common.course')}</label>
                <select id="as-course" value={form.course} onChange={e => set('course', e.target.value)} className={FIELD} required>
                    {courses.map(c => <option key={c.id} value={c.id}>{c.code} — {c.title}</option>)}
                </select>
            </div>
            <DueFields value={form.due_at} onChange={v => set('due_at', v)} idPrefix="as" />
            <div className="flex gap-3 pt-2">
                <button type="button" onClick={onCancel} className={btn('ghost') + ' flex-1'}>{t('common.cancel')}</button>
                <button type="submit" disabled={loading} className={btn('primary') + ' flex-1'}>{loading ? t('planner.adding') : t('planner.addAssignment')}</button>
            </div>
        </form>
    );
}
