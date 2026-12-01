import { extensionGlobals, extensionRoutes } from './extensions';
import React from 'react';
import { Shell } from './components/Shell';
import { InstallBanner, LoadingSkeleton, Logo, NotFoundPage, UIHost, btn } from './components/ui';
import { install, installNudgeDue, rememberInstallDismissed, useAuth, useHashRoute, usePWAInstall } from './lib/hooks';
import { bindProfile, t, useLanguage } from './lib/i18n';
import { AnalyticsPage, KnowledgeMapPage } from './pages/Analytics';
import { LoginPage, RegisterPage } from './pages/Auth';
import { LandingPage } from './pages/Landing';
import { CourseDetailPage, CoursesPage } from './pages/Courses';
import { DashboardPage } from './pages/Dashboard';
import { DocumentsPage } from './pages/Library';
import { NoteEditorPage } from './pages/Notes';
import { PlannerPage } from './pages/Planner';
import { ProfilePage } from './pages/Profile';
import { DailyReviewPage, QuizzesPage } from './pages/Quizzes';
import { ChatPage } from './pages/Tutor';

// ─── Error boundary ────────────────────────────────────────────────────────────
export class ErrorBoundary extends React.Component {
    constructor(props) { super(props); this.state = { hasError: false, error: null }; }
    static getDerivedStateFromError(error) { return { hasError: true, error }; }
    componentDidCatch(error, info) { console.error('ErrorBoundary:', error, info); }
    render() {
        if (this.state.hasError) {
            return (
                <div className="min-h-[60vh] flex items-center justify-center px-4">
                    <div className="glass rounded-3xl p-8 text-center max-w-md">
                        <span className="w-14 h-14 rounded-2xl bg-rose/15 text-rose flex items-center justify-center mx-auto mb-4"><i className="bi bi-exclamation-triangle text-2xl" /></span>
                        <h2 className="font-display text-2xl font-semibold mb-2">{t('app.thisPageHitAProblem')}</h2>
                        <p className="text-ink-muted text-sm mb-6">{(this.state.error && this.state.error.message) || t('app.anUnexpectedErrorOccurred')}</p>
                        <div className="flex gap-3 justify-center">
                            <a href="#/" onClick={() => this.setState({ hasError: false, error: null })} className={btn('ghost')}>{t('common.dashboard')}</a>
                            <button onClick={() => window.location.reload()} className={btn('primary')}>{t('common.reload')}</button>
                        </div>
                    </div>
                </div>
            );
        }
        return this.props.children;
    }
}

// ─── App ───────────────────────────────────────────────────────────────────────
// Addresses that mean "home" for a signed-in staff account (the bare address, #/, sign-in screens).
const STAFF_HOME_FROM = /^(#\/?|#\/(login|register)\/?)?$/;

export function App() {
    const { user, loading, connectionError, retryConnection, login, register, logout, setUser } = useAuth();
    const { route } = useHashRoute();
    const { installable, setInstallable } = usePWAInstall();
    const [nudge, setNudge] = React.useState(installNudgeDue);
    // Re-render the whole tree when the language changes; the profile's language wins once signed in.
    useLanguage();
    React.useEffect(() => { bindProfile(user, setUser); }, [user && user.id, user && user.preferred_language]); // eslint-disable-line react-hooks/exhaustive-deps
    // The sign-in screens have no signed-in page: signing in or registering there
    // (also after a 401 bounced the visitor to #/login) lands on the dashboard.
    // Reads the live hash, so a redirect made by a global (PendingShareRedirect) wins.
    // Staff run the platform rather than study: their home is the admin console.
    React.useEffect(() => {
        if (!user) return;
        const hash = window.location.hash;
        if (user.is_staff && STAFF_HOME_FROM.test(hash)) window.location.replace('#/admin');
        else if (/^#\/(login|register)\/?$/.test(hash)) window.location.replace('#/');
    }, [user, route]);

    if (loading) {
        return (
            <div className="min-h-screen flex flex-col items-center justify-center gap-4">
                <Logo size={44} />
                <span className="spinner" aria-label={t('common.loading')} />
                {connectionError && (
                    <div className="text-center px-6 fade-in" role="status">
                        <p className="text-sm text-ink-muted">{t('app.reconnecting')}</p>
                        <button type="button" onClick={retryConnection} className={btn('ghost', 'sm') + ' mt-3'}>{t('common.tryAgain')}</button>
                    </div>
                )}
            </div>
        );
    }

    const r = (route.replace(/^#/, '') || '/').split('?')[0];
    const seg = r.split('/').filter(Boolean);

    if (!user) {
        // Extension routes marked ``public`` (e.g. password reset) work signed out.
        const publicRoute = extensionRoutes.find(x => x.public && x.path === seg[0]);
        return (
            <>
                {publicRoute ? <ErrorBoundary key={r}>{publicRoute.render({ seg, user: null, setUser, login })}</ErrorBoundary>
                    : route === '#/register' ? <RegisterPage onRegister={register} />
                    : seg.length === 0 ? <LandingPage /> : <LoginPage onLogin={login} />}
                <UIHost />
            </>
        );
    }

    let page;
    // Staff: the redirect above is on its way; never flash (or load) the student dashboard.
    if (user.is_staff && (seg.length === 0 || seg[0] === 'login' || seg[0] === 'register')) page = <LoadingSkeleton />;
    else if (seg.length === 0 || seg[0] === 'login' || seg[0] === 'register') page = <DashboardPage user={user} />;
    else if (seg[0] === 'planner') page = <PlannerPage />;
    else if (seg[0] === 'courses') page = seg[1] ? <CourseDetailPage key={seg[1]} courseId={seg[1]} /> : <CoursesPage />;
    else if (seg[0] === 'documents') page = <DocumentsPage key={r} initialModal={seg[1] === 'clip' ? 'clip' : seg[1] === 'upload' ? 'upload' : null} />;
    else if (seg[0] === 'review' || (seg[0] === 'quizzes' && seg[1] === 'daily')) page = <DailyReviewPage />;
    else if (seg[0] === 'quizzes') page = <QuizzesPage key={seg[1] || 'list'} quizId={seg[1]} />;
    else if (seg[0] === 'chat') page = <ChatPage />;
    else if (seg[0] === 'notes') page = <NoteEditorPage key={seg[1] || 'new'} noteId={seg[1]} />;
    else if (seg[0] === 'knowledge-map') page = <KnowledgeMapPage />;
    else if (seg[0] === 'analytics' || seg[0] === 'progress') page = <AnalyticsPage />;
    else if (seg[0] === 'profile') page = <ProfilePage user={user} onUpdated={setUser} />;
    else {
        const ext = extensionRoutes.find(x => x.path === seg[0] && (!x.staffOnly || user.is_staff));
        page = ext ? ext.render({ seg, user, setUser }) : <NotFoundPage />;
    }

    return (
        <>
            <Shell user={user} onLogout={logout} route={route}>
                <ErrorBoundary key={r}>{page}</ErrorBoundary>
            </Shell>
            <InstallBanner
                installable={installable && nudge}
                onInstall={async () => { await install(); setInstallable(false); }}
                onDismiss={() => { rememberInstallDismissed(); setNudge(false); }}
            />
            {extensionGlobals.map((G, i) => <G key={i} user={user} setUser={setUser} />)}
            <UIHost />
        </>
    );
}
