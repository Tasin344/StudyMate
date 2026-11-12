// Staff console - Documents tab: failed / stuck documents with reprocessing.
import React, { useCallback, useEffect, useState } from 'react';
import { DocStatus, EmptyState, FilterChips, LoadingSkeleton, btn, ui } from '../components/ui';
import { API } from '../lib/api';
import { ErrorNote, Pager, fmtDateTime, timeAgo } from './shared';

const PAGE_SIZE = 20;

export function DocumentsTab({ counts, onChanged }) {
    const [kind, setKind] = useState('failed');
    const [page, setPage] = useState(1);
    const [data, setData] = useState(null);
    const [error, setError] = useState('');
    const [busy, setBusy] = useState(null);

    const load = useCallback(async () => {
        setError('');
        setData(null);
        try { setData(await API.get(`/staff/documents/?status=${kind}&page=${page}&page_size=${PAGE_SIZE}`)); } catch (err) { setError(err.message || 'Could not load documents.'); }
    }, [kind, page]);
    useEffect(() => { load(); }, [load]);

    const reprocess = async (doc) => {
        const ok = await ui.confirm({
            title: `Reprocess "${doc.title}"?`,
            body: 'The document is queued again: text extraction, chunking and embedding run from scratch. The owner sees it as processing.',
            confirmLabel: 'Reprocess',
        });
        if (!ok) return;
        setBusy(doc.id);
        try {
            const res = await API.post(`/staff/documents/${doc.id}/reprocess/`, {});
            setData(cur => cur && ({ ...cur, count: cur.count - 1, results: cur.results.filter(d => d.id !== doc.id) }));
            ui.toast(res.status === 'ready' ? 'Reprocessed - the document is ready.' : 'Queued for reprocessing.', 'success');
            onChanged && onChanged();
        } catch (err) {
            ui.toast(err.message || 'Could not reprocess the document.', 'error');
        } finally {
            setBusy(null);
        }
    };

    const rows = (data && data.results) || [];
    return (
        <div className="space-y-4">
            <FilterChips value={kind} onChange={(k) => { setKind(k); setPage(1); }} options={[
                { id: 'failed', label: `Failed${counts ? ` (${counts.failed})` : ''}` },
                { id: 'stuck', label: `Stuck${counts ? ` (${counts.stuck})` : ''}` },
            ]} />
            <ErrorNote error={error} onRetry={load} />
            {!data && !error ? <LoadingSkeleton /> : rows.length === 0 && !error ? (
                <EmptyState icon="bi-check2-circle" title={kind === 'failed' ? 'No failed documents' : 'Nothing stuck'}
                            desc={kind === 'failed' ? 'Every upload was processed or is still in the queue.' : 'No document has been waiting in the pipeline for too long.'} />
            ) : (
                <>
                    <ul className="space-y-3 stagger">
                        {rows.map((doc, i) => (
                            <li key={doc.id} className="glass rounded-3xl p-4 sm:p-5 flex flex-col sm:flex-row sm:items-center gap-3" style={{ '--i': i }}>
                                <span className="w-10 h-10 rounded-xl bg-rose/10 text-rose flex items-center justify-center shrink-0"><i className="bi bi-file-earmark-x" aria-hidden="true" /></span>
                                <div className="min-w-0 flex-1">
                                    <div className="flex flex-wrap items-center gap-2"><p className="font-medium truncate">{doc.title}</p><DocStatus status={doc.status} /></div>
                                    <p className="text-xs text-ink-muted mt-0.5 truncate">{doc.owner.username} · {doc.course.code || doc.course.title} · {doc.file_type.toUpperCase()} · updated {timeAgo(doc.updated_at)}</p>
                                    {doc.status_message && <p className="text-xs text-rose mt-1 break-words" title={fmtDateTime(doc.updated_at)}>{doc.status_message}</p>}
                                </div>
                                <button className={btn('ghost', 'sm')} onClick={() => reprocess(doc)} disabled={busy === doc.id} aria-label={`Reprocess ${doc.title}`}>
                                    {busy === doc.id ? <span className="spinner" aria-hidden="true" /> : <i className="bi bi-arrow-repeat" />}Reprocess
                                </button>
                            </li>
                        ))}
                    </ul>
                    <Pager page={page} count={data ? data.count : 0} pageSize={PAGE_SIZE} onPage={setPage} noun="document" />
                </>
            )}
        </div>
    );
}
