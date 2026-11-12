import React from 'react';
import { Logo } from '../components/ui';

// Frame for the account pages that also work signed out (forgot / reset
// password, verify email, privacy, terms).  Signed in, the app shell already
// provides the chrome, so only the content is rendered.
export function PublicFrame({ user, wide = false, children }) {
    if (user) return <div className={wide ? 'max-w-3xl' : 'max-w-md'}>{children}</div>;
    return (
        <div className="min-h-screen relative overflow-x-hidden">
            <div className="mesh-bg" />
            <header className="relative z-10 max-w-5xl mx-auto px-6 h-16 flex items-center justify-between">
                <a href="#/login" className="flex items-center gap-2.5 no-underline">
                    <Logo size={30} />
                    <span className="font-display font-semibold text-lg tracking-tight">StudyMate<span className="text-accent">AI</span></span>
                </a>
                <a href="#/login" className="text-sm text-ink-muted hover:text-ink">Sign in</a>
            </header>
            <main className={`relative z-10 mx-auto px-6 pb-16 pt-6 page-enter ${wide ? 'max-w-3xl' : 'max-w-md'}`}>
                {children}
            </main>
        </div>
    );
}

export function LegalLinks({ className = '' }) {
    return (
        <p className={`text-xs text-ink-muted ${className}`}>
            <a href="#/privacy" className="hover:text-ink underline-offset-2 hover:underline">Privacy Policy</a>
            <span className="mx-2" aria-hidden="true">·</span>
            <a href="#/terms" className="hover:text-ink underline-offset-2 hover:underline">Terms of Service</a>
        </p>
    );
}

export function FormError({ message }) {
    if (!message) return null;
    return (
        <div role="alert" className="px-4 py-3 rounded-xl bg-rose/10 border border-rose/20 text-rose text-sm">
            <i className="bi bi-exclamation-circle mr-2" />{message}
        </div>
    );
}

export function FieldError({ id, message }) {
    if (!message) return null;
    return <p id={id} className="text-xs text-rose mt-1.5">{message}</p>;
}
