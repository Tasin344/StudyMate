// AI limits UI: today's tutor quota and the upload caps.
// Used by the tutor (pages/Tutor.jsx) and the add-material modals (pages/Library.jsx).
import React, { useCallback, useEffect, useState } from 'react';
import { API } from '../lib/api';
import { locale, t } from '../lib/i18n';

// ─── Daily tutor quota ────────────────────────────────────────────────────────
export function useAiQuota() {
    const [quota, setQuota] = useState(null);
    const refresh = useCallback(
        () => API.get('/ai/quota/').then(q => { if (q) setQuota(q); return q; }).catch(() => null),
        [],
    );
    useEffect(() => { refresh(); }, [refresh]);
    return [quota, refresh];
}

// The block that stops the next question, from the quota status (or null).
export function questionBlock(quota) {
    if (!quota || quota.exempt) return null;
    if (quota.questions && quota.questions.remaining <= 0) {
        return { kind: 'questions', limit: quota.questions.limit, resets_at: quota.resets_at };
    }
    if (quota.cost_usd && quota.cost_usd.remaining <= 0) {
        return { kind: 'cost', limit: quota.cost_usd.limit, resets_at: quota.resets_at };
    }
    return null;
}

export function resetLabel(iso) {
    if (!iso) return t('aiLimits.tomorrow');
    const when = new Date(iso);
    if (Number.isNaN(when.getTime())) return t('aiLimits.tomorrow');
    const time = when.toLocaleTimeString(locale(), { hour: '2-digit', minute: '2-digit' });
    const sameDay = when.toDateString() === new Date().toDateString();
    return sameDay ? t('aiLimits.todayAt', { time }) : t('aiLimits.dayAt', { day: when.toLocaleDateString(locale(), { weekday: 'long' }), time });
}

export function QuotaHint({ quota }) {
    if (!quota || quota.exempt || !quota.questions) return null;
    const left = Math.max(0, quota.questions.remaining);
    const low = left <= 10;
    return (
        <p className={low ? 'text-[11px] text-accent' : 'text-[11px] text-ink-muted'} aria-live="polite">
            <i className="bi bi-chat-dots mr-1" aria-hidden="true" />
            {t('aiLimits.countQuestionsLeftToday', { count: left })}
        </p>
    );
}

export function QuotaExceededCard({ info }) {
    const isCost = info.kind === 'cost';
    return (
        <div role="status" className="glass rounded-2xl p-4 flex gap-3 items-start border border-violet/20 pop-in">
            <span className="w-10 h-10 shrink-0 rounded-xl bg-violet/15 text-violet flex items-center justify-center" aria-hidden="true">
                <i className="bi bi-hourglass-split" />
            </span>
            <div className="min-w-0">
                <p className="font-medium">{isCost ? t('aiLimits.youVeUsedTodayS') : t('aiLimits.thatSAllYourQuestions')}</p>
                <p className="text-sm text-ink-muted mt-1">
                    {isCost ? t('aiLimits.costReached', { when: resetLabel(info.resets_at) }) : t('aiLimits.questionsReached', { count: info.limit || 0, when: resetLabel(info.resets_at) })}
                </p>
            </div>
        </div>
    );
}

// ─── Upload caps ──────────────────────────────────────────────────────────────
export function useUploadLimits(courseId) {
    const [limits, setLimits] = useState(null);
    useEffect(() => {
        let alive = true;
        const query = courseId ? '?course=' + encodeURIComponent(courseId) : '';
        API.get('/ai/limits/' + query).then(l => { if (alive && l) setLimits(l); }).catch(() => {});
        return () => { alive = false; };
    }, [courseId]);
    return limits;
}

const mb = (bytes) => (bytes / (1024 * 1024)).toFixed(bytes >= 10 * 1024 * 1024 ? 0 : 1);

// "Up to 25 MB · 3 of 50 documents in this course · 12.3 MB of 500 MB used"
export function UploadLimitsNote({ limits }) {
    if (!limits) return <p className="text-xs text-ink-muted h-4" aria-hidden="true" />;
    const course = limits.course;
    const full = course && course.remaining <= 0;
    const capBytes = limits.max_storage_mb_per_user * 1024 * 1024;
    const storageLow = capBytes > 0 && limits.storage_used_bytes / capBytes >= 0.9;
    return (
        <p className="text-xs text-ink-muted flex flex-wrap items-center gap-x-1.5 gap-y-1" data-testid="upload-limits">
            <i className="bi bi-info-circle" aria-hidden="true" />
            <span>{t('aiLimits.upToMaxUploadMb', { max_upload_mb: limits.max_upload_mb })}</span>
            {course && (
                <>
                    <span aria-hidden="true">·</span>
                    <span className={full ? 'text-rose' : ''}>{t('aiLimits.documentsOfMaxDocumentsPer', { documents: course.documents, max_documents_per_course: limits.max_documents_per_course })}</span>
                </>
            )}
            <span aria-hidden="true">·</span>
            <span className={storageLow ? 'text-accent' : ''}>{t('aiLimits.storageUsedBytesMbOf', { storage_used_bytes: mb(limits.storage_used_bytes), max_storage_mb_per_user: limits.max_storage_mb_per_user })}</span>
        </p>
    );
}

// A client-side check so an oversized file fails before it is sent.
export function uploadLimitError(limits, file) {
    if (!limits || !file) return '';
    if (file.size > limits.max_upload_mb * 1024 * 1024) return t('aiLimits.theFileIsLargerThan', { max_upload_mb: limits.max_upload_mb });
    if (limits.course && limits.course.remaining <= 0) {
        return t('aiLimits.thisCourseAlreadyHasThe', { max_documents_per_course: limits.max_documents_per_course });
    }
    if (limits.storage_used_bytes + file.size > limits.max_storage_mb_per_user * 1024 * 1024) {
        return t('aiLimits.thisUploadWouldGoOver', { max_storage_mb_per_user: limits.max_storage_mb_per_user });
    }
    return '';
}
