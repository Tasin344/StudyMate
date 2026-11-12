// #/unsubscribe/<token> - one click from an email turns a category of
// emails off (no sign-in needed), with an undo.
import React, { useEffect, useRef, useState } from 'react';
import { btn } from '../components/ui';
import { call } from '../account/http';
import { PublicFrame } from '../account/PublicFrame';

export function UnsubscribePage({ token, user }) {
    const [state, setState] = useState({ status: 'working' });
    const started = useRef(false);

    const submit = async (action) => {
        setState((s) => ({ ...s, status: 'working' }));
        try {
            const data = await call('POST', '/notifications/unsubscribe/', { token, action });
            setState({ status: 'done', data });
        } catch (e) {
            setState({ status: 'error', message: e.status === 429 ? e.message : 'This unsubscribe link is not valid. Open the notification settings to change your emails.' });
        }
    };

    useEffect(() => {
        if (started.current) return;
        started.current = true;
        if (!token) setState({ status: 'error', message: 'This unsubscribe link is incomplete.' });
        else submit('unsubscribe');
    }, [token]);

    const { status, data, message } = state;
    return (
        <PublicFrame user={user}>
            <section className="glass rounded-3xl p-6 md:p-8 text-center fade-in" aria-live="polite">
                {status === 'working' && (
                    <>
                        <span className="spinner" aria-hidden="true" />
                        <p className="mt-3 text-ink-muted">Updating your email preferences…</p>
                    </>
                )}
                {status === 'error' && (
                    <>
                        <span className="w-12 h-12 mx-auto rounded-2xl bg-rose/15 text-rose flex items-center justify-center" aria-hidden="true"><i className="bi bi-link-45deg text-xl" /></span>
                        <h1 className="font-display text-2xl font-semibold mt-4">Link not valid</h1>
                        <p role="alert" className="text-ink-muted mt-2">{message}</p>
                        <a href={user ? '#/notifications/preferences' : '#/login'} className={`${btn('primary')} mt-6`}>{user ? 'Notification settings' : 'Sign in'}</a>
                    </>
                )}
                {status === 'done' && data && (
                    <>
                        <span className={`w-12 h-12 mx-auto rounded-2xl flex items-center justify-center ${data.subscribed ? 'bg-emerald/15 text-emerald' : 'bg-accent/15 text-accent'}`} aria-hidden="true">
                            <i className={`bi ${data.subscribed ? 'bi-envelope-check' : 'bi-envelope-slash'} text-xl`} />
                        </span>
                        <h1 className="font-display text-2xl font-semibold mt-4">{data.subscribed ? 'You are subscribed again' : 'You are unsubscribed'}</h1>
                        <p className="text-ink-muted mt-2">
                            {data.subscribed ? 'You will get ' : 'You will no longer get '}{data.label}{data.email ? ` at ${data.email}` : ''}.
                            {!data.subscribed && ' In-app notifications are not affected.'}
                        </p>
                        <div className="mt-6 flex flex-wrap justify-center gap-3">
                            <button type="button" onClick={() => submit(data.subscribed ? 'unsubscribe' : 'resubscribe')} className={btn('ghost')}>
                                <i className={`bi ${data.subscribed ? 'bi-envelope-slash' : 'bi-arrow-counterclockwise'}`} aria-hidden="true" />
                                {data.subscribed ? 'Unsubscribe' : 'Undo'}
                            </button>
                            <a href={user ? '#/notifications/preferences' : '#/login'} className={btn('primary')}>{user ? 'All notification settings' : 'Sign in to StudyMate'}</a>
                        </div>
                    </>
                )}
            </section>
        </PublicFrame>
    );
}
