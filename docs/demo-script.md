# StudyMate live demo: 7 minutes

Three things no other study app does, shown on one seeded course
("BIO 101 - Photosynthesis") and one seeded student (Nusrat, user `showcase`):

1. **"Why am I getting this wrong?"** - a learner model on a concept map built
   from the student's own slides finds the *prerequisite* behind her mistakes.
2. **"Every sentence checked"** - the tutor verifies each sentence of its answer
   against the material and opens the exact evidence.
3. **"Ask in Bangla or Banglish"** - questions in Bangla or Banglish find the
   English slides.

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
3. **Bangla glossary cards (model, optional).** After the reset:

   ```bash
   COURSE=$(.venv/bin/python manage.py shell -c "from apps.courses.models import Course; print(Course.objects.get(owner__username='showcase', code='BIO 101').pk)")
   .venv/bin/python manage.py build_glossary --course "$COURSE" --batch 30   # one model call
   ```

   Without it a key-term hover shows the English definition and says
   "Bangla explanation not written yet: English definition shown."
4. **Browser.** Sign in as `showcase`, English interface, dark theme, window
   about 1440x900 (or zoom to 110%). Dismiss the "Install StudyMate" banner.
   Open two tabs: **Dashboard** (`#/`) and **Tutor** (`#/chat`).
5. **Provider check.** In the Tutor, the composer shows **"Offline mode"**
   when the local provider answers; with a model it shows the model's name.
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

What the audience should notice, in one line each:

- The map and its arrows come from *her* material; nobody drew them.
- Failing the Calvin cycle blames the light reactions, with a one-click fix.
- Every tutor sentence carries a verdict, and one click shows the evidence.
- A Banglish or Bangla question finds English slides, and says what it searched for.
- It all still works with the internet unplugged (say this if you used the offline path).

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
- **No internet at all:** the same offline server; the microphone button is
  hidden when the browser cannot do speech recognition, so do not promise voice
  input.
- **What to say:** "Free AI models are rate-limited, and students are often
  offline - so StudyMate degrades instead of breaking: same concept map, same
  diagnosis, same checks, just without the model's prose."
- **Something looks stale or wrong:** `seed_showcase --reset` again (5 s) and
  reload the page.

## After the demo

`seed_showcase --reset` restores the starting state (Calvin cycle "Learning",
the demo quiz untaken). The reset deletes the course with its chats and
glossary cards; rerun `build_glossary` if you need them.
