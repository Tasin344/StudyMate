// Staff console (#/admin/<section>): overview, users, documents, support inbox, announcements,
// audit log, classmate study. Staff accounts land here (#/ redirects), and the shell's header and
// bottom bar list the sections (components/navigation.js ADMIN_SECTIONS), so the page has no tab row.
import React, { useCallback, useEffect, useState } from 'react';
import { EYEBROW, H1 } from '../components/ui';
import { ADMIN_SECTIONS, setNavBadges } from '../components/navigation';
import { API } from '../lib/api';
import { AnnouncementsTab } from './AnnouncementsTab';
import { AuditTab } from './AuditTab';
import { DocumentsTab } from './DocumentsTab';
import { OverviewTab } from './OverviewTab';
import { StudyTab } from './StudyTab';
import { TicketsTab } from './TicketsTab';
import { UsersTab } from './UsersTab';

const SECTION_IDS = ADMIN_SECTIONS.map(s => s.id);

// What each section is for, under its title (the study section introduces itself).
const INTRO = {
    overview: 'How the platform is doing: people, AI spend, the document pipeline and server health.',
    users: 'Find an account, see what it uses and act on it.',
    support: 'Messages from students. Reply, then resolve.',
    documents: 'Uploads that failed or got stuck, and running them again.',
    announcements: 'Tell every student something through their notification bell.',
    audit: 'Every change staff made, newest first.',
    study: '',
};

// The last overview, so moving between sections shows numbers at once while they refresh.
let lastOverview = null;

function publishBadges(overview) {
    setNavBadges({
        support: overview.tickets.unresolved || 0,
        documents: (overview.documents.failed || 0) + (overview.documents.stuck || 0),
    });
}

export function AdminConsolePage({ seg, user }) {
    const section = SECTION_IDS.includes(seg && seg[1]) ? seg[1] : 'overview';
    const [overview, setOverview] = useState(lastOverview);
    const [error, setError] = useState('');

    const loadOverview = useCallback(async () => {
        setError('');
        try {
            const data = await API.get('/staff/overview/');
            lastOverview = data;
            setOverview(data);
            publishBadges(data);
        } catch (err) {
            setError(err.message || 'Could not load the console.');
        }
    }, []);
    useEffect(() => { loadOverview(); }, [loadOverview]);

    const meta = ADMIN_SECTIONS.find(s => s.id === section);
    const role = user && user.is_superuser ? 'Superuser' : 'Staff';

    return (
        <div className="space-y-6">
            <header className="flex flex-col md:flex-row md:items-end justify-between gap-4">
                <div>
                    <p className={EYEBROW}><i className="bi bi-shield-lock mr-1.5" aria-hidden="true" />Admin console · {role}</p>
                    <h1 id="admin-section-title" className={H1}>{meta.label}</h1>
                    {INTRO[section] && <p className="text-ink-muted mt-2">{INTRO[section]} {section !== 'overview' && 'Every change here is audited.'}</p>}
                </div>
                <a href="/admin/" className="text-sm text-ink-muted hover:text-ink inline-flex items-center gap-1.5"><i className="bi bi-database-gear" aria-hidden="true" />Django admin</a>
            </header>
            <section aria-labelledby="admin-section-title" data-testid={`admin-${section}`}>
                {section === 'overview' && <OverviewTab overview={overview} error={error} onRetry={loadOverview} />}
                {section === 'users' && <UsersTab features={overview && overview.features} currentUser={user} />}
                {section === 'documents' && <DocumentsTab counts={overview && overview.documents} onChanged={loadOverview} />}
                {section === 'support' && <TicketsTab onChanged={loadOverview} />}
                {section === 'announcements' && <AnnouncementsTab />}
                {section === 'audit' && <AuditTab />}
                {section === 'study' && <StudyTab />}
            </section>
        </div>
    );
}
