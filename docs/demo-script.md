# StudyMate live demo: 7 minutes, plus 5 for part 2

Three things no other study app does, shown on one seeded course
("BIO 101 - Photosynthesis") and one seeded student (Nusrat, user `showcase`):

1. **"Why am I getting this wrong?"** - a learner model on a concept map built
   from the student's own slides finds the *prerequisite* behind her mistakes.
2. **"Every sentence checked"** - the tutor verifies each sentence of its answer
   against the material and opens the exact evidence.
3. **"Ask in Bangla or Banglish"** - questions in Bangla or Banglish find the
   English slides.

Part 2 (5 minutes, after the first 7 or on its own) shows the second round:

4. **"What will cost me marks?"** - past papers mapped onto her concept map,
   ranked by marks share x what she has not mastered yet.
5. **"Explain it back"** - she explains a concept in her own words (typed or
   spoken, English or Bangla); every sentence is checked against her material.
6. **"Viva rehearsal"** - an examiner asks out loud, follows up like a real one
   and grades on a rubric with page links.

The script was rehearsed click by click on the Django-served build against the
development database with the offline provider (`AI_PROVIDER=local`); the
texts in quotes below are what the screen showed. Steps marked **(model)**
need a language model (Gemini or OpenRouter) and could not be rehearsed
offline; each has an offline alternative.

## Before the demo (30 minutes ahead)

1. **Server.** `redis-server` running, then
   `.venv/bin/python manage.py runserver` (DEBUG on). `http://127.0.0.1:8000/health/` must answer 200.
   - AI provider (configurable): **Google Gemini** when `GEMINI_API_KEY` is set
     (Flash models on the free tier, Pro with billing), or **OpenRouter free
     models** when `OPENROUTER_API_KEY` is set, with the **offline mode**
     (`AI_PROVIDER=local`) as the fallback. Keep `AI_EMBEDDINGS=local` in
     `.env`: the seeded index is built with the local embedder (changing the
     embedder needs `manage.py reindex_vectors --drop`).
2. **Fresh demo data** (about 5 seconds, no model calls; the quiz you take live
   changes mastery, so reseed before every run-through):

   ```bash
   SHOWCASE_PASSWORD='<choose one>' .venv/bin/python manage.py seed_showcase --reset
   ```

   Check the output: `Database studymate, vector store .../chroma_data.` (the
   real database and store - not an e2e or test one) and
   `5 documents, 30 concepts, 31 prerequisite edges, history created.`
   Without `SHOWCASE_PASSWORD` the account gets no usable password; give it one
   with `.venv/bin/python manage.py changepassword showcase` (later resets keep it).

   The general **demo** account has the same BIO 101 course, so a demo from either
   account shows the forecast, the root cause and the map (refresh it the same way;
   it keeps the account's password and its other courses):

   ```bash
   .venv/bin/python manage.py seed_showcase --reset --username demo
   ```

   The public landing page's example card is this student's live forecast when
   `.env` has `LANDING_EXAMPLE_USER=showcase` (10-minute cache; leave it empty in
   production unless that account is a demo).
3. **Bangla glossary cards (model, optional).** After the reset:

   ```bash
   COURSE=$(.venv/bin/python manage.py shell -c "from apps.courses.models import Course; print(Course.objects.get(owner__username='showcase', code='BIO 101').pk)")
   .venv/bin/python manage.py build_glossary --course "$COURSE" --batch 30   # one model call
   ```

   Without it a key-term hover shows the English definition and says
   "Bangla explanation not written yet: English definition shown."
4. **Browser.** Sign in as `showcase`, English interface, window about 1440x900
   (or zoom to 110%). Open two tabs: **Dashboard** (`#/`) and **Tutor** (`#/chat`).
   **On a projector, turn on Projector mode** (account menu -> Projector mode, the
   More sheet on a phone, Alt+Shift+P, or open `/app/?projector=1#/`): the light
   theme with the darkest readable colours, solid panels and 12.5% larger text.
   Room light lifts a projector's blacks; modelled at 15% ambient light (a lit
   classroom), 60% of the dark theme's text and 6% of the light theme's falls below
   3:1, and none in projector mode (worst 3.5:1). Check it on the real projector
   from the back row the day before; a dark room (lights off) suits either theme.
5. **Provider check.** In the Tutor, an answer from the local provider carries an
   **"Offline mode"** badge; with a model there is no badge (students never see
   model names). `/health/` shows the provider (`"ai_provider": "gemini"`).
   Warm up with one question in a scratch chat (it checks the model answers,
   and the Bangla/Banglish translations of the questions below are cached the
   first time they are asked, so asking them once ahead makes them instant).
   Delete the scratch chat afterwards.

## The script

| Time | Where | Do | Say / point at |
|---|---|---|---|
| 0:00-0:30 | Dashboard | Nothing to click. | "This is Nusrat, a first-year biology student. She uploaded her lecture slides, notes and a Bangla handout. StudyMate is a study app - quizzes, flashcards, a tutor - but three things in it no other study app does." Point at the **Focus next** card: "Light-dependent reactions 32% - Your recent mistakes on Calvin cycle trace back to it." |
| 0:30-1:10 | Concept map | Click **Open the map** on that card. | "StudyMate read her five documents and built this map itself: 30 concepts, 31 'builds on' arrows, coloured by how well she knows each one." Point at the card **"Fix Light-dependent reactions first - You missed 3 questions about Calvin cycle. They build on Light-dependent reactions, where your mastery is 32%."** and at the highlighted arrows Light energy / Chlorophyll -> Light-dependent reactions -> Calvin cycle. "Calvin cycle itself is at 56%, 'Learning' - she thinks she is fine there." |
| 1:10-2:00 | Quizzes | Top menu **Quizzes** -> **Calvin cycle check** -> **Start quiz**. Answer: 1 **B** "It only runs at night", 2 **A** "One oxygen atom", 3 **C** "The water supply", 4 **B** "RuBP" (right), 5 **C** "It attaches carbon dioxide to RuBP" (right). **Submit answers**. | "I'll answer like Nusrat would: the three questions about how the cycle works wrong, the two facts right." |
| 2:00-2:30 | Quiz result | Scroll to **Your concept map changed**; wait about 5 s while the numbers move one by one. | "Each answer updates her mastery - and the mastery of what it builds on." **Calvin cycle 56% -> 17%, Weak**; the prerequisites marked **(inferred)** drop too (Light-dependent reactions 32% -> 30%, ATP 76% -> 67%, NADPH 86% -> 78%); RuBisCO and RuBP go up because she got those right. Then the card: **"You missed 3 questions about Calvin cycle. They build on Light-dependent reactions, where your mastery is 30%. Fix that first."** |
| 2:30-2:50 | Repair session | Click **Start a 5-minute repair**. | **"Repair: Light-dependent reactions"**: 1 **Re-read it** (Page 1 of Lecture 2), 2 **Review 3 flashcards**, 3 **Check yourself: 3 questions**. "Anki would make her repeat the Calvin-cycle cards. StudyMate sends her one step back, to the prerequisite - inferred from her own material and her own answers. Nobody else does that." |
| 2:50-3:40 | Tutor | Tutor tab -> **New chat** -> course BIO 101 -> **Start chat**. Type **"Why does the Calvin cycle need the light-dependent reactions?"** | Under the answer: a grounding badge (offline: **"100% grounded - 6 supported · 0 partly · 0 not backed"**) and a chip per sentence. "Every sentence of the answer was checked against her slides after it was written - that never delays the answer." |
| 3:40-4:10 | Reader | **Show the sentence check** -> click the sentence "The Calvin cycle builds on the light-dependent reactions: it spends the ATP and NADPH that they produce." | The reader opens **Lecture 3 (PDF), page 1** with exactly that sentence highlighted in violet, under **"Evidence for your tutor's answer"**. "NotebookLM shows citations. StudyMate checks them and shows the proof." Browser **Back**. |
| 4:10-4:50 | Tutor | **(model)** Type **"Who discovered the Calvin cycle, and what does it produce?"** The slides never name a discoverer: a sentence like "It was discovered by Melvin Calvin" gets a red **Not in your material** chip. Then switch **Strict mode** on and ask again: the answer keeps only what the slides back and says what strict mode removed. **Offline alternative:** switch **Strict mode** on and type **"Who discovered penicillin?"** -> **"This answer was not found in your uploaded material for this course. ..."** Switch Strict mode off again. | "A tutor that knows what it does not know. Strict mode is for exam revision: only what your material says." |
| 4:50-5:30 | Tutor | Type the Banglish question **"photosynthesis e chlorophyll er kaj ki?"** | The line **"Searched your material for: photosynthesis chlorophyll role function"** (offline translation; a model phrases it its own way), and citations to the English **Lecture 1** pages. "Half of our students think in Banglish. It understood the question and searched the English slides." |
| 5:30-6:20 | Tutor | Type the Bangla question **"ক্যালভিন চক্রে ATP আর NADPH কোথা থেকে আসে?"** | **"Searched your material for: calvin atp nadph"**, citations to Lecture 2 p.4, Lecture 3 p.3 **and the Bangla handout**. **(model)** The answer is in Bangla with the English terms in brackets, every sentence still checked. **Offline:** the matching passages, English slides and Bangla handout sentences side by side. Hover (or tab to) the dotted term **light-dependent reactions**: the glossary card (Bangla explanation after `build_glossary`; offline the English definition). |
| 6:20-6:45 | Tutor | Click **Hint** (next to Explain), type **"Why does the Calvin cycle stop in the dark?"**, then click **Explain** again. | The chip **"Smaller steps: your mastery of Calvin cycle is 17%"**: "The tutor read the quiz she took two minutes ago - hints get smaller when mastery is low. The three parts are one system." |
| 6:45-7:00 | (slide or docs/evaluation/README.md) | - | "Measured, not claimed: the learner model names the true weak prerequisite first for 48% of simulated students, top 3 for 87% (best baseline 28%); the sentence check catches 70% of unbacked sentences offline and strict mode lifts faithfulness from 57% to 81%; Bangla questions find the right English page with MRR 0.69 instead of 0.18. Every number is reproducible with one command." |

## Part 2: past papers, teach-back, viva (5 minutes)

Rehearsed on the Django-served build with Gemini (`gemini-flash-lite-latest`);
the model's own words differ from run to run, so the quotes marked
"for example" are what one run showed. Steps marked **(model)** have offline
alternatives (below the table). Reseed first if part 1 was just shown
(`seed_showcase --reset` also adds the four BIO 101 past finals, 2021-2024).

| Time | Where | Do | Say / point at |
|---|---|---|---|
| 7:00-7:50 | Exam forecast | Courses -> BIO 101 -> **Exam forecast**. | **"≈ 29.2 of 60 marks at risk · 4 papers · 2021-2024 · 62 questions"**. Top of the ranking: **"1 Light-dependent reactions - High risk - Asked in 3 of 4 papers · last in 2024 Final · ≈ 4.3 marks at risk"**, marks share 10.4%, mastery 32% Weak. "Bangladeshi students study from past papers. StudyMate split four finals into 62 questions with their marks, put every question on her concept map, and multiplied what the exam asks by what she does not know yet." Click **Show 9 past questions**: 2024 Q1(a) 8 marks "Explain how the light-dependent reactions convert light energy into chemical energy." ... "Tested, not guessed: predicting the 2024 paper from the three older ones beats counting past questions (NDCG@5 0.73 vs 0.66)." |
| 7:50-9:10 | Teach-back | In the same card click **Explain it back**. Type (or click **Speak** and say): "The light-dependent reactions capture light energy with chlorophyll and turn it into chemical energy. They take place in the stroma of the chloroplast. Water is split, which releases oxygen and gives electrons to the electron transport chain. The reactions make ATP and NADPH, which the Calvin cycle then uses." -> **Check my explanation** (about 15 s with the model). | "Quizlet checks her answer to a question; NotebookLM checks its own answers. Here she explains, and StudyMate checks *her*." **(model)** For example: score **47**, **"3 correct · 0 partly right · 1 wrong"**, the stroma sentence **Wrong - "The material states that they take place in the thylakoid membranes, not stroma." · Lecture 2 p. 1**, the tutor's comment naming the mistake, **"You missed: ... the first stage of photosynthesis and occur in the thylakoid membranes"**, and the mastery change. Click the page link: the reader opens the evidence. |
| 9:10-11:30 | Viva | Back on the forecast, click **Rehearse a viva on these** (or **Viva** in the menu) -> **Start viva** (English, 5 questions). Unmute: the examiner reads the question aloud. Answer question 1 badly: "They happen in the stroma and they make glucose from carbon dioxide." Then answer the retry well (by voice with **Speak**, or typed): "The light-dependent reactions are the first stage of photosynthesis. They take place in the thylakoid membranes, where chlorophyll absorbs light energy. Water is split, releasing oxygen, and the reactions make ATP and NADPH for the Calvin cycle." | **(model)** For example: question 1 "Can you explain what the light-dependent reactions are and what they produce?" -> **Weak · 15/100**, a hint towards the thylakoid membranes and **"Examiner · Try again"**; the retry -> **Strong · 100/100** and question 2. "A weak answer gets a hint and one more try; a partial one gets a probing follow-up - like a real examiner." (A right but incomplete answer also gets one probe, e.g. on limiting factors: "What happens if you increase other conditions, like temperature, while light intensity is still in the shortest supply?") |
| 11:30-12:00 | Scorecard | **End viva** -> **End viva**. | For example **"A+ 81/100 · Answered 3 · Follow-ups 2 · Hints 1"**, rubric bars (accuracy, completeness, use of terms, clarity), **Concepts to revise: Light-dependent reactions** with **Explain it back** and **Practise weak concepts**, and per question the mistakes with their page ("Contradicts your material: They happen in the stroma ..." -> Lecture 2, page 1). "The examiner's rubric agrees with a human grader at weighted kappa 0.93 on accuracy." |

Offline alternatives for part 2 (`AI_PROVIDER=local`): the forecast needs no
model. Teach-back is judged by word matching: the stroma sentence is still
marked **Wrong - "Your material doesn't say this about 'Stroma' - compare it
with the page"** (Lecture 2 p. 1), the comment is a template and the panel says
"Checked offline by word matching". The viva asks template questions ("What
is ...?", "Why does ... need ...?") and grades with the deterministic rubric.
Voice input needs the model on the server; offline, Chrome falls back to its
own speech recognition where it can reach Google, otherwise the button says
voice is unavailable - type instead.

The classmate study is not a live click-through: show the staff **Study** tab
(Staff console -> Study) and `docs/research/protocol.md`, and say what the
one-week pilot will measure (learning gain, repair vs plain review, randomised).
Do not present `docs/evaluation/user-study.md` as a result: it is the
pipeline check on simulated students until the real study has run.

What the audience should notice, in one line each:

- The map and its arrows come from *her* material; nobody drew them.
- Failing the Calvin cycle blames the light reactions, with a one-click fix.
- Every tutor sentence carries a verdict, and one click shows the evidence.
- A Banglish or Bangla question finds English slides, and says what it searched for.
- It all still works with the internet unplugged (say this if you used the offline path).

## Part 3: watch plan (1.5 minutes, needs internet)

Videos for what is costing her marks, picked from the learner model and the
past papers (`docs/superpowers/specs/2026-11-20-watch-plan-design.md`). Do
the preparation **after** any `seed_showcase --reset` (the reset deletes the
plan): open the watch plan once, press **Build my watch plan** and
**Find the part about ...** on each of the four items (searches are
cached for 7 days; reading a video's captions takes 10-30 s through Tor, and
the minute it finds is kept).

| Time | Where | Do | Say / point at |
|---|---|---|---|
| 12:00-12:30 | Watch plan | Courses -> BIO 101 -> **Watch plan** (next to Generate quiz). Press **Refresh plan** (about 3 s). | Four videos, about 38 minutes, each with its reason: **"Light-dependent reactions - Missed 5 questions · ≈4.3 marks in past papers"**, then Calvin cycle (missed 3, ≈3.2 marks), Photolysis, Photosystem II. "A YouTube search gives her a hundred videos. StudyMate knows which questions she got wrong and what the exam asks, so it gives her four - in the order that costs her the most marks." |
| 12:30-13:00 | First two items | Point at **Watch 0:37-1:35** on Light-dependent reactions and the caption line under it, then at the Calvin cycle item: a 17-minute video, **Watch 3:46-6:32**. | "It read the videos' captions and found the minutes that explain her weak concepts, so she does not watch 17 minutes for one idea." (A 50-minute RAG conference talk became **Watch 0:00-2:39**.) The quote under each title is her own slide sentence the video matches. Photolysis shows **"This video is in Hindi - try another video"**: its title is English, the speech is not - **Another video** swaps it. |
| 13:00-13:30 | Check | **I watched it - check myself** -> answer the three questions -> **Back to the watch plan**. | The item now shows the score and **mastery before -> now** (rehearsed on another course: **"5/5 correct · Mastery 6% → 100%"** for Embedding Generation), and the progress bar moves. "The video is not the end: the check updates her concept map, and the next refresh moves on to what is still weak." The check changes her mastery: `seed_showcase --reset` afterwards, as for part 1. |
| (if asked) | Browse all topics | Open any topic -> **Most viewed** / **Newest**. | Every concept of the course, searched only when opened (the YouTube quota is 100 searches a day). |

Without internet or YouTube quota every item carries a **Search on YouTube**
link instead of a video; the reasons and the check still work. A video whose
captions are in Hindi says so ("This video is in Hindi - try another video");
**Another video** swaps in the next match.

## 30-second version

Prepare two tabs: **(1)** the concept map of BIO 101 (root-cause card on
screen), **(2)** a Tutor chat where the Banglish question
"photosynthesis e chlorophyll er kaj ki?" was already asked and **Show the
sentence check** is open.

| Time | Do | Say |
|---|---|---|
| 0-10 s | Tab 1: point at the card, click **Start a 5-minute repair**. | "StudyMate built this concept map from her own slides. She keeps failing the Calvin cycle; it found the real cause - the light reactions - and gives her a five-minute repair." |
| 10-20 s | Tab 2: point at "Searched your material for: ..." and the sentence chips. | "She asked in Banglish. It searched her English slides, and every sentence of the answer is checked against them." |
| 20-30 s | Click a sentence: the PDF opens with the evidence highlighted. | "Here is the proof, on her own slide. No other study app does these three." |

## If the model is slow, the quota is hit, or there is no internet

StudyMate is built for this: every demo moment has an offline version, and
this script was rehearsed entirely offline.

- **Automatic.** When the model fails or times out, a call falls back to the
  local provider by itself (`AI_FALLBACK_ENABLED`, on by default when `DEBUG`
  is on); the
  composer then shows **"Offline mode"**, the answer is headed **"Offline mode
  · matching passages"** and the check says **"Checked offline by word
  matching"**. Carry on with the script.
- **Deliberate (recommended when the model is slow, the free quota is used up,
  or the network is unreliable):** stop the server and restart it offline -
  takes 5 seconds and costs no quota:

  ```bash
  AI_PROVIDER=local .venv/bin/python manage.py runserver
  ```

  Nothing else changes: the seeded course, map, quiz, repair session (its
  questions already exist, nothing is generated), sentence check, reader
  highlight, "Searched your material for" (offline translation) and glossary
  hover all work. Only the model-only steps change: use the offline
  alternatives in the table (penicillin + strict mode; passages instead of a
  Bangla answer).
- **No internet at all:** the same offline server. Voice input is transcribed
  by the model on the server, so without internet it is unavailable (the
  button says so; Chrome may still use its own recognition if it can reach
  Google) - do not promise voice input.
- **What to say:** "Free AI models are rate-limited, and students are often
  offline - so StudyMate degrades instead of breaking: same concept map, same
  diagnosis, same checks, just without the model's prose."
- **Something looks stale or wrong:** `seed_showcase --reset` again (5 s) and
  reload the page.

## After the demo

`seed_showcase --reset` restores the starting state (Calvin cycle "Learning",
the demo quiz untaken). The reset deletes the course with its chats and
glossary cards; rerun `build_glossary` if you need them.
