import React, { useEffect, useState } from 'react';
import { EYEBROW, H1 } from '../components/ui';
import { call } from './http';
import { PublicFrame } from './PublicFrame';

export const POLICY_UPDATED = 'November 11, 2026';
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

const years = (days) => (days % 365 === 0 ? `${days / 365} year${days === 365 ? '' : 's'}` : `${days} days`);

function Section({ id, title, children }) {
    return (
        <section aria-labelledby={id} className="space-y-3">
            <h2 id={id} className="font-display text-xl sm:text-2xl font-semibold">{title}</h2>
            <div className="space-y-3 text-sm sm:text-[15px] leading-relaxed text-ink-muted [&_strong]:text-ink [&_a]:text-accent [&_a:hover]:underline">{children}</div>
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
                    <p className="text-xs text-ink-muted mt-2">Last updated {POLICY_UPDATED} · Draft for StudyMate AI</p>
                </header>
                <div className="glass rounded-3xl p-5 sm:p-8 space-y-8">{children}</div>
                <p className="text-sm text-ink-muted">
                    See also the <a href={other.href} className="text-accent hover:underline">{other.label}</a>.
                    {' '}Questions? Use <a href="#/support" className="text-accent hover:underline">Help &amp; feedback</a>{user ? '' : ' after signing in'}.
                </p>
            </article>
        </PublicFrame>
    );
}

// ─── #/privacy ─────────────────────────────────────────────────────────────────
export function PrivacyPage({ user }) {
    const { retention: r, gemini_enabled: gemini } = usePolicy();
    return (
        <Doc user={user} eyebrow="Privacy" title="Privacy Policy" other={{ href: '#/terms', label: 'Terms of Service' }}
             intro="StudyMate is a study assistant for students. This policy explains what we store, why, who else sees it, how long we keep it and how you stay in control.">
            <Section id="pp-store" title="What we store">
                <ul className="list-disc pl-5 space-y-2">
                    <li><strong>Your account:</strong> username, email address, name, institution, preferred language, profile picture, when you accepted these terms, and whether your email address is verified. Your password is stored only as a salted hash.</li>
                    <li><strong>Your study material:</strong> the files you upload, the text extracted from them and a search index built from that text, so the tutor can find the right passages.</li>
                    <li><strong>What you create:</strong> courses, tutor chats with their answers and sources, notes, quizzes and your attempts, flashcards and their review schedule, deadlines, assignments and study sessions.</li>
                    <li><strong>Activity:</strong> a log of actions such as uploads, questions and quiz attempts, used for your streak, your analytics and fair-use limits.</li>
                    <li><strong>Security data:</strong> the IP address and browser of each sign-in session, failed sign-in attempts, and server logs, used to protect your account and to stop abuse.</li>
                </ul>
            </Section>
            <Section id="pp-ai" title="AI processing and Google Gemini">
                <p>To answer questions, write summaries, make quizzes and flashcards and build the search index, StudyMate uses <strong>Google Gemini</strong> when the operator of this site has configured a Gemini API key{gemini ? ' (it is configured here)' : ' (it is currently not configured here, so a local fallback is used and nothing is sent to Google)'}. In that case the passages of your course material that are relevant to a request, and your question or request, are sent to Google's API and processed under Google's API terms.</p>
                <p><strong>StudyMate does not train AI models on your data</strong>, does not sell it and does not use it for advertising. Only the parts needed for a request are sent, never your password or your whole account.</p>
                <p>AI answers can be wrong. Every tutor answer lists the passages it used so you can check it against your material.</p>
            </Section>
            <Section id="pp-who" title="Who can see your data">
                <p>Your courses, files, chats, notes and results are private to your account. Site administrators can access account data where that is needed to run the service, help you when you ask, or investigate abuse; staff actions are recorded in an audit log. We share data with nobody else except Google as described above and where the law requires it.</p>
            </Section>
            <Section id="pp-retention" title="How long we keep it">
                <ul className="list-disc pl-5 space-y-2">
                    <li><strong>While your account exists</strong> we keep your data so you can keep studying with it.</li>
                    <li><strong>Unverified accounts:</strong> an account whose email address was never verified is deleted once it is {r.unverified_days} days old and has not been used for {r.unverified_days} days.</li>
                    <li><strong>Inactive accounts:</strong> an account that has not been used for {years(r.inactive_days)} is deleted with all of its data. We email you {r.warning_days} days before, and signing in once keeps the account.</li>
                    <li><strong>Tutor chats:</strong> {r.chat_days > 0 ? `chat messages are deleted ${r.chat_days} days after they were written.` : 'kept until you delete them or your account.'}</li>
                    <li><strong>Deleted items</strong> - a file, a course or your whole account - are removed from the database, from file storage and from the search index straight away.</li>
                </ul>
            </Section>
            <Section id="pp-rights" title="Your rights and controls">
                <ul className="list-disc pl-5 space-y-2">
                    <li><strong>Access and portability:</strong> download everything we store about you as a ZIP file - profile, records as JSON and your original files - from <a href="#/settings">Settings → Export my data</a>.</li>
                    <li><strong>Correction:</strong> edit your details on your <a href="#/profile">profile</a>.</li>
                    <li><strong>Deletion:</strong> delete your account and all of its data at any time from <a href="#/settings">Settings → Delete account</a>. Deletion is immediate and cannot be undone.</li>
                    <li><strong>Sessions:</strong> sign out of every device at once from Settings.</li>
                </ul>
            </Section>
            <Section id="pp-cookies" title="Cookies">
                <p>StudyMate uses two cookies, both strictly necessary: a <strong>session cookie</strong> that keeps you signed in and a <strong>CSRF cookie</strong> that protects forms against cross-site attacks. There are no analytics, advertising or third-party cookies. Your light/dark theme choice is kept in your browser's local storage.</p>
            </Section>
            <Section id="pp-security" title="Security">
                <p>Passwords and API tokens are stored only as hashes. Uploaded files are kept in private storage that is never served publicly, and every request is checked against the owner of the data. Sign-in attempts are rate-limited and repeated failures lock the account temporarily. Production deployments use HTTPS. No system is perfectly secure; if you notice anything suspicious, change your password, sign out of all devices and tell us.</p>
            </Section>
            <Section id="pp-contact" title="Contact and changes">
                <p>Questions or requests about your data: use the in-app <a href="#/support">Help &amp; feedback</a> page. If this policy changes in a way that matters, we will tell you in the app before the change applies.</p>
            </Section>
        </Doc>
    );
}

// ─── #/terms ───────────────────────────────────────────────────────────────────
export function TermsPage({ user }) {
    const { retention: r } = usePolicy();
    return (
        <Doc user={user} eyebrow="Terms" title="Terms of Service" other={{ href: '#/privacy', label: 'Privacy Policy' }}
             intro="These terms are the agreement between you and the operators of StudyMate when you create an account. Please read them together with the Privacy Policy.">
            <Section id="tos-service" title="The service">
                <p>StudyMate helps you study: it organises your course material, answers questions from it with an AI tutor, and creates quizzes, flashcards, summaries and study plans. Features may change as the service develops.</p>
            </Section>
            <Section id="tos-account" title="Your account">
                <ul className="list-disc pl-5 space-y-2">
                    <li>You must give a valid email address and be old enough to agree to these terms where you live, or have a parent's or guardian's permission.</li>
                    <li>Keep your password secret and do not share your account. You are responsible for what happens under it; tell us if you think someone else has access.</li>
                    <li>One person, one account. Accounts may not be created by automated means.</li>
                </ul>
            </Section>
            <Section id="tos-content" title="Your content">
                <p>You keep all rights to the material you upload and the notes you write. You allow StudyMate to store and process it - including sending relevant parts to our AI provider as the Privacy Policy describes - only to provide the service to you.</p>
                <p>Only upload material you are allowed to use for your own study. Do not upload other people's personal data without their permission, or anything illegal.</p>
            </Section>
            <Section id="tos-use" title="Acceptable use">
                <ul className="list-disc pl-5 space-y-2">
                    <li>Follow your institution's academic-integrity rules. StudyMate is for learning; using it to cheat in graded work where that is not allowed is your responsibility and not permitted by these terms.</li>
                    <li>Do not attack, overload, scrape or reverse-engineer the service, get around rate limits or quotas, or access data that is not yours.</li>
                    <li>Do not use the service to harass anyone or to create harmful, hateful or illegal content.</li>
                </ul>
            </Section>
            <Section id="tos-ai" title="AI answers">
                <p>AI-generated answers, summaries and questions can be incomplete or wrong. Check them against your sources and your instructors - StudyMate does not replace them, and it gives no professional, medical or legal advice.</p>
            </Section>
            <Section id="tos-end" title="Ending the agreement">
                <p>You can delete your account at any time from Settings; your data is then removed as described in the Privacy Policy. We may suspend or close accounts that break these terms. Accounts unused for {years(r.inactive_days)}, and unverified sign-ups unused for {r.unverified_days} days, are deleted automatically, with an email warning first for inactive accounts.</p>
            </Section>
            <Section id="tos-liability" title="Availability and liability">
                <p>StudyMate is provided as it is and as available, without a guarantee that it will always be online or error-free. Export your data regularly if you depend on it. To the extent the law allows, the operators are not liable for indirect losses, lost data or results of exams that relied on the service.</p>
            </Section>
            <Section id="tos-changes" title="Changes and contact">
                <p>We may update these terms; we will tell you in the app before important changes apply, and continuing to use StudyMate afterwards means you accept them. Questions: use the in-app <a href="#/support">Help &amp; feedback</a> page.</p>
            </Section>
        </Doc>
    );
}
