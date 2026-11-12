import React, { useEffect, useState } from 'react';
import { EYEBROW, H1, fmtDate } from '../components/ui';
import { call } from './http';
import { PublicFrame } from './PublicFrame';
import { getLanguage, t } from '../lib/i18n';

export const POLICY_UPDATED = '2026-11-11';
const DEFAULT_POLICY = { retention: { unverified_days: 30, inactive_days: 730, warning_days: 30, chat_days: 0 }, gemini_enabled: true };

// The retention numbers this deployment actually uses (public endpoint).
function usePolicy() {
    const [policy, setPolicy] = useState(DEFAULT_POLICY);
    useEffect(() => {
        let alive = true;
        call('GET', '/account/policy/').then(p => { if (alive && p) setPolicy(p); }).catch(() => {});
        return () => { alive = false; };
    }, []);
    return policy;
}

const years = (days) => (days % 365 === 0 ? t('legal.years', { count: days / 365 }) : t('legal.days', { count: days }));

function Section({ id, title, children }) {
    return (
        <section aria-labelledby={id} className="space-y-3">
            <h2 id={id} className="font-display text-xl sm:text-2xl font-semibold">{title}</h2>
            <div className="space-y-3 text-sm sm:text-[15px] leading-relaxed text-ink-muted legal-prose">{children}</div>
        </section>
    );
}

function Doc({ user, eyebrow, title, intro, other, children }) {
    return (
        <PublicFrame user={user} wide>
            <article className="space-y-8">
                <header>
                    <p className={EYEBROW}>{eyebrow}</p>
                    <h1 className={H1}>{title}</h1>
                    <p className="text-ink-muted mt-3">{intro}</p>
                    <p className="text-xs text-ink-muted mt-2">{t('legal.lastUpdated', { date: fmtDate(POLICY_UPDATED, { year: 'numeric', month: 'long', day: 'numeric' }) })}</p>
                    {getLanguage() !== 'en' && <p className="text-xs text-ink-muted mt-2" role="note">{t('legal.translationNote')}</p>}
                </header>
                <div className="glass rounded-3xl p-5 sm:p-8 space-y-8">{children}</div>
                <p className="text-sm text-ink-muted">
                    {t(user ? 'legal.seeAlso' : 'legal.seeAlsoSignedOut', {
                        other: <a href={other.href} className="text-accent hover:underline">{other.label}</a>,
                        support: <a href="#/support" className="text-accent hover:underline">{t('common.helpFeedback')}</a>,
                    })}
                </p>
            </article>
        </PublicFrame>
    );
}

// ─── #/privacy ─────────────────────────────────────────────────────────────────
export function PrivacyPage({ user }) {
    const { retention: r, gemini_enabled: gemini } = usePolicy();
    return (
        <Doc user={user} eyebrow={t('legal.privacy')} title={t('common.privacyPolicy')} other={{ href: '#/terms', label: t('common.termsOfService') }}
             intro={t('legal.studymateIsAStudyAssistant')}>
            <Section id="pp-store" title={t('legal.whatWeStore')}>
                <ul className="list-disc pl-5 space-y-2">
                    <li><strong>{t('legal.yourAccount')}</strong> {t('legal.usernameEmailAddressNameInstitution')}</li>
                    <li><strong>{t('legal.yourStudyMaterial')}</strong> {t('legal.theFilesYouUploadThe')}</li>
                    <li><strong>{t('legal.whatYouCreate')}</strong> {t('legal.coursesTutorChatsWithTheir')}</li>
                    <li><strong>{t('legal.activity')}</strong> {t('legal.aLogOfActionsSuch')}</li>
                    <li><strong>{t('legal.securityData')}</strong> {t('legal.theIpAddressAndBrowser')}</li>
                </ul>
            </Section>
            <Section id="pp-ai" title={t('legal.aiProcessingAndGoogleGemini')}>
                <p>{t(gemini ? 'legal.aiProcessingConfigured' : 'legal.aiProcessingNotConfigured', { gemini: <strong>Google Gemini</strong> })}</p>
                <p>{t('legal.noTraining', { noTraining: <strong>{t('legal.studymateDoesNotTrainAi')}</strong> })}</p>
                <p>{t('legal.aiAnswersCanBeWrong')}</p>
            </Section>
            <Section id="pp-who" title={t('legal.whoCanSeeYourData')}>
                <p>{t('legal.yourCoursesFilesChatsNotes')}</p>
            </Section>
            <Section id="pp-retention" title={t('legal.howLongWeKeepIt')}>
                <ul className="list-disc pl-5 space-y-2">
                    <li><strong>{t('legal.whileYourAccountExists')}</strong> {t('legal.weKeepYourDataSo')}</li>
                    <li><strong>{t('legal.unverifiedAccounts')}</strong> {t('legal.anAccountWhoseEmailAddress', { unverified_days: r.unverified_days })}</li>
                    <li><strong>{t('legal.inactiveAccounts')}</strong> {t('legal.anAccountThatHasNot', { inactive_days: years(r.inactive_days), warning_days: r.warning_days })}</li>
                    <li><strong>{t('legal.tutorChats')}</strong> {r.chat_days > 0 ? t('legal.chatMessagesAreDeletedChat', { chat_days: r.chat_days }) : t('legal.keptUntilYouDeleteThem')}</li>
                    <li><strong>{t('legal.deletedItems')}</strong> {t('legal.aFileACourseOr')}</li>
                </ul>
            </Section>
            <Section id="pp-rights" title={t('legal.yourRightsAndControls')}>
                <ul className="list-disc pl-5 space-y-2">
                    <li><strong>{t('legal.accessAndPortability')}</strong> {t('legal.accessText', { link: <a href="#/settings">{t('legal.settingsExportMyData')}</a> })}</li>
                    <li><strong>{t('legal.correction')}</strong> {t('legal.correctionText', { link: <a href="#/profile">{t('common.profile')}</a> })}</li>
                    <li><strong>{t('legal.deletion')}</strong> {t('legal.deletionText', { link: <a href="#/settings">{t('legal.settingsDeleteAccount')}</a> })}</li>
                    <li><strong>{t('legal.sessions')}</strong> {t('legal.signOutOfEveryDevice')}</li>
                </ul>
            </Section>
            <Section id="pp-cookies" title={t('legal.cookies')}>
                <p>{t('legal.cookiesText', { session: <strong>{t('legal.sessionCookie')}</strong>, csrf: <strong>{t('legal.csrfCookie')}</strong> })}</p>
            </Section>
            <Section id="pp-security" title={t('legal.security')}>
                <p>{t('legal.passwordsAndApiTokensAre')}</p>
            </Section>
            <Section id="pp-contact" title={t('legal.contactAndChanges')}>
                <p>{t('legal.contactText', { support: <a href="#/support">{t('common.helpFeedback')}</a> })}</p>
            </Section>
        </Doc>
    );
}

// ─── #/terms ───────────────────────────────────────────────────────────────────
export function TermsPage({ user }) {
    const { retention: r } = usePolicy();
    return (
        <Doc user={user} eyebrow={t('legal.terms')} title={t('common.termsOfService')} other={{ href: '#/privacy', label: t('common.privacyPolicy') }}
             intro={t('legal.theseTermsAreTheAgreement')}>
            <Section id="tos-service" title={t('legal.theService')}>
                <p>{t('legal.studymateHelpsYouStudyIt')}</p>
            </Section>
            <Section id="tos-account" title={t('legal.yourAccount2')}>
                <ul className="list-disc pl-5 space-y-2">
                    <li>{t('legal.youMustGiveAValid')}</li>
                    <li>{t('legal.keepYourPasswordSecretAnd')}</li>
                    <li>{t('legal.onePersonOneAccountAccounts')}</li>
                </ul>
            </Section>
            <Section id="tos-content" title={t('legal.yourContent')}>
                <p>{t('legal.youKeepAllRightsTo')}</p>
                <p>{t('legal.onlyUploadMaterialYouAre')}</p>
            </Section>
            <Section id="tos-use" title={t('legal.acceptableUse')}>
                <ul className="list-disc pl-5 space-y-2">
                    <li>{t('legal.followYourInstitutionSAcademic')}</li>
                    <li>{t('legal.doNotAttackOverloadScrape')}</li>
                    <li>{t('legal.doNotUseTheService')}</li>
                </ul>
            </Section>
            <Section id="tos-ai" title={t('legal.aiAnswers')}>
                <p>{t('legal.aiGeneratedAnswersSummariesAnd')}</p>
            </Section>
            <Section id="tos-end" title={t('legal.endingTheAgreement')}>
                <p>{t('legal.youCanDeleteYourAccount', { inactive_days: years(r.inactive_days), unverified_days: r.unverified_days })}</p>
            </Section>
            <Section id="tos-liability" title={t('legal.availabilityAndLiability')}>
                <p>{t('legal.studymateIsProvidedAsIt')}</p>
            </Section>
            <Section id="tos-changes" title={t('legal.changesAndContact')}>
                <p>{t('legal.termsChangesText', { support: <a href="#/support">{t('common.helpFeedback')}</a> })}</p>
            </Section>
        </Doc>
    );
}
