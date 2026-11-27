// Staff console (#/admin/<tab>): overview, users, documents, support inbox, announcements, audit log.
import React, { useCallback, useEffect, useState } from 'react';
import { EYEBROW, H1, Tabs } from '../components/ui';
import { API } from '../lib/api';
import { t as tr } from '../lib/i18n';
import { AnnouncementsTab } from './AnnouncementsTab';
import { AuditTab } from './AuditTab';
import { DocumentsTab } from './DocumentsTab';
import { OverviewTab } from './OverviewTab';
import { StudyTab } from './StudyTab';
import { TicketsTab } from './TicketsTab';
import { UsersTab } from './UsersTab';

const TAB_IDS = ['overview', 'users', 'documents', 'support', 'announcements', 'audit', 'study'];

export function AdminConsolePage({ seg, user }) {
    const [tab, setTab] = useState(TAB_IDS.includes(seg && seg[1]) ? seg[1] : 'overview');
    const [overview, setOverview] = useState(null);
    const [error, setError] = useState('');

    const loadOverview = useCallback(async () => {
        setError('');
        try { setOverview(await API.get('/staff/overview/')); } catch (err) { setError(err.message || 'Could not load the console.'); }
    }, []);
    useEffect(() => { loadOverview(); }, [loadOverview]);

    // Keep the tab in the address (deep links) without a hashchange re-render.
    const changeTab = (id) => {
        setTab(id);
        window.history.replaceState(null, '', `#/admin/${id}`);
    };

    const tabs = [
        { id: 'overview', label: 'Overview', icon: 'bi-speedometer2' },
        { id: 'users', label: 'Users', icon: 'bi-people', count: overview ? overview.users.total : null },
        { id: 'documents', label: 'Documents', icon: 'bi-file-earmark-x', count: overview ? overview.documents.failed + overview.documents.stuck || null : null },
        { id: 'support', label: 'Support', icon: 'bi-life-preserver', count: overview ? overview.tickets.unresolved || null : null },
        { id: 'announcements', label: 'Announcements', icon: 'bi-megaphone' },
        { id: 'audit', label: 'Audit', icon: 'bi-journal-check' },
        { id: 'study', label: tr('research.staff.tab'), icon: 'bi-clipboard2-data' },
    ];

    return (
        <div className="space-y-6">
            <header className="flex flex-col md:flex-row md:items-end justify-between gap-4">
                <div>
                    <p className={EYEBROW}>Staff</p>
                    <h1 className={H1}>Admin console</h1>
                    <p className="text-ink-muted mt-2">Platform health, AI spend, accounts and the support inbox. Every change here is audited.</p>
                </div>
                <a href="/admin/" className="text-sm text-ink-muted hover:text-ink inline-flex items-center gap-1.5"><i className="bi bi-database-gear" />Django admin</a>
            </header>
            <Tabs tabs={tabs} value={tab} onChange={changeTab} label="Console sections" />
            <div role="tabpanel" aria-label={tabs.find(t => t.id === tab).label}>
                {tab === 'overview' && <OverviewTab overview={overview} error={error} onRetry={loadOverview} />}
                {tab === 'users' && <UsersTab features={overview && overview.features} currentUser={user} />}
                {tab === 'documents' && <DocumentsTab counts={overview && overview.documents} onChanged={loadOverview} />}
                {tab === 'support' && <TicketsTab onChanged={loadOverview} />}
                {tab === 'announcements' && <AnnouncementsTab />}
                {tab === 'audit' && <AuditTab />}
                {tab === 'study' && <StudyTab />}
            </div>
        </div>
    );
}
