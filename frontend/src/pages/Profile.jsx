import React, { useState } from 'react';
import { Avatar, EYEBROW, FIELD, H1, LABEL, btn, fmtDate, ui } from '../components/ui';
import { API } from '../lib/api';
import { t, tEnum } from '../lib/i18n';

// ─── Profile ───────────────────────────────────────────────────────────────────
export const AVATAR_MAX_MB = 5;

export function ProfilePage({ user, onUpdated }) {
    const [form, setForm] = useState({
        full_name: (user && user.full_name) || '',
        email: (user && user.email) || '',
        institution: (user && user.institution) || '',
        preferred_language: (user && user.preferred_language) || 'en',
    });
    const [avatarFile, setAvatarFile] = useState(null);
    const [avatarPreview, setAvatarPreview] = useState((user && user.avatar) || null);
    const [saving, setSaving] = useState(false);
    const [error, setError] = useState('');
    const set = (k, v) => setForm(f => ({ ...f, [k]: v }));

    const pickAvatar = (e) => {
        const file = e.target.files && e.target.files[0];
        if (!file) return;
        if (!/^image\/(png|jpe?g|gif|webp)$/.test(file.type)) { ui.toast(t('profile.useAPngJpgGif'), 'error'); return; }
        if (file.size > AVATAR_MAX_MB * 1024 * 1024) { ui.toast(t('profile.imagesMustBeUnderAvatar', { AVATAR_MAX_MB }), 'error'); return; }
        setAvatarFile(file);
        const reader = new FileReader();
        reader.onload = (ev) => setAvatarPreview(ev.target.result);
        reader.readAsDataURL(file);
    };

    const submit = async (e) => {
        e.preventDefault();
        setSaving(true); setError('');
        try {
            const fd = new FormData();
            Object.entries(form).forEach(([k, v]) => fd.append(k, v));
            if (avatarFile) fd.append('avatar', avatarFile);
            const updated = await API.patchForm('/auth/profile/', fd);
            if (updated) {
                const fresh = await API.get('/auth/profile/').catch(() => null);
                if (fresh && onUpdated) onUpdated(fresh);
                setAvatarFile(null);
                ui.toast(t('profile.profileSaved'), 'success');
            }
        } catch (err) { setError(err.message); }
        finally { setSaving(false); }
    };

    return (
        <div className="max-w-3xl space-y-6">
            <header>
                <p className={EYEBROW}>{t('common.account')}</p>
                <h1 className={H1}>{t('profile.yourProfile')}</h1>
            </header>
            {error && <div className="px-4 py-3 rounded-xl bg-rose/10 border border-rose/20 text-rose text-sm" role="alert">{error}</div>}
            <form onSubmit={submit} className="glass rounded-3xl p-6 md:p-8 space-y-6">
                <div className="flex flex-col sm:flex-row sm:items-center gap-5">
                    <label className="relative w-24 h-24 rounded-full overflow-hidden bg-white/5 border-2 border-white/10 flex items-center justify-center cursor-pointer group shrink-0">
                        {avatarPreview ? <img src={avatarPreview} alt={t('profile.yourAvatar')} className="w-full h-full object-cover" /> : <Avatar user={user} size={92} />}
                        <span className="absolute inset-0 bg-black/50 opacity-0 group-hover:opacity-100 group-focus-within:opacity-100 transition flex items-center justify-center text-white"><i className="bi bi-camera text-xl" /></span>
                        <input type="file" accept="image/png,image/jpeg,image/gif,image/webp" onChange={pickAvatar} className="sr-only" aria-label={t('profile.changeProfilePicture')} />
                    </label>
                    <div>
                        <p className="font-display text-2xl font-semibold">{form.full_name || (user && user.username)}</p>
                        <p className="text-sm text-ink-muted">@{user && user.username}{user && user.date_joined ? t('profile.joinedDate', { date: fmtDate(user.date_joined, { month: 'long', year: 'numeric' }) }) : ''}</p>
                        <p className="text-xs text-ink-muted mt-1">{t('profile.clickThePhotoToChange', { AVATAR_MAX_MB })}</p>
                    </div>
                </div>
                <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                    <div><label className={LABEL} htmlFor="pf-name">{t('common.fullName')}</label><input id="pf-name" value={form.full_name} onChange={e => set('full_name', e.target.value)} className={FIELD} placeholder={t('profile.yourFullName')} /></div>
                    <div><label className={LABEL} htmlFor="pf-email">{t('common.email')}</label><input id="pf-email" type="email" value={form.email} onChange={e => set('email', e.target.value)} className={FIELD} placeholder={t('common.youExampleCom')} /></div>
                    <div><label className={LABEL} htmlFor="pf-inst">{t('common.institution')}</label><input id="pf-inst" value={form.institution} onChange={e => set('institution', e.target.value)} className={FIELD} placeholder={t('profile.yourSchoolOrUniversity')} /></div>
                    <div>
                        <label className={LABEL} htmlFor="pf-lang">{t('profile.tutorLanguage')}</label>
                        <select id="pf-lang" value={form.preferred_language} onChange={e => set('preferred_language', e.target.value)} className={FIELD}>
                            <option value="en">English</option>
                            <option value="bn">{t('profile.bangla')}</option>
                        </select>
                    </div>
                </div>
                <div className="flex justify-end"><button type="submit" disabled={saving} className={btn('primary')}>{saving ? t('common.saving') : t('profile.saveChanges')}</button></div>
            </form>
            <div className="grid grid-cols-3 gap-3">
                {[['bi-fire', user && user.streak_days, t('common.dayStreakLower')], ['bi-journal-bookmark', user && user.course_count, t('profile.coursesLower')], ['bi-person-badge', null, tEnum('role', (user && user.role) || 'student')]].map(([icon, v, label]) => (
                    <div key={label} className="glass rounded-2xl p-4 text-center">
                        <i className={`bi ${icon} text-accent`} />
                        {v != null && <p className="font-display text-2xl font-semibold mt-1">{v}</p>}
                        <p className={`text-xs text-ink-muted capitalize ${v == null ? 'mt-2 text-sm text-ink' : ''}`}>{label}</p>
                    </div>
                ))}
            </div>
        </div>
    );
}
