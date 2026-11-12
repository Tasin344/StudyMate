// Personal board tasks: API helpers and the one-time move of tasks that
// older builds kept in localStorage (``studymate_todos``) to the server.
import { API } from '../lib/api';

export const TODO_KEY = 'studymate_todos';
export const TASK_STATUSES = ['todo', 'in_progress', 'done'];
const BATCH = 200;

// Build the import payload from whatever an older build left behind.
// Assignment mirrors (``assignmentId``) and blank items are skipped; items
// get a stable ``client_ref`` so a retried import never duplicates them.
export function legacyTodosToImport(list) {
    if (!Array.isArray(list)) return [];
    return list
        .map((t, i) => ({ t, i }))
        .filter(({ t }) => t && typeof t === 'object' && !t.assignmentId && String(t.text || '').trim())
        .map(({ t, i }) => {
            const title = String(t.text).trim().replace(/\s+/g, ' ').slice(0, 200);
            const ref = t.id != null && String(t.id).trim() ? String(t.id) : `legacy-${i}-${title}`;
            return { title, status: TASK_STATUSES.includes(t.status) ? t.status : 'todo', client_ref: ref.slice(0, 64) };
        });
}

let pendingMigration = null;

async function migrate() {
    let raw = null;
    try { raw = localStorage.getItem(TODO_KEY); } catch (e) { return 0; }
    if (raw == null) return 0;
    let list = null;
    try { list = JSON.parse(raw); } catch (e) { list = null; }
    const tasks = legacyTodosToImport(list);
    let created = 0;
    for (let i = 0; i < tasks.length; i += BATCH) {
        const res = await API.post('/tasks/bulk/', { tasks: tasks.slice(i, i + BATCH) });
        created += (res && res.created) || 0;
    }
    // Only forget the local copy once every batch reached the server; an
    // interrupted run is retried on the next visit and skips what arrived.
    try { localStorage.removeItem(TODO_KEY); } catch (e) { /* storage disabled */ }
    return created;
}

// Resolves to the number of tasks created.  Concurrent callers share one run.
export function migrateLegacyTodos() {
    if (!pendingMigration) pendingMigration = migrate().finally(() => { pendingMigration = null; });
    return pendingMigration;
}

// Tasks of one column in board order.
export const tasksIn = (tasks, status) => tasks.filter(t => t.status === status).sort((a, b) => (a.position - b.position) || String(a.created_at || '').localeCompare(String(b.created_at || '')));

// New order for ``status`` after dropping ``task`` before ``beforeId``
// (or at the end): returns [{ id, status, position }] for the whole column.
export function reorderColumn(tasks, task, status, beforeId) {
    const column = tasksIn(tasks, status).filter(t => t.id !== task.id);
    const at = beforeId ? column.findIndex(t => t.id === beforeId) : -1;
    column.splice(at < 0 ? column.length : at, 0, { ...task, status });
    return column.map((t, position) => ({ id: t.id, status, position }));
}
