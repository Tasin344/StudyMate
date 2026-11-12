# Bangla (বাংলা) glossary for the StudyMate interface

Audience: university students in Bangladesh. Use standard Bangladeshi Bangla (প্রমিত বাংলা),
the polite **আপনি** form, and short imperative labels ending in **-ুন** (যোগ করুন, সংরক্ষণ করুন).
Keep widely used English technical words in Bangla script (transliterated) when that is
what students actually say; translate everyday words.

> **Review needed:** these translations were written for the first release of the Bangla
> interface and must be reviewed by a native speaker before release. The legal pages
> (#/privacy, #/terms) carry a note that the English version is authoritative.

## Rules

- Product name stays Latin: **StudyMate**, **StudyMate AI**, **AI**, **Google Gemini**, **PDF**, **ZIP**, **CSV**.
- Numbers, dates and times are formatted by `Intl` with `bn-BD` (Bengali digits, Bangla month
  names) - never hard-code digits in catalog strings; use `{count}` / `{date}` placeholders.
- Bangla nouns do not change for plural: a Bangla entry is a plain string even where the
  English entry has `one`/`other` forms.
- Keep placeholders (`{name}`) exactly as in English; move them where Bangla word order needs them.
- No letter-spacing or ALL CAPS styling is applied to Bangla (handled in `styles.css`).
- Use the Bangla dari (।) to end sentences; keep `?`, `!`, `…`, `·`, `→` as they are.

## Terms

| English | বাংলা | Notes |
|---|---|---|
| course | কোর্স | |
| quiz / quizzes | কুইজ | |
| flashcard | ফ্ল্যাশকার্ড | |
| deck | ডেক | flashcard deck |
| tutor | টিউটর | AI tutor = AI টিউটর |
| planner | প্ল্যানার | |
| deadline | ডেডলাইন | |
| upload | আপলোড | verb: আপলোড করুন |
| document | ডকুমেন্ট | |
| library | লাইব্রেরি | |
| note | নোট | |
| review (flashcards) | রিভিউ | daily review = দৈনিক রিভিউ |
| dashboard | ড্যাশবোর্ড | |
| analytics | অ্যানালিটিক্স | |
| progress | অগ্রগতি | |
| knowledge map | নলেজ ম্যাপ | |
| exam | পরীক্ষা | exam prep = পরীক্ষার প্রস্তুতি |
| assignment | অ্যাসাইনমেন্ট | |
| task | টাস্ক | |
| session | সেশন | study session = পড়ার সেশন |
| streak | স্ট্রিক | day streak = দিনের স্ট্রিক |
| study group | স্টাডি গ্রুপ | |
| share / shared | শেয়ার / শেয়ার করা | |
| link | লিংক | |
| import | ইমপোর্ট | |
| export | এক্সপোর্ট | |
| source / citation | সূত্র | |
| question / answer | প্রশ্ন / উত্তর | |
| score | স্কোর | |
| account | অ্যাকাউন্ট | |
| profile | প্রোফাইল | |
| settings | সেটিংস | |
| password | পাসওয়ার্ড | |
| sign in / sign out | সাইন ইন / সাইন আউট | |
| create account / sign up | অ্যাকাউন্ট তৈরি করুন | |
| email | ইমেইল | |
| verify | যাচাই করুন | |
| notification | নোটিফিকেশন | |
| reminder | রিমাইন্ডার | |
| push notification | পুশ নোটিফিকেশন | |
| device | ডিভাইস | |
| offline / sync | অফলাইন / সিঙ্ক | |
| calendar | ক্যালেন্ডার | |
| privacy policy | গোপনীয়তা নীতি | |
| terms of service | সেবার শর্তাবলি | |
| help & feedback | সাহায্য ও মতামত | |
| save | সংরক্ষণ করুন | status "Saved" = সংরক্ষিত |
| delete | মুছে ফেলুন | |
| cancel | বাতিল | |
| edit | এডিট করুন | |
| rename | নাম বদলান | |
| search | খুঁজুন | |
| generate | তৈরি করুন | AI generation |
| retry / try again | আবার চেষ্টা করুন | |
| loading | লোড হচ্ছে… | |
| today / tomorrow / yesterday | আজ / আগামীকাল / গতকাল | |
| overdue | সময় পেরিয়ে গেছে | |
| due | জমার সময় / বাকি | "3 cards due" = ৩টি কার্ড বাকি |
| light / dark mode | লাইট মোড / ডার্ক মোড | |
| install | ইনস্টল | |
