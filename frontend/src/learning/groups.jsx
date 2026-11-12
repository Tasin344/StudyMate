// Study groups: #/groups (list, create, join) and #/groups/<id> (members,
// weekly leaderboard, shared decks and quizzes, invite code).
import React, { useCallback, useEffect, useState } from 'react';
import { AnimatedBar, EYEBROW, EmptyState, FIELD, H1, ICON_BTN, ICON_BTN_DANGER, LABEL, LoadingSkeleton, Modal, btn, fmtDate, ui } from '../components/ui';
import { API, getAll } from '../lib/api';
import { ImportControls, copyText } from './sharing';
import { t } from '../lib/i18n';

const ROLE_CHIP = 'px-2 py-0.5 rounded-md text-[11px] font-medium';
const initial = (name) => ((name || '?').trim()[0] || '?').toUpperCase();

function GroupForms({ onCreated, onJoined }) {
    const [name, setName] = useState('');
    const [code, setCode] = useState('');
    const [busy, setBusy] = useState('');

    const create = async (e) => {
        e.preventDefault();
        if (!name.trim()) return;
        setBusy('create');
        try { const g = await API.post('/groups/', { name: name.trim() }); if (g) { setName(''); onCreated(g); } }
        catch (err) { ui.toast(err.message, 'error'); }
        finally { setBusy(''); }
    };
    const join = async (e) => {
        e.preventDefault();
        if (!code.trim()) return;
        setBusy('join');
        try { const g = await API.post('/groups/join/', { code: code.trim() }); if (g) { setCode(''); onJoined(g); } }
        catch (err) { ui.toast(err.message, 'error'); }
        finally { setBusy(''); }
    };

    return (
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            <form onSubmit={create} className="glass rounded-3xl p-5 space-y-3">
                <div>
                    <label htmlFor="group-name" className={LABEL}>{t('groups.newGroup')}</label>
                    <input id="group-name" value={name} maxLength={80} onChange={e => setName(e.target.value)} placeholder={t('groups.eGCse401ExamCrew')} className={FIELD} />
                </div>
                <button type="submit" disabled={!name.trim() || busy === 'create'} className={btn('primary', 'sm')}>
                    {busy === 'create' ? <span className="spinner" aria-hidden="true" /> : <i className="bi bi-plus-lg" aria-hidden="true" />}{t('groups.createGroup')}
                </button>
            </form>
            <form onSubmit={join} className="glass rounded-3xl p-5 space-y-3">
                <div>
                    <label htmlFor="group-code" className={LABEL}>{t('groups.joinWithAnInviteCode')}</label>
                    <input id="group-code" value={code} maxLength={32} onChange={e => setCode(e.target.value.toUpperCase())} placeholder={t('groups.n8CharacterCode')} autoCapitalize="characters" autoComplete="off" spellCheck={false} className={FIELD + ' font-mono tracking-widest'} />
                </div>
                <button type="submit" disabled={!code.trim() || busy === 'join'} className={btn('ghost', 'sm')}>
                    {busy === 'join' ? <span className="spinner" aria-hidden="true" /> : <i className="bi bi-box-arrow-in-right" aria-hidden="true" />}{t('groups.joinGroup')}
                </button>
            </form>
        </div>
    );
}

export function GroupsPage() {
    const [groups, setGroups] = useState(null);
    const load = useCallback(() => API.get('/groups/').then(g => setGroups(Array.isArray(g) ? g : [])).catch(() => setGroups([])), []);
    useEffect(() => { load(); }, [load]);

    const opened = (g, verb) => { ui.toast(`${verb} ${g.name}.`, 'success'); window.location.hash = `#/groups/${g.id}`; };

    return (
        <div className="space-y-6 page-enter">
            <header>
                <p className={EYEBROW}>{t('common.studyGroups')}</p>
                <h1 className={H1}>{t('groups.studyTogether')}</h1>
                <p className="text-ink-muted mt-2">{t('groups.shareDecksAndQuizzesWith')}</p>
            </header>
            <GroupForms onCreated={g => opened(g, t('groups.created'))} onJoined={g => opened(g, t('groups.joined'))} />
            {groups === null ? <LoadingSkeleton /> : groups.length === 0 ? (
                <EmptyState icon="bi-people" title={t('groups.noGroupsYet')} desc={t('groups.createOneAndSendIts')} />
            ) : (
                <section aria-labelledby="my-groups">
                    <h2 id="my-groups" className="font-display text-xl font-semibold mb-3">{t('groups.yourGroups')}</h2>
                    <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4 stagger">
                        {groups.map((g, i) => (
                            <a key={g.id} href={`#/groups/${g.id}`} style={{ '--i': i }} className="glass rounded-3xl p-5 flex items-center gap-4 lift">
                                <span className="w-12 h-12 shrink-0 rounded-2xl bg-violet/15 text-violet flex items-center justify-center font-display text-xl font-semibold" aria-hidden="true">{initial(g.name)}</span>
                                <span className="flex-1 min-w-0">
                                    <span className="block font-display text-lg font-semibold leading-snug truncate">{g.name}</span>
                                    <span className="block text-xs text-ink-muted mt-0.5">{t('groups.countMembersSinceDate', { count: g.member_count, date: fmtDate(g.created_at) })}</span>
                                </span>
                                {g.is_owner && <span className={`${ROLE_CHIP} bg-accent/10 text-accent`}>{t('groups.owner')}</span>}
                                <i className="bi bi-chevron-right text-ink-muted" aria-hidden="true" />
                            </a>
                        ))}
                    </div>
                </section>
            )}
        </div>
    );
}

function ShareIntoGroupModal({ groupId, onClose, onShared }) {
    const [items, setItems] = useState(null);
    const [choice, setChoice] = useState('');
    const [busy, setBusy] = useState(false);

    useEffect(() => {
        let alive = true;
        Promise.all([getAll('/quizzes/').catch(() => []), getAll('/decks/').catch(() => [])]).then(([quizzes, decks]) => {
            if (!alive) return;
            const list = quizzes.map(q => ({ key: `quiz:${q.id}`, label: t('groups.quizOption', { title: q.course_code ? q.course_code + ' · ' + q.title : q.title }) }))
                .concat(decks.map(d => ({ key: `deck:${d.id}`, label: t('groups.deckOption', { title: d.course_code ? d.course_code + ' · ' + d.title : d.title }) })));
            setItems(list);
            if (list.length) setChoice(list[0].key);
        });
        return () => { alive = false; };
    }, []);

    const submit = async (e) => {
        e.preventDefault();
        const [kind, id] = choice.split(':');
        setBusy(true);
        try { await API.post(`/groups/${groupId}/shares/`, { kind, id }); ui.toast(t('groups.sharedWithTheGroup'), 'success'); onShared(); onClose(); }
        catch (err) { ui.toast(err.message, 'error'); }
        finally { setBusy(false); }
    };

    return (
        <Modal title={t('groups.shareWithTheGroup')} onClose={onClose} width="max-w-lg">
            {items === null ? <div className="h-12 rounded-xl bg-white/5 animate-pulse" aria-busy="true" aria-label={t('groups.loadingYourQuizzesAndDecks')} /> : items.length === 0 ? (
                <p className="text-sm text-ink-muted">{t('groups.youHaveNoQuizzesOr')}</p>
            ) : (
                <form onSubmit={submit} className="space-y-4">
                    <div>
                        <label htmlFor="group-share-item" className={LABEL}>{t('groups.quizOrDeck')}</label>
                        <select id="group-share-item" value={choice} onChange={e => setChoice(e.target.value)} className={FIELD}>
                            {items.map(it => <option key={it.key} value={it.key}>{it.label}</option>)}
                        </select>
                        <p className="text-xs text-ink-muted mt-2">{t('groups.membersCanPreviewItAnd')}</p>
                    </div>
                    <div className="flex gap-3">
                        <button type="button" onClick={onClose} className={btn('ghost') + ' flex-1'}>{t('common.cancel')}</button>
                        <button type="submit" disabled={busy} className={btn('primary') + ' flex-1'}>{busy ? t('groups.sharing') : t('groups.share')}</button>
                    </div>
                </form>
            )}
        </Modal>
    );
}

function Leaderboard({ board }) {
    if (!board) return <div className="h-40 rounded-3xl bg-white/5 animate-pulse" aria-busy="true" aria-label={t('groups.loadingTheLeaderboard')} />;
    const top = Math.max(1, ...board.rows.map(r => r.points));
    return (
        <section className="glass rounded-3xl p-5" aria-labelledby="leaderboard-title">
            <div className="flex items-baseline justify-between gap-3 mb-4">
                <h2 id="leaderboard-title" className="font-display text-xl font-semibold">{t('groups.thisWeek')}</h2>
                <span className="text-xs text-ink-muted">{t('groups.sinceMondayQuizQuizPoints', { quiz_points: board.quiz_points })}</span>
            </div>
            <ol className="space-y-3">
                {board.rows.map(r => (
                    <li key={r.user_id} className="flex items-center gap-3">
                        <span className={`w-7 text-center font-mono text-sm ${r.rank === 1 && r.points ? 'text-accent' : 'text-ink-muted'}`}>{r.rank === 1 && r.points ? <i className="bi bi-trophy-fill" aria-label={t('groups.firstPlace')} /> : r.rank}</span>
                        <div className="flex-1 min-w-0">
                            <div className="flex items-baseline justify-between gap-2 text-sm">
                                <span className="truncate font-medium">{r.name}{r.is_me && <span className="text-ink-muted font-normal"> {t('groups.you')}</span>}</span>
                                <span className="tabular-nums text-ink-muted whitespace-nowrap">{t('common.nQuizzes', { count: r.quizzes_completed })} · {t('common.nCards', { count: r.cards_reviewed })}</span>
                            </div>
                            <div className="mt-1.5"><AnimatedBar value={(r.points / top) * 100} tone={r.is_me ? 'accent' : 'violet'} /></div>
                        </div>
                    </li>
                ))}
            </ol>
        </section>
    );
}

export function GroupDetailPage({ groupId }) {
    const [group, setGroup] = useState(null);
    const [board, setBoard] = useState(null);
    const [error, setError] = useState('');
    const [modal, setModal] = useState(null); // 'share' | {share}

    const load = useCallback(() => {
        API.get(`/groups/${groupId}/`).then(g => { if (g) setGroup(g); }).catch(e => setError(e.message));
        API.get(`/groups/${groupId}/leaderboard/`).then(b => { if (b) setBoard(b); }).catch(() => {});
    }, [groupId]);
    useEffect(() => { load(); }, [load]);

    if (error) return <EmptyState icon="bi-people" title={t('groups.groupNotFound')} desc={t('groups.youMayHaveLeftIt')} action={<a href="#/groups" className={btn('primary')}>{t('groups.yourGroups')}</a>} />;
    if (!group) return <LoadingSkeleton />;

    const copyCode = async () => {
        const ok = await copyText(group.invite_code, 'group-invite-code');
        ui.toast(ok ? t('groups.inviteCodeCopied') : t('groups.selectTheCodeAndCopy'), ok ? 'success' : 'info');
    };
    const newCode = async () => {
        const ok = await ui.confirm({ title: t('groups.makeANewInviteCode'), body: t('groups.theCurrentCodeStopsWorking'), confirmLabel: t('groups.newCode') });
        if (!ok) return;
        try { const r = await API.post(`/groups/${groupId}/regenerate-code/`); if (r) { setGroup(g => ({ ...g, invite_code: r.invite_code })); ui.toast(t('groups.newInviteCodeReady'), 'success'); } }
        catch (e) { ui.toast(e.message, 'error'); }
    };
    const removeMember = async (m) => {
        const ok = await ui.confirm({ title: t('groups.removeName', { name: m.name }), body: t('groups.theyLoseAccessToThe'), confirmLabel: t('common.remove'), danger: true });
        if (!ok) return;
        try { await API.delete(`/groups/${groupId}/members/${m.user_id}/`); ui.toast(t('groups.nameRemoved', { name: m.name }), 'success'); load(); }
        catch (e) { ui.toast(e.message, 'error'); }
    };
    const removeShare = async (s) => {
        const ok = await ui.confirm({ title: t('groups.removeFromTheGroup'), body: t('groups.titleDisappearsFromThisGroup', { title: s.title }), confirmLabel: t('common.remove'), danger: true });
        if (!ok) return;
        try { await API.delete(`/groups/${groupId}/shares/${s.id}/`); setGroup(g => ({ ...g, shares: g.shares.filter(x => x.id !== s.id) })); }
        catch (e) { ui.toast(e.message, 'error'); }
    };
    const leave = async () => {
        const body = group.is_owner && group.member_count > 1 ? t('groups.ownershipPassesToTheMember') : group.member_count === 1 ? t('groups.youAreTheLastMember') : t('groups.youCanRejoinLaterWith');
        const ok = await ui.confirm({ title: t('groups.leaveName', { name: group.name }), body, confirmLabel: t('common.leave'), danger: true });
        if (!ok) return;
        try { await API.post(`/groups/${groupId}/leave/`); ui.toast(t('groups.youLeftName', { name: group.name }), 'success'); window.location.hash = '#/groups'; }
        catch (e) { ui.toast(e.message, 'error'); }
    };
    const destroy = async () => {
        const ok = await ui.confirm({ title: t('groups.deleteName', { name: group.name }), body: t('groups.theGroupItsMembersList'), confirmLabel: t('groups.deleteGroup'), danger: true });
        if (!ok) return;
        try { await API.delete(`/groups/${groupId}/`); ui.toast(t('groups.groupDeleted'), 'success'); window.location.hash = '#/groups'; }
        catch (e) { ui.toast(e.message, 'error'); }
    };

    return (
        <div className="space-y-6 page-enter">
            <div>
                <a href="#/groups" className="text-sm text-ink-muted hover:text-ink transition inline-flex items-center gap-2 mb-4"><i className="bi bi-arrow-left" aria-hidden="true" />{t('common.studyGroups')}</a>
                <header className="flex flex-col md:flex-row md:items-end justify-between gap-4">
                    <div className="min-w-0">
                        <p className={EYEBROW}>{t('common.studyGroup')}</p>
                        <h1 className={H1 + ' break-words'}>{group.name}</h1>
                        <p className="text-ink-muted mt-2">{t('groups.memberCount', { count: group.member_count })}{group.is_owner ? ' · ' + t('groups.youAreTheOwner') : ''}</p>
                    </div>
                    <button type="button" onClick={() => setModal('share')} className={btn('primary') + ' self-start md:self-auto'}><i className="bi bi-share" aria-hidden="true" />{t('groups.shareAQuizOrDeck')}</button>
                </header>
            </div>

            <div className="grid grid-cols-1 lg:grid-cols-[minmax(0,1fr)_340px] gap-6 items-start">
                <div className="space-y-6 min-w-0">
                    <Leaderboard board={board} />
                    <section aria-labelledby="shared-title">
                        <h2 id="shared-title" className="font-display text-xl font-semibold mb-3">{t('groups.sharedWithTheGroup2')}</h2>
                        {group.shares.length === 0 ? (
                            <EmptyState icon="bi-share" title={t('groups.nothingSharedYet')} desc={t('groups.shareAQuizOrFlashcard')} />
                        ) : (
                            <div className="space-y-3 stagger">
                                {group.shares.map((s, i) => (
                                    <div key={s.id} style={{ '--i': i }} className="glass rounded-2xl p-4 group">
                                        <div className="flex items-start gap-3">
                                            <span className="w-10 h-10 shrink-0 rounded-xl bg-accent/10 text-accent flex items-center justify-center"><i className={`bi ${s.kind === 'deck' ? 'bi-layers' : 'bi-patch-question'}`} aria-hidden="true" /></span>
                                            <div className="flex-1 min-w-0">
                                                <a href={`#/shared/${s.token}`} className="font-medium hover:text-accent transition break-words">{s.title}</a>
                                                <p className="text-xs text-ink-muted mt-0.5">{t('groups.sharedMeta', { items: s.kind === 'deck' ? t('common.nCards', { count: s.item_count }) : t('common.nQuestions', { count: s.item_count }), who: s.shared_by_me ? t('groups.you') : s.shared_by_name, date: fmtDate(s.created_at) })}</p>
                                            </div>
                                            <button type="button" onClick={() => setModal({ share: s })} className={btn('subtle', 'sm') + ' shrink-0'}><i className="bi bi-box-arrow-in-down" aria-hidden="true" />{t('common.import')}</button>
                                            {(s.shared_by_me || group.is_owner) && <button type="button" onClick={() => removeShare(s)} aria-label={t('groups.removeTitleFromTheGroup', { title: s.title })} className={ICON_BTN_DANGER + ' hover-reveal'}><i className="bi bi-x-lg" /></button>}
                                        </div>
                                    </div>
                                ))}
                            </div>
                        )}
                    </section>
                </div>

                <aside className="space-y-6">
                    <section className="glass rounded-3xl p-5" aria-labelledby="invite-title">
                        <h2 id="invite-title" className={LABEL}>{t('groups.inviteCode')}</h2>
                        <div className="flex items-center gap-2">
                            <input id="group-invite-code" readOnly value={group.invite_code} onFocus={e => e.target.select()} aria-label={t('groups.inviteCode')}
                                   className="flex-1 min-w-0 bg-transparent font-mono text-2xl tracking-[0.3em] text-ink focus:outline-none" />
                            <button type="button" onClick={copyCode} aria-label={t('groups.copyInviteCode')} className={ICON_BTN}><i className="bi bi-clipboard" /></button>
                            {group.is_owner && <button type="button" onClick={newCode} aria-label={t('groups.makeANewInviteCode2')} className={ICON_BTN}><i className="bi bi-arrow-repeat" /></button>}
                        </div>
                        <p className="text-xs text-ink-muted mt-2">{t('groups.classmatesEnterItUnderStudy')}</p>
                    </section>
                    <section className="glass rounded-3xl p-5" aria-labelledby="members-title">
                        <h2 id="members-title" className="font-display text-lg font-semibold mb-3">{t('groups.members')}</h2>
                        <ul className="space-y-2">
                            {group.members.map(m => (
                                <li key={m.user_id} className="flex items-center gap-3 group">
                                    <span className="w-8 h-8 shrink-0 rounded-full bg-accent/15 text-accent flex items-center justify-center text-sm font-semibold" aria-hidden="true">{initial(m.name)}</span>
                                    <span className="flex-1 min-w-0 truncate text-sm">{m.name}{m.is_me && <span className="text-ink-muted"> {t('groups.you')}</span>}</span>
                                    {m.role === 'owner' && <span className={`${ROLE_CHIP} bg-accent/10 text-accent`}>{t('groups.owner')}</span>}
                                    {group.is_owner && !m.is_me && <button type="button" onClick={() => removeMember(m)} aria-label={t('groups.removeName2', { name: m.name })} className={ICON_BTN_DANGER + ' hover-reveal'}><i className="bi bi-person-dash" /></button>}
                                </li>
                            ))}
                        </ul>
                    </section>
                    <div className="flex flex-wrap gap-2">
                        <button type="button" onClick={leave} className={btn('ghost', 'sm')}><i className="bi bi-box-arrow-right" aria-hidden="true" />{t('groups.leaveGroup')}</button>
                        {group.is_owner && <button type="button" onClick={destroy} className={btn('danger', 'sm')}><i className="bi bi-trash3" aria-hidden="true" />{t('groups.deleteGroup')}</button>}
                    </div>
                </aside>
            </div>

            {modal === 'share' && <ShareIntoGroupModal groupId={groupId} onClose={() => setModal(null)} onShared={load} />}
            {modal && modal.share && (
                <Modal title={t('groups.importTitle', { title: modal.share.title })} onClose={() => setModal(null)} width="max-w-lg">
                    <p className="text-sm text-ink-muted mb-4">{modal.share.kind === 'deck' ? t('groups.copyGoesDeck') : t('groups.copyGoes')}</p>
                    <ImportControls token={modal.share.token} kind={modal.share.kind} />
                </Modal>
            )}
        </div>
    );
}
