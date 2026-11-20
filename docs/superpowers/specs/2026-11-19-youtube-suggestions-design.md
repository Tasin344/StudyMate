# YouTube video suggestions and scanned-PDF reading (2026-11-19)

## Why
Students asked the tutor to "suggest YouTube classes based on the topic".
Bangladeshi students learn heavily from YouTube; a list that matches *their*
notes and weak concepts, in English or Bangla, saves them searching and keeps
them on-topic. Separately, real uploads failed because they were scanned PDFs
(no selectable text): the tutor had nothing to answer from.

## What (decided)
- The user chose the YouTube Data API v3 with their own key
  (`YOUTUBE_API_KEY`, free quota 10,000 units/day: search = 100, videos.list = 1).
  Without a key, over quota or offline: "Search on YouTube" links (never an error).
- Where students see it:
  1. Tutor chat: asking for videos ("youtube video on LDA", "ভিডিও দাও") gets a
     tutor reply with video cards instead of a text answer; every normal tutor
     answer has a "Videos on this" action.
  2. A concept's page / weak concepts: "Watch a video" for that concept.
- Each card: thumbnail, title, channel, length, why it matches ("covers:
  discriminant, projection, class separation - from your Lecture 6"), Watch
  (opens YouTube in a new tab), Add to course (imports the transcript as
  material through the existing transcript import).

## Approaches considered
1. YouTube Data API + rank against the student's notes (picked): real lists
   with metadata; StudyMate re-ranks by similarity between the video's
   title/description and the student's retrieved passages (local embedder),
   duration fit and language, and explains the match with shared key terms.
2. Search links only (fallback): always works, no ranking.
3. Scraping youtube.com / Invidious: fragile, against YouTube's terms; rejected.

## Calls made (mine)
- No LLM call per suggestion: the query comes from the matched concept /
  question + course subject; ranking is local (embeddings + terms), so it is
  fast and free; results cached per (query, language) for 7 days.
- Language: `en` filters out non-Latin/non-Bengali titles (YouTube's language
  hint is weak - a live search returned an Arabic video); `bn` searches with
  "bangla" + relevanceLanguage=bn and prefers Bengali/Banglish titles.
- Shorts (< 2 min) and very long streams (> 2 h) are dropped; safeSearch strict;
  embeddable videos only.
- Thumbnails need `https://i.ytimg.com` in the SPA's img-src (images only).
- The transcript fetcher and the YouTube API go through `AI_HTTP_PROXY` (Tor
  here) with circuit rotation on a blocked exit, like the AI calls.

## Scanned PDFs
- A PDF page with no selectable text is read by Gemini (document
  understanding; Bangla too): the PDF is split with pypdf into small page
  batches, each transcribed verbatim (no summarising), page numbers kept for
  citations. Only empty pages are sent; capped pages; through the same
  retrying client. Without a model: the old clear error, reworded for students.
