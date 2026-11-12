import React, { useState, useEffect } from 'react';
import { EYEBROW, EmptyState, FIELD, FilterChips, H1, LABEL, LoadingSkeleton, Modal, btn, ui } from '../components/ui';
import { API, getAll } from '../lib/api';
import { useDocPolling } from '../lib/hooks';
import { DocumentRow } from './Courses';
import { UploadLimitsNote, uploadLimitError, useUploadLimits } from '../components/AiLimits';
import { t } from '../lib/i18n';

// ─── Adding material ──────────────────────────────────────────────────────────
export function CourseSelect({ courses, value, onChange, id }) {
    if (courses.length === 1) return null;
    return (
        <div>
            <label className={LABEL} htmlFor={id}>{t('common.course')}</label>
            <select id={id} value={value} onChange={e => onChange(e.target.value)} className={FIELD} required>
                {courses.map(c => <option key={c.id} value={c.id}>{c.code} — {c.title}</option>)}
            </select>
        </div>
    );
}

export function DocumentUploadModal({ courses, onClose, onUploaded }) {
    const [courseId, setCourseId] = useState(courses[0] ? courses[0].id : '');
    const [title, setTitle] = useState('');
    const [file, setFile] = useState(null);
    const [over, setOver] = useState(false);
    const [loading, setLoading] = useState(false);
    const [error, setError] = useState('');
    const limits = useUploadLimits(courseId);

    const submit = async (e) => {
        e.preventDefault();
        if (!file) { setError(t('library.chooseAFileToUpload')); return; }
        const tooBig = uploadLimitError(limits, file);
        if (tooBig) { setError(tooBig); return; }
        setLoading(true); setError('');
        try {
            const fd = new FormData();
            fd.append('course', courseId);
            fd.append('file', file);
            if (title.trim()) fd.append('title', title.trim());
            const doc = await API.upload('/documents/upload/', fd);
            if (doc) { onUploaded(doc); onClose(); }
        } catch (err) { setError(err.message); }
        finally { setLoading(false); }
    };

    const pick = (f) => { if (f) { setFile(f); setError(''); } };
    return (
        <Modal title={t('library.uploadMaterial')} onClose={onClose} width="max-w-lg">
            {error && <div className="mb-4 px-4 py-3 rounded-xl bg-rose/10 border border-rose/20 text-rose text-sm" role="alert">{error}</div>}
            <form onSubmit={submit} className="space-y-4">
                <CourseSelect courses={courses} value={courseId} onChange={setCourseId} id="up-course" />
                <label onDragOver={e => { e.preventDefault(); setOver(true); }} onDragLeave={() => setOver(false)}
                       onDrop={e => { e.preventDefault(); setOver(false); pick(e.dataTransfer.files[0]); }}
                       className={`dropzone flex flex-col items-center justify-center text-center gap-2 p-8 rounded-2xl border-2 border-dashed cursor-pointer transition ${over ? 'border-accent bg-accent/5' : 'border-white/15 hover:border-white/30'}`}>
                    <input type="file" className="sr-only" accept=".pdf,.docx,.pptx,.txt,.md" onChange={e => pick(e.target.files[0])} />
                    <span className="w-12 h-12 rounded-2xl bg-accent/10 text-accent flex items-center justify-center"><i className={`bi ${file ? 'bi-file-earmark-check' : 'bi-cloud-arrow-up'} text-xl`} /></span>
                    {file ? (
                        <><span className="font-medium break-all">{file.name}</span><span className="text-xs text-ink-muted">{t('library.sizeMbClickToChange', { size: (file.size / 1024 / 1024).toFixed(2) })}</span></>
                    ) : (
                        <><span className="font-medium">{t('library.dropAFileOrClick')}</span><span className="text-xs text-ink-muted">{t('library.pdfDocxPptxTxtOr')}</span></>
                    )}
                </label>
                <div>
                    <label className={LABEL} htmlFor="up-title">{t('common.titleOptional')}</label>
                    <input id="up-title" value={title} onChange={e => setTitle(e.target.value)} className={FIELD} placeholder={t('library.defaultsToTheFileName')} />
                </div>
                <UploadLimitsNote limits={limits} />
                <div className="flex gap-3 pt-2">
                    <button type="button" onClick={onClose} className={btn('ghost') + ' flex-1'}>{t('common.cancel')}</button>
                    <button type="submit" disabled={loading || !file} className={btn('primary') + ' flex-1'}>{loading ? t('library.uploading') : t('library.upload')}</button>
                </div>
            </form>
        </Modal>
    );
}

export function UrlMaterialModal({ courses, onClose, onUploaded, title, endpoint, urlLabel, placeholder, help }) {
    const [courseId, setCourseId] = useState(courses[0] ? courses[0].id : '');
    const [url, setUrl] = useState('');
    const [docTitle, setDocTitle] = useState('');
    const [loading, setLoading] = useState(false);
    const [error, setError] = useState('');
    const limits = useUploadLimits(courseId);

    const submit = async (e) => {
        e.preventDefault();
        setLoading(true); setError('');
        try {
            const body = { course: courseId, url: url.trim() };
            if (docTitle.trim()) body.title = docTitle.trim();
            const doc = await API.post(endpoint, body);
            if (doc) { onUploaded(doc); onClose(); }
        } catch (err) { setError(err.message); }
        finally { setLoading(false); }
    };

    return (
        <Modal title={title} onClose={onClose} width="max-w-lg">
            {error && <div className="mb-4 px-4 py-3 rounded-xl bg-rose/10 border border-rose/20 text-rose text-sm" role="alert">{error}</div>}
            <form onSubmit={submit} className="space-y-4">
                <CourseSelect courses={courses} value={courseId} onChange={setCourseId} id="url-course" />
                <div>
                    <label className={LABEL} htmlFor="url-input">{urlLabel}</label>
                    <input id="url-input" type="url" autoFocus value={url} onChange={e => setUrl(e.target.value)} className={FIELD} placeholder={placeholder} required />
                    {help && <p className="text-xs text-ink-muted mt-2">{help}</p>}
                </div>
                {endpoint.includes('youtube') && (
                    <div>
                        <label className={LABEL} htmlFor="url-title">{t('common.titleOptional')}</label>
                        <input id="url-title" value={docTitle} onChange={e => setDocTitle(e.target.value)} className={FIELD} placeholder={t('library.eGLecture4Indexing')} />
                    </div>
                )}
                <UploadLimitsNote limits={limits} />
                <div className="flex gap-3 pt-2">
                    <button type="button" onClick={onClose} className={btn('ghost') + ' flex-1'}>{t('common.cancel')}</button>
                    <button type="submit" disabled={loading || !url.trim()} className={btn('primary') + ' flex-1'}>{loading ? t('library.fetching') : t('library.addToCourse')}</button>
                </div>
            </form>
        </Modal>
    );
}

export function ClipUrlModal(props) {
    return <UrlMaterialModal {...props} title={t('common.clipAWebPage')} endpoint="/documents/clip/" urlLabel={t('library.pageUrl')} placeholder={t('library.https')}
                             help={t('library.thePageSReadableText')} />;
}

export function YouTubeClipModal(props) {
    return <UrlMaterialModal {...props} title={t('common.youtubeTranscript')} endpoint="/documents/youtube/" urlLabel={t('library.youtubeUrl')} placeholder={t('library.httpsWwwYoutubeComWatch')}
                             help={t('library.worksForVideosWithCaptions')} />;
}

// ─── Library ───────────────────────────────────────────────────────────────────
export function DocumentsPage({ initialModal }) {
    const [docs, setDocs] = useState([]);
    const [courses, setCourses] = useState([]);
    const [loading, setLoading] = useState(true);
    const [modal, setModal] = useState(initialModal || null);
    const [filter, setFilter] = useState('all');
    const [query, setQuery] = useState('');

    useEffect(() => {
        if (initialModal) window.history.replaceState(null, '', '#/documents');
        let alive = true;
        Promise.all([getAll('/documents/').catch(() => []), getAll('/courses/').catch(() => [])]).then(([d, c]) => {
            if (alive) { setDocs(d); setCourses(c); setLoading(false); }
        });
        return () => { alive = false; };
    }, []);

    useDocPolling(docs, setDocs);

    const removeDoc = async (d) => {
        const ok = await ui.confirm({ title: t('common.removeThisMaterial'), body: t('library.titleWillBeDeletedAnd', { title: d.title }), confirmLabel: t('common.remove'), danger: true });
        if (!ok) return;
        try { await API.delete('/documents/' + d.id + '/remove/'); setDocs(prev => prev.filter(x => x.id !== d.id)); ui.toast(t('common.materialRemoved'), 'success'); }
        catch (e) { ui.toast(e.message, 'error'); }
    };
    const handleAdded = (doc) => { if (doc) { setDocs(prev => [doc, ...prev]); ui.toast(t('library.addedTitleProcessing', { title: doc.title }), 'success'); } };

    if (loading) return <LoadingSkeleton />;
    const shown = docs.filter(d => (filter === 'all' || d.course === filter) && (!query || String(d.title).toLowerCase().includes(query.toLowerCase())));
    const noCourses = courses.length === 0;

    return (
        <div className="space-y-6">
            <header className="flex flex-col md:flex-row md:items-end justify-between gap-4">
                <div>
                    <p className={EYEBROW}>{t('common.library')}</p>
                    <h1 className={H1}>{t('library.yourMaterials')}</h1>
                    <p className="text-ink-muted mt-2">{t('library.docsAcrossCourses', { docs: t('common.nDocuments', { count: docs.length }), courses: t('common.nCourses', { count: courses.length }) })}</p>
                </div>
                <div className="flex flex-wrap gap-2">
                    <button onClick={() => setModal('clip')} disabled={noCourses} className={btn('ghost')}><i className="bi bi-scissors" />{t('library.clipWebPage')}</button>
                    <button onClick={() => setModal('youtube')} disabled={noCourses} className={btn('ghost')}><i className="bi bi-youtube" />{t('library.youtube')}</button>
                    <button onClick={() => setModal('upload')} disabled={noCourses} className={btn('primary')}><i className="bi bi-cloud-arrow-up" />{t('library.upload')}</button>
                </div>
            </header>

            {noCourses ? (
                <EmptyState icon="bi-collection" title={t('common.createACourseFirst')} desc={t('library.materialIsOrganisedByCourse')} action={<a href="#/courses" className={btn('primary')}>{t('common.createACourse')}</a>} />
            ) : (
                <>
                    <div className="flex flex-col sm:flex-row gap-3 sm:items-center">
                        <div className="relative sm:w-72">
                            <i className="bi bi-search absolute left-3.5 top-1/2 -translate-y-1/2 text-ink-muted text-sm" />
                            <input value={query} onChange={e => setQuery(e.target.value)} placeholder={t('library.searchMaterials')} aria-label={t('library.searchMaterials')}
                                   className="w-full pl-10 pr-3 py-2.5 rounded-xl bg-white/5 border border-white/10 text-sm focus:border-accent focus:outline-none" />
                        </div>
                        <FilterChips options={[{ id: 'all', label: t('common.all') }].concat(courses.map(c => ({ id: c.id, label: c.code })))} value={filter} onChange={setFilter} />
                    </div>
                    {shown.length === 0 ? (
                        <EmptyState icon="bi-file-earmark" title={docs.length ? t('common.noMatches') : t('library.noDocumentsYet')}
                                    desc={docs.length ? t('common.tryAnotherSearchOrCourse') : t('library.uploadAPdfDocxOr')}
                                    action={docs.length ? null : <button onClick={() => setModal('upload')} className={btn('primary')}><i className="bi bi-cloud-arrow-up" />{t('library.upload')}</button>} />
                    ) : (
                        <div className="space-y-3 stagger">{shown.map((d, i) => <DocumentRow key={d.id} d={d} index={i} showCourse onRemove={removeDoc} />)}</div>
                    )}
                </>
            )}

            {modal === 'upload' && <DocumentUploadModal courses={courses} onClose={() => setModal(null)} onUploaded={handleAdded} />}
            {modal === 'clip' && !noCourses && <ClipUrlModal courses={courses} onClose={() => setModal(null)} onUploaded={handleAdded} />}
            {modal === 'youtube' && <YouTubeClipModal courses={courses} onClose={() => setModal(null)} onUploaded={handleAdded} />}
        </div>
    );
}
