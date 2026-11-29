// #/knowledge-map: the course's concept map, built from its own material, with
// each concept's mastery; a list view for screen readers and small screens; a
// side panel per concept; and the current root cause / next best step.
import React, { useCallback, useEffect, useState } from 'react';
import { EYEBROW, EmptyState, FIELD, H1, ICON_BTN, LABEL, LoadingSkeleton, Tabs, btn, fmtDate, ui } from '../components/ui';
import { API, getAll } from '../lib/api';
import { t } from '../lib/i18n';
import { BandBadge, ConceptGraph, Legend, Sparkline, pct, pctText } from './ConceptMap';
import { RootCauseCard, repairLink } from './insight';
import { teachLink } from '../teachback/links';
import { VideoSuggestButton } from '../videos/Videos';

function hashParams() {
    const query = (window.location.hash.split('?')[1] || '');
    return new URLSearchParams(query);
}

function setHashParams(params) {
    const query = new URLSearchParams(Object.entries(params).filter(([, v]) => v != null && v !== '')).toString();
    window.history.replaceState(null, '', `#/knowledge-map${query ? `?${query}` : ''}`);
}

function ConceptPanel({ conceptId, onSelect, onClose }) {
    const [data, setData] = useState(null);
    const [error, setError] = useState(false);
    useEffect(() => {
        let alive = true;
        setData(null); setError(false);
        API.get(`/learner/concepts/${conceptId}/`).then(d => { if (alive) setData(d); }).catch(() => { if (alive) setError(true); });
        return () => { alive = false; };
    }, [conceptId]);
    if (error) return <p className="text-sm text-ink-muted">{t('learner.panel.couldNotLoad')}</p>;
    if (!data) return <div className="space-y-3" aria-busy="true"><div className="h-6 w-2/3 rounded-lg bg-white/5 animate-pulse" /><div className="h-20 rounded-xl bg-white/5 animate-pulse" /></div>;
    const chips = (items) => (
        <ul className="flex flex-wrap gap-2">
            {items.map(c => (
                <li key={c.id}>
                    <button type="button" onClick={() => onSelect(c.id)} className="px-2.5 py-1 rounded-lg text-xs bg-white/5 border border-white/10 hover:border-accent/40 transition">
                        {c.name} {c.band !== 'unknown' && <span className="text-ink-muted">{pctText(c.mastery)}</span>}
                    </button>
                </li>
            ))}
        </ul>
    );
    return (
        <div className="space-y-4 fade-in">
            <div className="flex items-start justify-between gap-3">
                <div className="min-w-0">
                    <h2 id="concept-panel-h" className="font-display text-2xl font-semibold break-words">{data.name}</h2>
                    <div className="flex flex-wrap items-center gap-2 mt-1.5">
                        <BandBadge band={data.band} />
                        {data.band !== 'unknown' && <span className="text-sm font-semibold">{t('learner.panel.mastery', { mastery: pct(data.mastery) })}</span>}
                    </div>
                    <p className="text-xs text-ink-muted mt-1">{data.evidence ? t('learner.panel.basedOn', { count: data.evidence }) : data.band === 'unknown' ? t('learner.panel.untested') : t('learner.panel.noEvidence')}</p>
                </div>
                <button type="button" onClick={onClose} className={ICON_BTN} aria-label={t('learner.panel.close')}><i className="bi bi-x-lg" /></button>
            </div>
            {data.description && <p className="text-sm leading-relaxed">{data.description}</p>}
            {data.sources.length > 0 && (
                <div>
                    <p className={LABEL}>{t('learner.panel.sources')}</p>
                    <ul className="space-y-1">
                        {data.sources.map(s => (
                            <li key={s.document}>
                                <a href={`#/read/${s.document}?page=${s.page || 1}`} className="text-sm text-accent hover:underline inline-flex items-center gap-1.5">
                                    <i className="bi bi-file-earmark-text" aria-hidden="true" />
                                    {s.page ? t('learner.panel.sourcePage', { title: s.title, page: s.page }) : s.title}
                                </a>
                            </li>
                        ))}
                    </ul>
                </div>
            )}
            {data.history.length > 1 && (
                <div>
                    <p className={LABEL}>{t('learner.panel.history')}</p>
                    <Sparkline history={data.history} />
                    <p className="text-[11px] text-ink-muted">{t('learner.panel.lastPractised', { date: fmtDate(data.history[data.history.length - 1].at) })}</p>
                </div>
            )}
            {data.prerequisites.length > 0 && <div><p className={LABEL}>{t('learner.panel.needs')}</p>{chips(data.prerequisites)}</div>}
            {data.dependents.length > 0 && <div><p className={LABEL}>{t('learner.panel.neededFor')}</p>{chips(data.dependents)}</div>}
            <p className="text-xs text-ink-muted">{t('learner.panel.items', { questions: data.questions.length, cards: data.flashcards.length })}</p>
            <a href={repairLink(data.id)} className={btn('primary') + ' w-full justify-center'}><i className="bi bi-tools" aria-hidden="true" />{t('learner.panel.practise')}</a>
            <a href={teachLink(data.id)} className={btn('ghost') + ' w-full justify-center'} title={t('teachback.explainItBackHint')}><i className="bi bi-chat-square-quote" aria-hidden="true" />{t('teachback.explainItBack')}</a>
            <VideoSuggestButton courseId={data.course && data.course.id} concept={data.id} label={t('videos.watchAVideo')} icon="bi-play-btn"
                                buttonClass={btn('ghost') + ' w-full justify-center'} testId="watch-a-video" />
        </div>
    );
}

const OVERVIEW_BANDS = [
    { band: 'mastered', bar: 'bg-emerald' },
    { band: 'learning', bar: 'bg-accent' },
    { band: 'weak', bar: 'bg-rose' },
    { band: 'unknown', bar: 'bg-white/20' },
];

/** Before a concept is picked: where the student stands, and where to start. */
function MapOverview({ nodes, edges, onSelect }) {
    const count = (band) => nodes.filter(n => (n.band || 'unknown') === band).length;
    const builtOn = (id) => edges.filter(e => e.source === id).length;
    // Weak concepts first (weakest first), then the untested ones most other concepts build on.
    const untested = (n) => (n.band || 'unknown') === 'unknown';
    const start = nodes.filter(n => n.band === 'weak' || untested(n))
        .sort((a, b) => untested(a) - untested(b) || (untested(a) ? 0 : (a.mastery ?? 0) - (b.mastery ?? 0)) || builtOn(b.id) - builtOn(a.id) || (a.order || 0) - (b.order || 0))
        .slice(0, 5);
    return (
        <div className="space-y-5 fade-in">
            <div>
                <h2 id="concept-help-h" className="font-display text-xl font-semibold">{t('learner.overview.title')}</h2>
                <p className="text-sm text-ink-muted mt-1">{t('learner.overview.count', { count: nodes.length })}</p>
            </div>
            <div>
                <div className="flex h-2.5 rounded-full overflow-hidden gap-0.5 bg-white/5" aria-hidden="true">
                    {OVERVIEW_BANDS.map(({ band, bar }) => count(band) > 0 && (
                        <span key={band} className={bar} style={{ width: `${(count(band) / nodes.length) * 100}%` }} />
                    ))}
                </div>
                <ul className="grid grid-cols-2 gap-x-3 gap-y-1.5 mt-3 text-sm">
                    {OVERVIEW_BANDS.map(({ band }) => (
                        <li key={band} className="flex items-center justify-between gap-2">
                            <BandBadge band={band} /><span className="font-semibold tabular-nums">{count(band)}</span>
                        </li>
                    ))}
                </ul>
            </div>
            {start.length > 0 && (
                <section aria-labelledby="overview-start-h">
                    <h3 id="overview-start-h" className={LABEL}>{t('learner.overview.startWith')}</h3>
                    <ul className="space-y-1.5">
                        {start.map(n => (
                            <li key={n.id}>
                                <button type="button" onClick={() => onSelect(n.id)}
                                        className="w-full flex items-center justify-between gap-3 px-3 py-2 rounded-xl bg-white/5 hover:bg-white/10 border border-white/5 hover:border-accent/30 text-left text-sm transition">
                                    <span className="min-w-0">
                                        <span className="block font-medium truncate">{n.name}</span>
                                        {builtOn(n.id) > 0 && <span className="block text-[11px] text-ink-muted">{t('learner.overview.builtOn', { count: builtOn(n.id) })}</span>}
                                    </span>
                                    {untested(n)
                                        ? <span className="shrink-0 text-[11px] text-ink-muted" data-testid="start-untested">{t('learner.band.unknown')}</span>
                                        : <span className="shrink-0 font-mono text-xs text-rose-soft">{pctText(n.mastery)}</span>}
                                </button>
                            </li>
                        ))}
                    </ul>
                </section>
            )}
            <details className="text-sm text-ink-muted group">
                <summary className="cursor-pointer select-none text-ink font-medium inline-flex items-center gap-1.5">
                    <i className="bi bi-info-circle" aria-hidden="true" />{t('learner.map.helpTitle')}
                </summary>
                <div className="space-y-2 mt-2">
                    <p>{t('learner.map.helpSelect')}</p>
                    <p>{t('learner.map.helpMastery')}</p>
                </div>
            </details>
        </div>
    );
}

function ConceptTable({ nodes, edges, selectedId, onSelect }) {
    const names = Object.fromEntries(nodes.map(n => [n.id, n.name]));
    const needs = (id) => edges.filter(e => e.target === id).map(e => names[e.source]).filter(Boolean);
    return (
        <div className="overflow-x-auto">
            <table className="w-full text-sm">
                <caption className="sr-only">{t('learner.list.caption')}</caption>
                <thead>
                    <tr className="text-left text-xs text-ink-muted border-b border-white/10">
                        <th scope="col" className="py-2 pr-3 font-medium">{t('learner.list.concept')}</th>
                        <th scope="col" className="py-2 pr-3 font-medium">{t('learner.list.mastery')}</th>
                        <th scope="col" className="py-2 pr-3 font-medium hidden sm:table-cell">{t('learner.list.needs')}</th>
                        <th scope="col" className="py-2 font-medium text-right">{t('learner.list.items')}</th>
                    </tr>
                </thead>
                <tbody>
                    {nodes.map(n => (
                        <tr key={n.id} className={`border-b border-white/5 ${n.id === selectedId ? 'bg-accent/5' : ''}`}>
                            <th scope="row" className="py-2 pr-3 font-normal text-left">
                                <button type="button" onClick={() => onSelect(n.id)} aria-pressed={n.id === selectedId} className="text-left hover:text-accent font-medium">{n.name}</button>
                            </th>
                            <td className="py-2 pr-3 whitespace-nowrap">{n.band !== 'unknown' && <span className="font-mono text-xs mr-2">{pctText(n.mastery)}</span>}<BandBadge band={n.band} /></td>
                            <td className="py-2 pr-3 text-ink-muted hidden sm:table-cell">{needs(n.id).join(', ') || '—'}</td>
                            <td className="py-2 text-right text-ink-muted whitespace-nowrap">{n.questions} · {n.flashcards}</td>
                        </tr>
                    ))}
                </tbody>
            </table>
            <p className="text-[11px] text-ink-muted mt-2">{t('learner.list.itemsHint')}</p>
        </div>
    );
}

export function ConceptMapPage() {
    const [courses, setCourses] = useState(null);
    const [courseId, setCourseId] = useState(() => hashParams().get('course') || '');
    const [selectedId, setSelectedId] = useState(() => Number(hashParams().get('concept')) || null);
    // Phones open on the list: a deep prerequisite graph squeezed into a phone's width reads badly.
    const [view, setView] = useState(() => (typeof window !== 'undefined' && window.matchMedia && window.matchMedia('(max-width: 639px)').matches ? 'list' : 'map'));
    const [data, setData] = useState(null);
    const [diagnosis, setDiagnosis] = useState(null);
    const [failed, setFailed] = useState(false);
    const [rebuilding, setRebuilding] = useState(false);

    useEffect(() => {
        getAll('/courses/').then(list => {
            setCourses(list);
            if (!courseId && list.length) setCourseId(String((list.find(c => (c.document_count || 0) > 0) || list[0]).id));
        }).catch(() => setCourses([]));
    }, []); // eslint-disable-line react-hooks/exhaustive-deps

    const load = useCallback((quiet) => {
        if (!courseId) return Promise.resolve(null);
        if (!quiet) { setData(null); setFailed(false); }
        const q = encodeURIComponent(courseId);
        return Promise.all([API.get(`/learner/map/?course=${q}`), API.get(`/learner/diagnosis/?course=${q}`).catch(() => null)])
            .then(([map, diag]) => { setData(map); setDiagnosis(diag); return map; })
            .catch(() => { setFailed(true); return null; });
    }, [courseId]);

    useEffect(() => { load(false); }, [load]);
    useEffect(() => { if (courseId) setHashParams({ course: courseId, concept: selectedId }); }, [courseId, selectedId]);

    // While the map is being built, check again every few seconds.
    useEffect(() => {
        if (!data || data.status !== 'building') return undefined;
        const timer = setInterval(() => { load(true); }, 3000);
        return () => clearInterval(timer);
    }, [data, load]);

    const rebuild = async () => {
        setRebuilding(true);
        try { await API.post('/learner/rebuild/', { course: courseId }); await load(true); }
        catch (e) { ui.toast(e.message, 'error'); }
        finally { setRebuilding(false); }
    };

    const header = (
        <header>
            <p className={EYEBROW}>{t('common.knowledgeMap')}</p>
            <h1 className={H1}>{t('learner.map.title')}</h1>
            <p className="text-ink-muted mt-2">{t('learner.map.subtitle')}</p>
        </header>
    );
    if (courses === null) return <div className="space-y-6">{header}<LoadingSkeleton /></div>;
    if (!courses.length) return <div className="space-y-6">{header}<EmptyState icon="bi-diagram-3" title={t('learner.map.noCourses')} desc={t('learner.map.noCoursesDesc')} action={<a href="#/courses" className={btn('primary')}>{t('learner.map.goToCourses')}</a>} /></div>;

    const nodes = (data && data.nodes) || [];
    const edges = (data && data.edges) || [];
    const cause = diagnosis && diagnosis.root_causes && diagnosis.root_causes[0];
    const step = diagnosis && diagnosis.next_step;
    const select = (id) => setSelectedId(prev => (prev === id ? null : id));

    return (
        <div className="space-y-6">
            {header}
            <div className="flex flex-col sm:flex-row sm:items-end gap-3">
                <div className="sm:w-72">
                    <label htmlFor="cm-course" className={LABEL}>{t('learner.map.course')}</label>
                    <select id="cm-course" value={courseId} onChange={e => { setSelectedId(null); setCourseId(e.target.value); }} className={FIELD}>
                        {courses.map(c => <option key={c.id} value={c.id}>{c.code ? `${c.code} · ${c.title}` : c.title}</option>)}
                    </select>
                </div>
                <div className="flex items-center gap-2 sm:ml-auto">
                    <Tabs value={view} onChange={setView} label={t('learner.map.viewLabel')}
                          tabs={[{ id: 'map', icon: 'bi-diagram-3', label: t('learner.map.mapView') }, { id: 'list', icon: 'bi-list-ul', label: t('learner.map.listView') }]} />
                    {data && nodes.length > 0 && (
                        <button type="button" onClick={rebuild} disabled={rebuilding || data.status === 'building'} className={btn('ghost', 'sm')}>
                            <i className="bi bi-arrow-repeat" aria-hidden="true" />{t('learner.map.rebuild')}
                        </button>
                    )}
                </div>
            </div>

            {failed && <EmptyState icon="bi-exclamation-circle" title={t('learner.map.couldNotLoad')} action={<button type="button" onClick={() => load(false)} className={btn('primary')}>{t('common.reload')}</button>} />}
            {!failed && !data && <LoadingSkeleton />}
            {data && data.status === 'building' && (
                <p className="glass rounded-2xl p-4 text-sm flex items-center gap-3" role="status">
                    <span className="w-4 h-4 rounded-full border-2 border-accent border-t-transparent animate-spin" aria-hidden="true" />{t('learner.map.building')}
                </p>
            )}
            {data && data.status === 'failed' && (
                <p className="glass rounded-2xl p-4 text-sm text-rose" role="status">{t('learner.map.failed')}</p>
            )}
            {data && !nodes.length && data.status !== 'building' && (
                <EmptyState icon="bi-diagram-3" title={t('learner.map.empty')} desc={t('learner.map.emptyDesc')}
                            action={<a href={`#/courses/${courseId}`} className={btn('primary')}>{t('learner.map.openCourse')}</a>} />
            )}

            {data && nodes.length > 0 && (
                <>
                    {cause ? <RootCauseCard cause={cause} courseId={courseId} headingId="map-root-cause-h" /> : step && (
                        <p className="glass rounded-2xl p-4 text-sm">
                            <i className="bi bi-signpost-2 text-accent mr-2" aria-hidden="true" />
                            {t('learner.map.nextStep', { name: <button type="button" className="font-semibold text-accent hover:underline" onClick={() => setSelectedId(step.id)}>{step.name}</button> })}
                        </p>
                    )}
                    <div className="grid grid-cols-1 xl:grid-cols-[minmax(0,1fr)_320px] gap-4">
                        <section className="glass rounded-3xl p-3 md:p-4 min-w-0" aria-label={t('learner.map.mapRegion')}>
                            {view === 'map'
                                ? <ConceptGraph nodes={nodes} edges={edges} selectedId={selectedId} onSelect={select} label={t('learner.map.mapLabel', { count: nodes.length })} />
                                : <ConceptTable nodes={nodes} edges={edges} selectedId={selectedId} onSelect={select} />}
                            <div className="px-2 pt-3 border-t border-white/5 mt-2 flex flex-col gap-2">
                                <Legend />
                                <p className="text-[11px] text-ink-muted">
                                    {t('learner.map.builtBy', { method: t(data.method === 'llm' ? 'learner.method.llm' : 'learner.method.heuristic'), count: nodes.length, edges: edges.length })}
                                    {data.built_at ? ' · ' + fmtDate(data.built_at) : ''}
                                </p>
                            </div>
                        </section>
                        <aside className="glass rounded-3xl p-5" aria-labelledby={selectedId ? 'concept-panel-h' : 'concept-help-h'}>
                            {selectedId
                                ? <ConceptPanel key={selectedId} conceptId={selectedId} onSelect={setSelectedId} onClose={() => setSelectedId(null)} />
                                : <MapOverview nodes={nodes} edges={edges} onSelect={setSelectedId} />}
                        </aside>
                    </div>
                </>
            )}
        </div>
    );
}
