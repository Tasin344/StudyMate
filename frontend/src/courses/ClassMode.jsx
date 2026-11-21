// Class mode (apps/courses/access.py): the owner shares a course with a code;
// classmates join, read the material and keep their own progress.
import React, { useEffect, useState } from 'react';
import { Modal, btn, ui } from '../components/ui';
import { API } from '../lib/api';
import { fmtNum, t } from '../lib/i18n';

/** Course card / header badge: "Class · <owner>" for members, "Shared · n" for owners. */
export function ClassBadge({ course, className = '' }) {
    if (!course) return null;
    if (course.role === 'member') {
        return <span className={`inline-flex items-center gap-1 text-[11px] font-medium px-2 py-0.5 rounded-full bg-violet/15 text-violet ${className}`}><i className="bi bi-people" aria-hidden="true" />{t('classes.badgeMember', { owner: course.owner_name })}</span>;
    }
    if (course.join_code) {
        return <span className={`inline-flex items-center gap-1 text-[11px] font-medium px-2 py-0.5 rounded-full bg-emerald/15 text-emerald ${className}`}><i className="bi bi-share" aria-hidden="true" />{t('classes.badgeOwner', { count: course.member_count || 0 })}</span>;
    }
    return null;
}

/** Join with a code (courses list). ``onJoined(course)``. */
export function JoinClassModal({ onClose, onJoined }) {
    const [code, setCode] = useState('');
    const [busy, setBusy] = useState(false);
    const [error, setError] = useState('');
    const submit = async (e) => {
        e.preventDefault();
        setBusy(true); setError('');
        try {
            const course = await API.post('/classes/join/', { code });
            ui.toast(t('classes.joined', { code: course.code }), 'success');
            onJoined(course);
        } catch (err) { setError(err.message || t('classes.joinFailed')); }
        finally { setBusy(false); }
    };
    return (
        <Modal title={t('classes.joinTitle')} onClose={onClose} width="max-w-md">
            <form onSubmit={submit} className="space-y-4">
                <p className="text-sm text-ink-muted">{t('classes.joinHelp')}</p>
                <label className="block text-sm">
                    <span className="block text-ink-muted mb-1">{t('classes.codeLabel')}</span>
                    <input value={code} onChange={e => setCode(e.target.value.toUpperCase())} maxLength={12} autoFocus autoComplete="off" spellCheck={false}
                           placeholder="ABCD2345" aria-describedby={error ? 'join-error' : undefined}
                           className="w-full bg-white/5 border border-white/10 rounded-xl px-3 py-2.5 font-mono text-lg tracking-[0.3em] uppercase" />
                </label>
                {error && <p id="join-error" role="alert" className="text-sm text-rose-soft">{error}</p>}
                <div className="flex justify-end gap-2">
                    <button type="button" onClick={onClose} className={btn('ghost')}>{t('common.cancel')}</button>
                    <button type="submit" disabled={busy || code.replace(/[\s-]/g, '').length < 8} className={btn('primary')}>
                        {busy ? <span className="spinner" aria-hidden="true" /> : <i className="bi bi-box-arrow-in-right" aria-hidden="true" />}{t('classes.join')}
                    </button>
                </div>
            </form>
        </Modal>
    );
}

/** Owner: share the course, show the code, members, new code, stop sharing. ``onChange(patch)``. */
export function ClassShareModal({ course, onClose, onChange }) {
    const [code, setCode] = useState(course.join_code);
    const [members, setMembers] = useState(null);
    const [busy, setBusy] = useState('');
    const url = `/courses/${course.id}/`;

    useEffect(() => {
        if (!code) { setMembers([]); return; }
        API.get(`${url}members/`).then(d => setMembers(d.results || [])).catch(() => setMembers([]));
    }, [code, url]);

    const share = async () => {
        setBusy('share');
        try { const d = await API.post(`${url}sharing/`); setCode(d.join_code); onChange({ join_code: d.join_code }); }
        catch (e) { ui.toast(e.message, 'error'); }
        finally { setBusy(''); }
    };
    const newCode = async () => {
        const ok = await ui.confirm({ title: t('classes.newCodeTitle'), body: t('classes.newCodeBody'), confirmLabel: t('classes.newCode') });
        if (ok) share();
    };
    const stop = async () => {
        const ok = await ui.confirm({ title: t('classes.stopTitle'), body: t('classes.stopBody', { count: (members || []).length }), confirmLabel: t('classes.stop'), danger: true });
        if (!ok) return;
        setBusy('stop');
        try { await API.delete(`${url}sharing/`); setCode(null); setMembers([]); onChange({ join_code: null, member_count: 0 }); }
        catch (e) { ui.toast(e.message, 'error'); }
        finally { setBusy(''); }
    };
    const remove = async (m) => {
        const ok = await ui.confirm({ title: t('classes.removeTitle', { name: m.name }), body: t('classes.removeBody'), confirmLabel: t('common.remove'), danger: true });
        if (!ok) return;
        try {
            await API.delete(`${url}members/${m.id}/`);
            const rest = members.filter(x => x.id !== m.id);
            setMembers(rest); onChange({ member_count: rest.length });
        } catch (e) { ui.toast(e.message, 'error'); }
    };
    const copy = async () => {
        try { await navigator.clipboard.writeText(code); ui.toast(t('classes.copied'), 'success'); }
        catch { ui.toast(code, 'info'); }
    };

    return (
        <Modal title={t('classes.shareTitle', { code: course.code })} onClose={onClose} width="max-w-lg">
            {!code ? (
                <div className="space-y-4">
                    <p className="text-sm">{t('classes.shareIntro')}</p>
                    <ul className="text-sm text-ink-muted space-y-1.5">
                        <li className="flex gap-2"><i className="bi bi-check2 text-emerald" aria-hidden="true" />{t('classes.ruleRead')}</li>
                        <li className="flex gap-2"><i className="bi bi-check2 text-emerald" aria-hidden="true" />{t('classes.rulePrivate')}</li>
                        <li className="flex gap-2"><i className="bi bi-check2 text-emerald" aria-hidden="true" />{t('classes.ruleOwner')}</li>
                    </ul>
                    <button type="button" onClick={share} disabled={!!busy} className={btn('primary')} data-testid="class-share">
                        {busy ? <span className="spinner" aria-hidden="true" /> : <i className="bi bi-share" aria-hidden="true" />}{t('classes.share')}
                    </button>
                </div>
            ) : (
                <div className="space-y-5">
                    <div className="rounded-2xl bg-white/5 border border-white/10 p-4 text-center">
                        <p className="text-xs text-ink-muted mb-2">{t('classes.codeIntro')}</p>
                        <p className="font-mono text-3xl tracking-[0.35em] font-semibold text-accent" data-testid="class-code">{code}</p>
                        <button type="button" onClick={copy} className={btn('ghost', 'sm') + ' mt-3'}><i className="bi bi-clipboard" aria-hidden="true" />{t('classes.copy')}</button>
                    </div>
                    <section aria-labelledby="class-members-h">
                        <h3 id="class-members-h" className="text-sm font-medium mb-2">{t('classes.members', { count: (members || []).length })}</h3>
                        {members === null ? <p className="text-sm text-ink-muted">…</p> : members.length === 0 ? (
                            <p className="text-sm text-ink-muted">{t('classes.noMembers')}</p>
                        ) : (
                            <ul className="max-h-48 overflow-y-auto space-y-1">
                                {members.map(m => (
                                    <li key={m.id} className="flex items-center justify-between gap-2 rounded-xl bg-white/5 px-3 py-1.5 text-sm">
                                        <span className="truncate">{m.name}</span>
                                        <button type="button" onClick={() => remove(m)} className="text-xs text-ink-muted hover:text-rose" aria-label={t('classes.removeTitle', { name: m.name })}>{t('common.remove')}</button>
                                    </li>
                                ))}
                            </ul>
                        )}
                        <p className="text-xs text-ink-muted mt-2">{t('classes.privacy')}</p>
                    </section>
                    <div className="flex flex-wrap gap-2 justify-between">
                        <button type="button" onClick={newCode} disabled={!!busy} className={btn('ghost', 'sm')}><i className="bi bi-arrow-repeat" aria-hidden="true" />{t('classes.newCode')}</button>
                        <button type="button" onClick={stop} disabled={!!busy} className={btn('subtle', 'sm') + ' text-rose'}><i className="bi bi-x-circle" aria-hidden="true" />{t('classes.stop')}</button>
                    </div>
                </div>
            )}
        </Modal>
    );
}

/** Member: who shared it, how many study it, leave. */
export function MemberBar({ course, onLeft }) {
    const others = Math.max(0, (course.member_count || 1) - 1);  // the classmates besides you
    const leave = async () => {
        const ok = await ui.confirm({ title: t('classes.leaveTitle', { code: course.code }), body: t('classes.leaveBody'), confirmLabel: t('classes.leave'), danger: true });
        if (!ok) return;
        try { await API.post(`/courses/${course.id}/leave/`); ui.toast(t('classes.left', { code: course.code }), 'success'); onLeft(); }
        catch (e) { ui.toast(e.message, 'error'); }
    };
    return (
        <div className="rounded-2xl bg-violet/10 border border-violet/20 px-4 py-3 flex flex-col sm:flex-row sm:items-center justify-between gap-3" data-testid="class-member-bar">
            <p className="text-sm"><i className="bi bi-people mr-2 text-violet" aria-hidden="true" />
                {others > 0 ? t('classes.sharedBy', { owner: course.owner_name, count: fmtNum(others) }) : t('classes.sharedByOnly', { owner: course.owner_name })}
            </p>
            <button type="button" onClick={leave} className={btn('ghost', 'sm') + ' self-start sm:self-auto'}><i className="bi bi-box-arrow-left" aria-hidden="true" />{t('classes.leave')}</button>
        </div>
    );
}
