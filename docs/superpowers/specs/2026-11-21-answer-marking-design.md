# Answer marking: a written answer marked out of the question's marks

Date: 2026-11-21. Item 3 of docs/superpowers/plans/2026-11-21-review-improvements.md.

## Why
Bangladeshi university exams are handwritten long answers (an 8- or 12-mark "Explain ..." question).
StudyMate already predicts which questions come (forecast) and gives typed-answer feedback out of
100, but the student cannot practise the actual exam act: write an answer to a real past question
and learn how many of its marks it would get, and why.

## What the student does
1. Picks a question: from the course's past papers (label, marks, concepts) - also linked from each
   forecast question - or types their own question and its marks.
2. Answers it: photographs the handwritten page(s) (up to 4) or types.
3. Photos are read first (Gemini, verbatim, unreadable words as `[?]`); the student checks and
   corrects the transcript, so a misread word never costs marks. Then "Mark it".
4. Result: "5.5 / 8"; a marking scheme of 2-8 points that adds up to the question's marks, each
   made / partly made / missing, with the student's own words that earned it and the page of the
   material that supports it; statements that are wrong; an examiner's comment; a model answer of
   exam length; one thing to do next time. History per course.
5. The concepts of the question (past-question links, else concepts the question names) get the
   score as mastery evidence (`MasteryEvent.Source.WRITTEN`), so the map, forecast marks at risk
   and watch plan react.

## Trust rules (deterministic, after the model)
- Marks per point are rescaled so the scheme sums to the question's marks; awards clamped to the
  point and rounded to 0.5; the total is the sum (never the model's arithmetic).
- A quote that is not in the student's answer (normalised) is dropped - no invented evidence.
- Sources are only passage numbers that were in the prompt, mapped to document + page.
- Photos are not stored: only the transcript (privacy; the 4 GB server).

## Offline
The local provider marks extractively: the scheme is the material's sentences closest to the
question (marks split evenly), a point is made/partial by word overlap with the answer. Photo
reading needs Gemini: without it the photo option says so and offers typing.

## Pieces
- `apps/learner/marking.py` (read_photos, mark, payload), model `WrittenAnswer` (+admin).
- `GeminiClient.read_file(data, mime_type, ...)` generalises `read_pdf`.
- API: `GET learner/answers/questions/?course=`, `POST learner/answers/read/` (photos -> text),
  `GET/POST learner/answers/` (history / mark), `GET/DELETE learner/answers/<id>/`.
- Settings: `MARKING_MAX_PHOTOS` (4), `MARKING_MAX_PHOTO_MB` (8), `MARKING_DEFAULT_MARKS` (10).
- SPA: `#/mark/<course>[?q=<past question>]`; entry points: Study tools > Practise, forecast questions.
