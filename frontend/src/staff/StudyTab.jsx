// Staff console - Study tab: set up the classmate study (docs/research/protocol.md),
// preview its consent text, follow enrolment by arm and stratum, attrition, the
// live aggregate results, and download the anonymised data set.
import React, { useCallback, useEffect, useState } from 'react';
import { EmptyState, FIELD, LABEL, LoadingSkeleton, Markdown, Modal, btn, ui } from '../components/ui';
import { API } from '../lib/api';
import { fmtNum, t } from '../lib/i18n';
import { ErrorNote } from './shared';

const ARMS = ['repair', 'control'];
const STRATA = ['low', 'mid', 'high'];
const EVENTS = ['repair_started', 'repair_finished', 'review', 'quiz', 'teachback'];
const STATUS_TONE = {
    draft: 'bg-white/10 text-ink-muted', recruiting: 'bg-emerald/15 text-emerald',
    running: 'bg-accent/15 text-accent', closed: 'bg-rose/15 text-rose',
};

const num = (v, digits = 1) => (v === null || v === undefined ? '—' : fmtNum(Number(v), { minimumFractionDigits: digits, maximumFractionDigits: digits }));
const meanSd = (s, digits = 1) => (s && s.mean !== null && s.mean !== undefined
    ? (s.sd !== null && s.sd !== undefined ? t('research.staff.meanSd', { mean: num(s.mean, digits), sd: num(s.sd, digits) }) : num(s.mean, digits))
    : '—');
const pValue = (p) => (p === null || p === undefined ? '—' : p < 0.001 ? t('research.staff.pTiny') : num(p, 3));
const ci = (pair) => (pair ? t('research.staff.ci', { low: num(pair[0], 2), high: num(pair[1], 2) }) : '—');

function StatusChip({ status }) {
    return <span className={`inline-flex px-2.5 py-0.5 rounded-full text-xs font-semibold ${STATUS_TONE[status] || STATUS_TONE.draft}`}>{t(`research.staff.status.${status}`)}</span>;
}

const EMPTY = {
    title: '', description: '', scope: 'codes', course_codes: '', starts_on: '', ends_on: '', duration_days: 7,
    concepts_per_test: 5, items_per_concept: 2, consent_version: '', consent_text_en: '', consent_text_bn: '',
};

function StudyForm({ study, defaults, onSaved, onClose }) {
    const [form, setForm] = useState(() => (study
        ? { ...EMPTY, ...study, course_codes: (study.course_codes || []).join(', '), starts_on: study.starts_on || '', ends_on: study.ends_on || '' }
        : { ...EMPTY, consent_version: defaults.version || '1.0', consent_text_en: defaults.en || '', consent_text_bn: defaults.bn || '' }));
    const [preview, setPreview] = useState('');
    const [busy, setBusy] = useState(false);
    const [error, setError] = useState('');
    const locked = study && study.status !== 'draft';
    const set = (key) => (e) => setForm(f => ({ ...f, [key]: e.target.value }));

    const save = async (e) => {
        e.preventDefault();
        setBusy(true);
        setError('');
        const payload = {
            title: form.title, description: form.description, starts_on: form.starts_on || null, ends_on: form.ends_on || null,
            consent_version: form.consent_version, consent_text_en: form.consent_text_en, consent_text_bn: form.consent_text_bn,
        };
        if (!locked) {
            Object.assign(payload, {
                scope: form.scope, course_codes: form.course_codes.split(',').map(c => c.trim()).filter(Boolean),
                duration_days: Number(form.duration_days), concepts_per_test: Number(form.concepts_per_test), items_per_concept: Number(form.items_per_concept),
            });
        }
        try {
            const saved = study ? await API.patch(`/research/staff/studies/${study.id}/`, payload) : await API.post('/research/staff/studies/', payload);
            ui.toast(t('research.staff.saved'), 'success');
            onSaved(saved);
        } catch (err) {
            setError(err.message || t('research.staff.saveFailed'));
            setBusy(false);
        }
    };

    return (
        <Modal title={study ? t('research.staff.editTitle') : t('research.staff.newTitle')} onClose={onClose} width="max-w-2xl">
            <form onSubmit={save} className="space-y-4">
                <div>
                    <label htmlFor="st-title" className={LABEL}>{t('research.staff.fTitle')}</label>
                    <input id="st-title" className={FIELD} value={form.title} onChange={set('title')} required maxLength={200} />
                </div>
                <div>
                    <label htmlFor="st-desc" className={LABEL}>{t('research.staff.fDescription')}</label>
                    <textarea id="st-desc" className={FIELD} rows={2} value={form.description} onChange={set('description')} />
                </div>
                {locked && <p className="text-xs text-ink-muted"><i className="bi bi-lock mr-1" aria-hidden="true" />{t('research.staff.designLocked')}</p>}
                <fieldset disabled={locked} className="grid gap-4 md:grid-cols-2">
                    <div>
                        <label htmlFor="st-scope" className={LABEL}>{t('research.staff.fScope')}</label>
                        <select id="st-scope" className={FIELD} value={form.scope} onChange={set('scope')}>
                            <option value="codes">{t('research.staff.scopeCodes')}</option>
                            <option value="any">{t('research.staff.scopeAny')}</option>
                        </select>
                    </div>
                    <div>
                        <label htmlFor="st-codes" className={LABEL}>{t('research.staff.fCodes')}</label>
                        <input id="st-codes" className={FIELD} value={form.course_codes} onChange={set('course_codes')} disabled={locked || form.scope === 'any'}
                               placeholder={t('research.staff.codesPlaceholder')} />
                    </div>
                    <div>
                        <label htmlFor="st-days" className={LABEL}>{t('research.staff.fDuration')}</label>
                        <input id="st-days" type="number" min={1} max={90} className={FIELD} value={form.duration_days} onChange={set('duration_days')} />
                    </div>
                    <div className="grid grid-cols-2 gap-3">
                        <div>
                            <label htmlFor="st-concepts" className={LABEL}>{t('research.staff.fConcepts')}</label>
                            <input id="st-concepts" type="number" min={2} max={15} className={FIELD} value={form.concepts_per_test} onChange={set('concepts_per_test')} />
                        </div>
                        <div>
                            <label htmlFor="st-items" className={LABEL}>{t('research.staff.fItems')}</label>
                            <select id="st-items" className={FIELD} value={form.items_per_concept} onChange={set('items_per_concept')}>
                                <option value={1}>{fmtNum(1)}</option>
                                <option value={2}>{fmtNum(2)}</option>
                            </select>
                        </div>
                    </div>
                </fieldset>
                <div className="grid gap-4 md:grid-cols-3">
                    <div>
                        <label htmlFor="st-start" className={LABEL}>{t('research.staff.fStarts')}</label>
                        <input id="st-start" type="date" className={FIELD} value={form.starts_on} onChange={set('starts_on')} />
                    </div>
                    <div>
                        <label htmlFor="st-end" className={LABEL}>{t('research.staff.fEnds')}</label>
                        <input id="st-end" type="date" className={FIELD} value={form.ends_on} onChange={set('ends_on')} />
                    </div>
                    <div>
                        <label htmlFor="st-version" className={LABEL}>{t('research.staff.fVersion')}</label>
                        <input id="st-version" className={FIELD} value={form.consent_version} onChange={set('consent_version')} required maxLength={20} />
                    </div>
                </div>
                {[['consent_text_en', 'st-consent-en', 'research.staff.fConsentEn'], ['consent_text_bn', 'st-consent-bn', 'research.staff.fConsentBn']].map(([key, id, label]) => (
                    <div key={key}>
                        <div className="flex items-center justify-between gap-2">
                            <label htmlFor={id} className={LABEL}>{t(label)}</label>
                            <button type="button" className="text-xs text-accent hover:underline mb-2" onClick={() => setPreview(p => (p === key ? '' : key))} aria-expanded={preview === key}>
                                {preview === key ? t('research.staff.hidePreview') : t('research.staff.preview')}
                            </button>
                        </div>
                        {preview === key
                            ? <div className="rounded-xl border border-white/10 p-4 text-sm max-h-72 overflow-y-auto"><Markdown text={form[key]} /></div>
                            : <textarea id={id} className={`${FIELD} font-mono text-xs`} rows={6} value={form[key]} onChange={set(key)} />}
                    </div>
                ))}
                <p className="text-xs text-ink-muted">{t('research.staff.versionHint')}</p>
                {error && <p role="alert" className="text-sm text-rose">{error}</p>}
                <div className="flex justify-end gap-3">
                    <button type="button" className={btn('ghost')} onClick={onClose}>{t('research.staff.cancel')}</button>
                    <button type="submit" className={btn('primary')} disabled={busy}>{busy ? t('research.staff.saving') : t('research.staff.save')}</button>
                </div>
            </form>
        </Modal>
    );
}

function Results({ study }) {
    const [data, setData] = useState(null);
    const [error, setError] = useState('');
    const load = useCallback(async () => {
        setError('');
        try {
            const [summary, people] = await Promise.all([
                API.get(`/research/staff/studies/${study.id}/results/`),
                API.get(`/research/staff/studies/${study.id}/enrollments/`),
            ]);
            setData({ summary, people: people.results || [] });
        } catch (err) { setError(err.message || t('research.staff.loadFailed')); }
    }, [study.id]);
    useEffect(() => { load(); }, [load, study.updated_at]);

    if (error) return <ErrorNote error={error} onRetry={load} />;
    if (!data) return <LoadingSkeleton />;
    const { summary, people } = data;
    const arms = summary.arms;
    const cmp = summary.comparison;
    const armName = (key) => t(`research.staff.arm.${key}`);
    return (
        <div className="space-y-5">
            <section className="glass rounded-3xl p-5" aria-labelledby="st-enrol-h">
                <div className="flex flex-wrap items-center justify-between gap-2">
                    <h3 id="st-enrol-h" className="font-display text-lg font-semibold">{t('research.staff.enrolment')}</h3>
                    <button type="button" className={btn('subtle', 'sm')} onClick={load}><i className="bi bi-arrow-clockwise" aria-hidden="true" />{t('research.staff.refresh')}</button>
                </div>
                <dl className="grid grid-cols-2 md:grid-cols-4 gap-3 mt-3">
                    {[['consented', summary.consented], ['awaiting', summary.awaiting_pretest],
                      ['completed', arms.repair.completed + arms.control.completed], ['withdrawn', arms.repair.withdrawn + arms.control.withdrawn + summary.withdrawn_before_randomisation]].map(([key, value]) => (
                        <div key={key} className="rounded-2xl bg-white/5 p-3">
                            <dt className="text-xs text-ink-muted">{t(`research.staff.count.${key}`)}</dt>
                            <dd className="font-display text-2xl font-semibold">{fmtNum(value)}</dd>
                        </div>
                    ))}
                </dl>
                <div className="overflow-x-auto mt-4">
                    <table className="w-full text-sm">
                        <caption className="sr-only">{t('research.staff.byArmCaption')}</caption>
                        <thead><tr className="text-left text-ink-muted text-xs">
                            <th scope="col" className="py-2 pr-3">{t('research.staff.colArm')}</th>
                            {STRATA.map(s => <th key={s} scope="col" className="py-2 pr-3 text-right">{t(`research.staff.stratum.${s}`)}</th>)}
                            <th scope="col" className="py-2 pr-3 text-right">{t('research.staff.colRandomised')}</th>
                            <th scope="col" className="py-2 text-right">{t('research.staff.colAttrition')}</th>
                        </tr></thead>
                        <tbody>{ARMS.map(key => (
                            <tr key={key} className="border-t border-white/5">
                                <th scope="row" className="py-2 pr-3 text-left font-medium">{armName(key)}</th>
                                {STRATA.map(s => <td key={s} className="py-2 pr-3 text-right">{fmtNum(summary.strata[s][key])}</td>)}
                                <td className="py-2 pr-3 text-right">{fmtNum(arms[key].randomised)}</td>
                                <td className="py-2 text-right">{arms[key].attrition === null ? '—' : t('research.staff.percent', { value: Math.round(arms[key].attrition * 100) })}</td>
                            </tr>
                        ))}</tbody>
                    </table>
                </div>
            </section>

            <section className="glass rounded-3xl p-5" aria-labelledby="st-results-h">
                <h3 id="st-results-h" className="font-display text-lg font-semibold">{t('research.staff.results')}</h3>
                <p className="text-xs text-ink-muted mt-1">{t('research.staff.resultsNote')}</p>
                <div className="overflow-x-auto mt-3">
                    <table className="w-full text-sm">
                        <caption className="sr-only">{t('research.staff.resultsCaption')}</caption>
                        <thead><tr className="text-left text-ink-muted text-xs">
                            <th scope="col" className="py-2 pr-3">{t('research.staff.colArm')}</th>
                            <th scope="col" className="py-2 pr-3 text-right">{t('research.staff.colN')}</th>
                            <th scope="col" className="py-2 pr-3 text-right">{t('research.staff.colPre')}</th>
                            <th scope="col" className="py-2 pr-3 text-right">{t('research.staff.colPost')}</th>
                            <th scope="col" className="py-2 pr-3 text-right">{t('research.staff.colGain')}</th>
                            <th scope="col" className="py-2 text-right">{t('research.staff.colNormGain')}</th>
                        </tr></thead>
                        <tbody>{ARMS.map(key => (
                            <tr key={key} className="border-t border-white/5">
                                <th scope="row" className="py-2 pr-3 text-left font-medium">{armName(key)}</th>
                                <td className="py-2 pr-3 text-right">{fmtNum(arms[key].completed)}</td>
                                <td className="py-2 pr-3 text-right">{meanSd(arms[key].pre)}</td>
                                <td className="py-2 pr-3 text-right">{meanSd(arms[key].post)}</td>
                                <td className="py-2 pr-3 text-right">{meanSd(arms[key].gain)}</td>
                                <td className="py-2 text-right">{meanSd(arms[key].normalised_gain, 2)}</td>
                            </tr>
                        ))}</tbody>
                    </table>
                </div>
                {cmp ? (
                    <dl className="grid gap-3 md:grid-cols-2 mt-4 text-sm">
                        <div className="rounded-2xl bg-white/5 p-3"><dt className="text-xs text-ink-muted">{t('research.staff.gainDiff')}</dt><dd className="font-semibold mt-0.5">{num(cmp.gain_difference)}</dd></div>
                        <div className="rounded-2xl bg-white/5 p-3"><dt className="text-xs text-ink-muted">{t('research.staff.effect')}</dt><dd className="font-semibold mt-0.5">{t('research.staff.effectValue', { g: num(cmp.hedges_g, 2), ci: ci(cmp.hedges_g_ci), d: num(cmp.cohen_d, 2) })}</dd></div>
                        <div className="rounded-2xl bg-white/5 p-3"><dt className="text-xs text-ink-muted">{t('research.staff.welch')}</dt><dd className="font-semibold mt-0.5">{cmp.welch ? t('research.staff.welchValue', { t: num(cmp.welch.t, 2), df: num(cmp.welch.df), p: pValue(cmp.welch.p) }) : '—'}</dd></div>
                        <div className="rounded-2xl bg-white/5 p-3"><dt className="text-xs text-ink-muted">{t('research.staff.mwu')}</dt><dd className="font-semibold mt-0.5">{cmp.mann_whitney ? t('research.staff.mwuValue', { u: num(cmp.mann_whitney.u), p: pValue(cmp.mann_whitney.p) }) : '—'}</dd></div>
                    </dl>
                ) : <p className="text-sm text-ink-muted mt-4" role="status">{t('research.staff.notEnough')}</p>}
                <h4 className="font-medium mt-5">{t('research.staff.exposure')}</h4>
                <div className="overflow-x-auto mt-2">
                    <table className="w-full text-sm">
                        <caption className="sr-only">{t('research.staff.exposureCaption')}</caption>
                        <thead><tr className="text-left text-ink-muted text-xs">
                            <th scope="col" className="py-2 pr-3">{t('research.staff.colActivity')}</th>
                            {ARMS.map(key => <th key={key} scope="col" className="py-2 pr-3 text-right">{armName(key)}</th>)}
                        </tr></thead>
                        <tbody>{EVENTS.map(kind => (
                            <tr key={kind} className="border-t border-white/5">
                                <th scope="row" className="py-2 pr-3 text-left font-normal">{t(`research.staff.event.${kind}`)}</th>
                                {ARMS.map(key => <td key={key} className="py-2 pr-3 text-right">{num(arms[key].exposure[kind])}</td>)}
                            </tr>
                        ))}</tbody>
                    </table>
                </div>
            </section>

            <section className="glass rounded-3xl p-5" aria-labelledby="st-people-h">
                <h3 id="st-people-h" className="font-display text-lg font-semibold">{t('research.staff.participants')}</h3>
                <p className="text-xs text-ink-muted mt-1">{t('research.staff.participantsNote')}</p>
                {people.length === 0 ? <p className="text-sm text-ink-muted mt-3">{t('research.staff.noParticipants')}</p> : (
                    <div className="overflow-x-auto mt-3">
                        <table className="w-full text-sm">
                            <caption className="sr-only">{t('research.staff.participants')}</caption>
                            <thead><tr className="text-left text-ink-muted text-xs">
                                <th scope="col" className="py-2 pr-3">{t('research.staff.colCode')}</th>
                                <th scope="col" className="py-2 pr-3">{t('research.staff.colArm')}</th>
                                <th scope="col" className="py-2 pr-3">{t('research.staff.colStratum')}</th>
                                <th scope="col" className="py-2 pr-3">{t('research.staff.colStatus')}</th>
                                <th scope="col" className="py-2 text-right">{t('research.staff.colEvents')}</th>
                            </tr></thead>
                            <tbody>{people.map(p => (
                                <tr key={p.participant} className="border-t border-white/5">
                                    <td className="py-2 pr-3 font-mono text-xs">{p.participant}</td>
                                    <td className="py-2 pr-3">{p.arm ? armName(p.arm) : '—'}</td>
                                    <td className="py-2 pr-3">{p.stratum ? t(`research.staff.stratum.${p.stratum}`) : '—'}</td>
                                    <td className="py-2 pr-3">{t(`research.state.${p.status}`)}</td>
                                    <td className="py-2 text-right">{fmtNum(p.events)}</td>
                                </tr>
                            ))}</tbody>
                        </table>
                    </div>
                )}
            </section>
        </div>
    );
}

function StudyDetail({ study, onChanged, onEdit, onDeleted }) {
    const [lang, setLang] = useState('en');
    const [busy, setBusy] = useState(false);
    const act = async (path, body, confirm) => {
        if (confirm && !(await ui.confirm(confirm))) return;
        setBusy(true);
        try { onChanged(await API.post(`/research/staff/studies/${study.id}/${path}`, body || {})); } catch (err) { ui.toast(err.message || t('research.staff.actionFailed'), 'error'); }
        setBusy(false);
    };
    const setStatus = (status, confirm) => act('status/', { status }, confirm);
    const remove = async () => {
        if (!(await ui.confirm({ title: t('research.staff.deleteTitle'), body: t('research.staff.deleteBody'), confirmLabel: t('research.staff.delete'), danger: true }))) return;
        try { await API.delete(`/research/staff/studies/${study.id}/`); onDeleted(study.id); } catch (err) { ui.toast(err.message || t('research.staff.actionFailed'), 'error'); }
    };
    const closeConfirm = { title: t('research.staff.closeTitle'), body: t('research.staff.closeBody'), confirmLabel: t('research.staff.close'), danger: true };
    const live = study.status === 'recruiting' || study.status === 'running';
    const scope = study.scope === 'any' ? t('research.staff.scopeAny') : (study.course_codes || []).join(', ');
    return (
        <div className="space-y-5">
            <section className="glass rounded-3xl p-5 md:p-6" aria-labelledby="st-detail-h">
                <div className="flex flex-wrap items-start justify-between gap-3">
                    <div className="min-w-0">
                        <h3 id="st-detail-h" className="font-display text-xl font-semibold">{study.title} <StatusChip status={study.status} /></h3>
                        <p className="text-sm text-ink-muted mt-1">{t('research.staff.summaryLine', { scope, days: study.duration_days, items: study.concepts_per_test * study.items_per_concept })}</p>
                        <p className="text-xs text-ink-muted mt-1">{t('research.staff.seedLine', { seed: String(study.seed), version: study.consent_version })}{study.post_test_open ? ` · ${t('research.staff.postOpen')}` : ''}</p>
                    </div>
                    <a href={`/api/research/staff/studies/${study.id}/export.csv`} className={btn('ghost', 'sm')} download>
                        <i className="bi bi-download" aria-hidden="true" />{t('research.staff.export')}
                    </a>
                </div>
                <div className="flex flex-wrap gap-2 mt-4">
                    {study.status !== 'closed' && <button type="button" className={btn('ghost', 'sm')} onClick={onEdit} disabled={busy}><i className="bi bi-pencil" aria-hidden="true" />{t('research.staff.edit')}</button>}
                    {study.status === 'draft' && <button type="button" className={btn('primary', 'sm')} onClick={() => setStatus('recruiting')} disabled={busy}><i className="bi bi-megaphone" aria-hidden="true" />{t('research.staff.open')}</button>}
                    {study.status === 'running' && <button type="button" className={btn('primary', 'sm')} onClick={() => setStatus('recruiting')} disabled={busy}>{t('research.staff.reopen')}</button>}
                    {study.status === 'recruiting' && <button type="button" className={btn('ghost', 'sm')} onClick={() => setStatus('running')} disabled={busy}>{t('research.staff.stopRecruiting')}</button>}
                    {live && !study.post_test_open && <button type="button" className={btn('ghost', 'sm')} onClick={() => act('open-post-test/')} disabled={busy}><i className="bi bi-unlock" aria-hidden="true" />{t('research.staff.openPost')}</button>}
                    {live && <button type="button" className={btn('danger', 'sm')} onClick={() => setStatus('closed', closeConfirm)} disabled={busy}>{t('research.staff.close')}</button>}
                    {study.status === 'draft' && study.enrolled === 0 && <button type="button" className={btn('danger', 'sm')} onClick={remove}><i className="bi bi-trash" aria-hidden="true" />{t('research.staff.delete')}</button>}
                </div>
            </section>
            <Results study={study} />
            <section className="glass rounded-3xl p-5" aria-labelledby="st-consent-h">
                <div className="flex flex-wrap items-center justify-between gap-2">
                    <h3 id="st-consent-h" className="font-display text-lg font-semibold">{t('research.staff.consentPreview')}</h3>
                    <div className="flex gap-1" role="group" aria-label={t('research.staff.consentLanguage')}>
                        {['en', 'bn'].map(code => (
                            <button key={code} type="button" aria-pressed={lang === code} onClick={() => setLang(code)}
                                    className={`px-3 py-1 rounded-full text-xs border ${lang === code ? 'border-accent text-accent' : 'border-white/10 text-ink-muted'}`}>
                                {t(`research.staff.lang.${code}`)}
                            </button>
                        ))}
                    </div>
                </div>
                <div className="mt-3 text-sm leading-relaxed max-h-80 overflow-y-auto" tabIndex={0} aria-label={t('research.staff.consentPreview')} lang={lang}>
                    <Markdown text={(lang === 'bn' ? study.consent_text_bn : study.consent_text_en) || ''} />
                </div>
            </section>
        </div>
    );
}

export function StudyTab() {
    const [state, setState] = useState(null);
    const [selected, setSelected] = useState(null);
    const [editing, setEditing] = useState(null);
    const [error, setError] = useState('');

    const load = useCallback(async () => {
        setError('');
        try {
            const data = await API.get('/research/staff/studies/');
            setState({ studies: data.results || [], defaults: data.consent_defaults || {} });
            setSelected(id => id || (data.results && data.results[0] ? data.results[0].id : null));
        } catch (err) { setError(err.message || t('research.staff.loadFailed')); }
    }, []);
    useEffect(() => { load(); }, [load]);

    if (error) return <ErrorNote error={error} onRetry={load} />;
    if (!state) return <LoadingSkeleton />;
    const replace = (study) => { setState(s => ({ ...s, studies: s.studies.some(x => x.id === study.id) ? s.studies.map(x => (x.id === study.id ? study : x)) : [study, ...s.studies] })); setSelected(study.id); };
    const current = state.studies.find(s => s.id === selected);
    const newButton = <button type="button" className={btn('primary', 'sm')} onClick={() => setEditing('new')}><i className="bi bi-plus-lg" aria-hidden="true" />{t('research.staff.new')}</button>;
    return (
        <div className="space-y-5">
            <div className="flex flex-wrap items-center justify-between gap-3">
                <p className="text-sm text-ink-muted max-w-2xl">{t('research.staff.intro')}</p>
                {newButton}
            </div>
            {state.studies.length === 0 ? (
                <EmptyState icon="bi-clipboard2-data" title={t('research.staff.empty')} desc={t('research.staff.emptyDesc')} action={newButton} />
            ) : (
                <>
                    <div className="flex flex-wrap gap-2" role="group" aria-label={t('research.staff.studies')}>
                        {state.studies.map(s => (
                            <button key={s.id} type="button" aria-pressed={s.id === selected} onClick={() => setSelected(s.id)}
                                    className={`inline-flex items-center gap-2 px-3 py-1.5 rounded-full text-sm border transition ${s.id === selected ? 'border-accent bg-accent/10' : 'border-white/10 hover:border-white/25'}`}>
                                <span className="truncate max-w-[14rem]">{s.title}</span><StatusChip status={s.status} />
                            </button>
                        ))}
                    </div>
                    {current && <StudyDetail key={current.id} study={current} onChanged={replace} onEdit={() => setEditing(current)}
                                             onDeleted={(id) => { const rest = state.studies.filter(x => x.id !== id); setState(s => ({ ...s, studies: rest })); setSelected(rest[0] ? rest[0].id : null); }} />}
                </>
            )}
            {editing && (
                <StudyForm study={editing === 'new' ? null : editing} defaults={state.defaults}
                           onClose={() => setEditing(null)} onSaved={(study) => { setEditing(null); replace(study); }} />
            )}
        </div>
    );
}
