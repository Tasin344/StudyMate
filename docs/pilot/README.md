# Pilot kit: one week with 10-15 classmates

The study itself (question, randomisation, tests, analysis, consent) is specified in
[docs/research/protocol.md](../research/protocol.md) and runs inside the app. This page is the
practical runbook around it: what to prepare, what to send, what to do each day, and what to bring
to the defence. Being honest about the sample: 10-15 students is a pilot. It shows whether students
use the app and whether the effect points the right way; it cannot prove it (protocol section 4).

## Before the week (needs you)

- [ ] **A reachable server.** Classmates cannot use a laptop on localhost. Smallest workable option:
  a 2-4 GB VPS with the Docker stack (`docker-compose.yml`, MySQL 8; docs/operations/runbook.md), a domain or
  a stable tunnel, HTTPS. Turn off `DEBUG`, set `ALLOWED_HOSTS`, a fresh `SECRET_KEY`.
- [ ] **A paid AI key** (or accept free-tier limits: 15 students x a few dozen calls a day exceeds
  them). The per-student cap (`AI_DAILY_COST_LIMIT_USD`, US$0.50) and the daily total (`AI_DAILY_PLATFORM_BUDGET_USD`, $5) stay on.
- [ ] **Email** for sign-up verification and password resets (SMTP settings in `.env`), or create
  the accounts yourself and hand out one-time passwords in person.
- [ ] **The course.** Pick one course everyone takes this semester. Upload its slides once in your
  own account and check the concept map (at least 4 concepts with a definition, protocol 5.2);
  collect 3-4 past papers for the forecast and answer marking.
- [ ] **Supervisor's OK** on the consent text ([consent.md](../research/consent.md), English and Bangla).

## The invitation (send in the class group)

> **English.** I built StudyMate for my final-year project: it reads our course slides, tells you which
> topics are likely to cost you marks in the final, marks your written answers to past questions, and
> has a tutor that checks every sentence against the slides. I'm running a one-week study and need
> 10-15 of us. It takes about 10 minutes at the start and 10 at the end (a short test each time);
> in between, just use it whenever you study. Taking part is voluntary, you can stop any time, and
> your results are anonymous. Link: <URL>. Questions: <your name / phone>.

> **বাংলা.** আমার ফাইনাল-ইয়ার প্রজেক্ট StudyMate: এটি আমাদের কোর্সের স্লাইড পড়ে, ফাইনালে কোন
> টপিকে নম্বর হারানোর সম্ভাবনা বেশি তা দেখায়, বিগত প্রশ্নের লিখিত উত্তর মূল্যায়ন করে, আর এর টিউটর
> প্রতিটি বাক্য স্লাইডের সাথে মিলিয়ে দেখে। এক সপ্তাহের একটি স্টাডির জন্য আমাদের ১০-১৫ জন দরকার।
> শুরুতে আর শেষে ১০ মিনিট করে লাগবে (একটি ছোট টেস্ট); মাঝখানে পড়ার সময় ইচ্ছামতো ব্যবহার করো।
> অংশগ্রহণ স্বেচ্ছায়, যেকোনো সময় থামতে পারো, ফলাফল নাম ছাড়া থাকবে। লিংক: <URL>। প্রশ্ন: <নাম / ফোন>।

## The week

| Day | Students | You |
|---|---|---|
| 0 | - | Create the study in the staff console (Study tab), check the consent preview in both languages, open it for recruiting. Send the invitation. |
| 1 | Sign up, create the course (or use the shared material), upload slides, take the starting check, join the study and take the pre-test (~10 min). | Help in person; watch the console for students stuck before the pre-test. |
| 2-6 | Study as usual with StudyMate: tutor, quizzes, flashcards, forecast, answer marking, viva. | Do not coach. Note every bug or question students report (date, what happened). |
| 3 | - | Short reminder in the group ("use it for 15 minutes today"). |
| 7 | Post-test (~10 min), then the feedback form below. | Open the post-test if needed (console). |
| 8 | - | Close the study; `manage.py analyse_study --study <id>`; export the anonymised CSV; debrief the students (which version they had, and why). |

## Feedback form (after the post-test, 5 minutes)

1. System Usability Scale: the standard 10 statements, 1-5 (strongly disagree - strongly agree).
2. Which three features did you use most? (list of features)
3. Which feature would you keep using before the final? Why?
4. Did anything give you a wrong answer or a wrong mark? What?
5. Would you recommend StudyMate to a classmate? (0-10)

A Google Form is enough; keep it anonymous (no names, no student IDs).

## What to bring to the defence

- The study report from `analyse_study` (arms, gains, confidence intervals) with the honest
  statement that it is a pilot (protocol section 4).
- Usage: active students per day, the features they used (the staff console's usage view), the
  number of starting checks, marked answers and viva sessions.
- SUS score (mean, n), the most common answers to questions 3 and 4.
- The bug list and what you fixed.

## If fewer than 10 sign up

Run it anyway as a usability study (no arms comparison): the feedback form, usage numbers and the
bug list are still real evidence that real students used it - which is what the evaluation lacks today.
