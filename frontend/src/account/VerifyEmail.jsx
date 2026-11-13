import React, { useEffect, useState } from 'react';
import { BottomDock, EYEBROW, ICON_BTN, btn, ui } from '../components/ui';
import { call } from './http';
import { LegalLinks, PublicFrame } from './PublicFrame';
import { t } from '../lib/i18n';

export async function resendVerification(user) {
    try {
        const res = await call('POST', '/auth/verify-email/resend/');
        if (res && res.already_verified) ui.toast(t('verifyEmail.yourEmailAddressIsAlready'), 'success');
        else ui.toast(t('verifyEmail.verificationEmailSentToRes', { res: (res && res.email) || (user && user.email) || t('verifyEmail.yourAddress') }), 'success');
        return true;
    } catch (err) {
        ui.toast(err.message, 'error');
        return false;
    }
}

// ─── #/verify/<token> ─────────────────────────────────────────────────────────
export function VerifyEmailPage({ seg, user, setUser }) {
    const token = seg.slice(1).join('/');
    const [state, setState] = useState('checking');

    useEffect(() => {
        let alive = true;
        call('POST', '/auth/verify-email/', { token })
            .then(() => {
                if (!alive) return;
                setState('verified');
                if (user && setUser && !user.email_verified) setUser({ ...user, email_verified: true });
            })
            .catch(() => { if (alive) setState('failed'); });
        return () => { alive = false; };
        // The token is the only input; the user object changes as a result.
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [token]);

    const view = {
        checking: { icon: null, title: t('verifyEmail.verifyingYourEmail'), text: t('verifyEmail.oneMoment') },
        verified: { icon: 'bi-patch-check-fill', tone: 'bg-emerald/15 text-emerald', title: t('verifyEmail.emailVerified'), text: t('verifyEmail.thanksYourAddressIsConfirmed') },
        failed: { icon: 'bi-x-octagon', tone: 'bg-rose/15 text-rose', title: t('verifyEmail.thisLinkDidNotWork'), text: t('verifyEmail.verificationLinksExpireAfterThree') },
    }[state];

    return (
        <PublicFrame user={user}>
            <div className="glass rounded-3xl p-6 sm:p-8 text-center" role={state === 'failed' ? 'alert' : 'status'}>
                <p className={EYEBROW}>{t('verifyEmail.emailVerification')}</p>
                <div className="flex justify-center my-5">
                    {view.icon
                        ? <span className={`w-16 h-16 rounded-3xl flex items-center justify-center pop-in ${view.tone}`}><i className={`bi ${view.icon} text-3xl`} /></span>
                        : <span className="spinner" aria-hidden="true" />}
                </div>
                <h1 className="font-display text-3xl font-semibold tracking-tight">{view.title}</h1>
                <p className="text-ink-muted text-sm mt-3">{view.text}</p>
                <div className="flex flex-wrap justify-center gap-3 mt-6">
                    {state === 'verified' && <a href="#/" className={btn('primary')}>{user ? t('common.goToDashboard') : t('verifyEmail.continue')}</a>}
                    {state === 'failed' && user && !user.email_verified && (
                        <button type="button" onClick={() => resendVerification(user)} className={btn('primary')}>{t('verifyEmail.sendANewLink')}</button>
                    )}
                    {state === 'failed' && !user && <a href="#/login" className={btn('primary')}>{t('verifyEmail.signInToGetA')}</a>}
                </div>
            </div>
            {!user && <LegalLinks className="text-center mt-6" />}
        </PublicFrame>
    );
}

// ─── Global banner for signed-in, unverified users ───────────────────────────
const dismissKey = (user) => `sm_verify_banner_dismissed_${user.id}`;

export function VerifyEmailBanner({ user }) {
    const [dismissed, setDismissed] = useState(() => {
        try { return !!(user && sessionStorage.getItem(dismissKey(user))); } catch (err) { return false; }
    });
    const [busy, setBusy] = useState(false);
    const route = (window.location.hash || '').split('/')[1] || '';
    if (!user || user.email_verified !== false || dismissed || route === 'verify') return null;

    const dismiss = () => {
        try { sessionStorage.setItem(dismissKey(user), '1'); } catch (err) { /* private mode */ }
        setDismissed(true);
    };
    const resend = async () => {
        setBusy(true);
        const ok = await resendVerification(user);
        setBusy(false);
        if (ok) dismiss();
    };

    return (
        <BottomDock>
            <aside aria-label={t('verifyEmail.verifyYourEmailAddress')}
                   className="toast-in pointer-events-auto w-full max-w-md glass rounded-2xl border border-accent/30 shadow-2xl p-4 flex gap-3">
                <span className="w-10 h-10 shrink-0 rounded-xl bg-accent/15 text-accent flex items-center justify-center"><i className="bi bi-envelope-exclamation text-lg" /></span>
                <div className="flex-1 min-w-0">
                    <p className="text-sm font-medium">{t('verifyEmail.verifyYourEmailAddress')}</p>
                    <p className="text-xs text-ink-muted mt-0.5 break-words">{t('verifyEmail.weSentALinkTo', { email: user.email })}</p>
                    <div className="flex gap-2 mt-3">
                        <button type="button" onClick={resend} disabled={busy} className={btn('primary', 'sm')}>{busy ? t('common.sending') : t('verifyEmail.resendEmail')}</button>
                        <a href="#/profile" className={btn('ghost', 'sm')}>{t('verifyEmail.wrongAddress')}</a>
                    </div>
                </div>
                <button type="button" onClick={dismiss} aria-label={t('verifyEmail.dismissEmailVerificationReminder')} className={ICON_BTN + ' shrink-0 -mr-1 -mt-1'}>
                    <i className="bi bi-x-lg" />
                </button>
            </aside>
        </BottomDock>
    );
}
