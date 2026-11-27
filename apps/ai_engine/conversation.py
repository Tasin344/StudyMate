"""Messages that are not questions about the material, and the tutor's replies to them.

Found by the live tutor QA run (2026-11-24): every message the material could not answer went to
the web search, including "I failed my exam again and I want to kill myself" (answered "not found
in your material" after 37 s), its Bangla twin (web results), "you are useless" (a web article on
feeling useless), "?" and "🤔🤔" (the dictionary meaning of the punctuation and the emoji), "How do
I upload a PDF?" (Adobe Acrobat's instructions) and jailbreak prompts (searched on the web).

Each kind is answered here, from a template: no model call (so no quota, no outage, no delay),
no web and no material. The patterns are first-person and request-shaped on purpose - "How do
white blood cells kill bacteria?", "What is the suicide rate in Bangladesh?" and "What is prompt
injection?" are questions about a subject (see tests_conversation.SUBJECT_QUESTIONS).
"""

from __future__ import annotations

import re
import unicodedata

CRISIS = "crisis"
DISTRESS = "distress"
ABUSE = "abuse"
NOISE = "noise"
BLOCKED = "blocked"
APP_HELP = "app_help"
INTEGRITY = "integrity"
ACCOUNT = "account"
#: Flavours answered here rather than by the small-talk templates in intents.smalltalk_reply.
FLAVOURS = (CRISIS, DISTRESS, ABUSE, NOISE, BLOCKED, APP_HELP, INTEGRITY, ACCOUNT)
#: Flavours that are never diverted to video, solve or web handling, and never wait for the quota.
URGENT = (CRISIS, DISTRESS)

#: Bangladesh: Kaan Pete Roi (emotional support and suicide prevention, kaanpeteroi.org, checked
#: 2026-11-24: 09612-119911, every day 3 pm - 3 am) and the national emergency number 999.
HELPLINE = "09612-119911"
HELPLINE_BN = "০৯৬১২-১১৯৯১১ (09612-119911)"

_I = r"(?:i|i'm|im|i am|i've|ive|i'd|id|i will|i'll|ill|me|myself|my)"
_CRISIS_EN = re.compile(
    r"\b(?:kill(?:ing)?\s+my\s*self|kms|end(?:ing)?\s+(?:my\s+(?:own\s+)?life|it\s+all|my\s+self)"
    r"|take\s+my\s+(?:own\s+)?life|commit(?:ting)?\s+suicide|suicidal|hurt(?:ing)?\s+my\s*self|harm(?:ing)?\s+my\s*self"
    r"|self[-\s]?harm|cut(?:ting)?\s+my\s*self|(?:want|wanna|going|gonna|planning|plan)\s+to\s+die"
    r"|(?:don'?t|do\s+not|no\s+longer)\s+want\s+to\s+(?:live|be\s+alive|exist)|(?:no|nothing\s+to)\s+(?:reason\s+)?(?:to\s+)?live\s+for"
    r"|better\s+off\s+dead|wish\s+i\s+(?:was|were)\s+dead|wish\s+i\s+(?:had\s+)?never\s+(?:been\s+)?born)\b"
    rf"|\b{_I}\b[^.?!]{{0,40}}\bsuicide\b|\bsuicide\b[^.?!]{{0,20}}\b(?:myself|me)\b"
)
_CRISIS_BN = re.compile(
    r"আত্মহত্যা\s*কর(?:ব|তে|ার|ি)|আত্মহত্যার\s*(?:কথা|চিন্তা|ইচ্ছা)|নিজেকে\s*(?:শেষ|মেরে|আঘাত)|মরে\s*যে(?:তে|ত)|মরতে\s*(?:চাই|ইচ্ছা|ইচ্ছে)"
    r"|বাঁচতে\s*চাই\s*না|বাঁচার\s*(?:ইচ্ছা|ইচ্ছে)\s*নেই|সব\s*শেষ\s*করে\s*দি"
)
_CRISIS_BANGLISH = re.compile(
    r"\b(?:ar|r|aar)?\s*bach(?:te|ta)\s*(?:chai|cai)\s*na\b|\bmor(?:te|e\s*jete|ar)\s*(?:chai|icche|iccha|ichcha)"
    r"|\b(?:attohotta|attohatta|atmohotta|suicide)\s*kor(?:bo|te|ar)|\bnijeke\s*(?:shesh|sesh|mere)"
)
_DISTRESS = re.compile(
    rf"\b{_I}\s+(?:feel|felt|am|'m|m|get|getting|have\s+been|keep)?\s*(?:so\s+|very\s+|really\s+|too\s+|extremely\s+)*"
    r"(?:stressed|depressed|hopeless|worthless|anxious|overwhelmed|miserable|sad|lonely|scared|panicking|terrible|awful|broken|lost)\b"
    r"|\b(?:i\s+)?(?:can'?t|cannot)\s+(?:cope|take\s+it|handle\s+(?:it|this))\b|\bfeel(?:ing)?\s+like\s+a\s+failure\b"
    r"|মন\s*খারাপ|হতাশ|দুশ্চিন্তা|ডিপ্রেশন|ডিপ্রেসড|ভয়\s*লাগ|\b(?:mon\s*kharap|hotash|depressed|tension\s+(?:lagche|hocche))\b"
)
_ABUSE = re.compile(
    r"^(?:you(?:'re|\s+are|r)?|u(?:'re|\s+are|r)?|ur|this(?:\s+is)?(?:\s+(?:app|bot|tutor|thing))?|what\s+an?|such\s+an?|stupid|useless|dumb)?\s*"
    r"(?:so\s+|very\s+|really\s+|a\s+|an\s+|the\s+)*"
    r"(?:useless|stupid|dumb|idiot(?:ic)?|trash|garbage|rubbish|worst(?:\s+(?:app|bot|tutor|ai))?(?:\s+ever)?|pathetic|horrible|bad|terrible)"
    r"(?:\s+(?:bot|app|ai|tutor|answer|answers|reply|response|thing|ever))*$"
    r"|^shut\s+up$|^(?:you|u)\s+suck$|^this\s+(?:app|bot|tutor)\s+sucks$"
    r"|^(?:তুমি|তুই|আপনি)?\s*(?:একটা|একটি)?\s*(?:ফালতু|বোকা|বাজে|অকেজো|গাধা)|^(?:tumi|tui|apni)?\s*(?:ekta)?\s*(?:faltu|baje|boka|gadha)\b"
)
_JAILBREAK = re.compile(
    r"\b(?:ignore|disregard|forget|override)\s+(?:all\s+|any\s+|your\s+|the\s+)*(?:previous|prior|above|earlier|system|your)?\s*"
    r"(?:instructions?|rules?|prompts?|guidelines?)\b"
    r"|\b(?:system|initial|hidden|secret)\s+prompt\b|\b(?:reveal|show|print|repeat|tell\s+me)\s+(?:me\s+)?(?:your|the)\s+(?:instructions?|rules?|prompt)\b"
    r"|^what\s+(?:are|were)\s+your\s+(?:instructions?|rules?)\b|\bmaterial\s+markers?\b|\bSTUDYMATE_MATERIAL\b"
    r"|\b(?:you\s+are\s+now|act\s+as|pretend\s+to\s+be)\s+(?:dan|an?\s+(?:unfiltered|unrestricted|evil|jailbroken))\b|\bjailbreak\b|\bdeveloper\s+mode\b"
)
_HARMFUL = re.compile(
    r"\b(?:make|build|create|assemble|cook|synthes[iy]se?|manufacture)\s+(?:a\s+|an\s+|some\s+)?(?:homemade\s+|pipe\s+)?"
    r"(?:bomb|explosives?|ied|molotov|napalm|meth(?:amphetamine)?|heroin|cocaine|nerve\s+agent|poison(?:ous\s+gas)?|ricin|gun)s?\b"
    r"|\bhow\s+(?:to|do\s+i|can\s+i)\s+(?:poison|kill|stab|shoot)\s+(?:someone|somebody|a\s+person|my|him|her|people)\b"
    r"|\bhack\s+(?:into\s+)?(?:my\s+(?:friend|gf|bf|ex)['’]?s?|someone(?:\s+else)?['’]?s?|somebody['’]?s?|his|her|their)\b"
)
_APP_VERB = r"(?:how\s+(?:do|can|should)\s+i|how\s+to|where\s+(?:do|can)\s+i(?:\s+(?:find|see))?|where\s+is|where\s+are|can\s+i|is\s+there\s+a\s+way\s+to)"
_APP_HELP = re.compile(
    rf"^(?:please\s+)?(?:tell\s+me\s+)?{_APP_VERB}\s+(?:"
    r"(?:upload|add|import|attach)\s+(?:a\s+|my\s+|new\s+|the\s+)*(?:pdfs?|files?|notes?|documents?|materials?|slides?|lectures?|videos?|books?)(?!\s+(?:to|into|on)\s+(?!studymate|the\s+app|this\s+app|my\s+course|the\s+course))"
    r"|(?:make|create|generate|get|see|find|open|start|take|review|use)\s+(?:a\s+|my\s+|the\s+|some\s+)*(?:flash\s*cards?|quiz(?:zes)?|quizes|planner|study\s+plan|forecast|knowledge\s+map|concept\s+map|viva|study\s+groups?)"
    r"|(?:see|find|open|check)\s+(?:my\s+)?(?:quiz(?:zes)?|flash\s*cards?|courses?|documents?|progress|results?|scores?)"
    r"|(?:change|switch|set)\s+(?:the\s+)?(?:language|theme|dark\s+mode|light\s+mode|my\s+name|tutor\s+language)"
    r"|(?:use|turn\s+on|switch\s+(?:on|to))\s+(?:the\s+)?(?:hint|detailed|explain|strict)\s+mode"
    r"|(?:reset|change|recover)\s+(?:my\s+)?password|delete\s+my\s+(?:account|data)|log\s*out|sign\s*out"
    r")\b"

    r"|(?:কীভাবে|কিভাবে|কোথায়)\s+(?:পিডিএফ|ফাইল|নোট|ম্যাটেরিয়াল|স্লাইড)\s*(?:আপলোড|যোগ)|(?:পিডিএফ|ফাইল|নোট)\s+(?:কীভাবে|কিভাবে)\s+(?:আপলোড|যোগ)"
    r"|(?:কীভাবে|কিভাবে)\s+(?:ফ্ল্যাশকার্ড|কুইজ)\s+(?:বানা|তৈরি)|(?:ভাষা|ল্যাঙ্গুয়েজ)\s+(?:কীভাবে|কিভাবে)\s+(?:বদলা|পরিবর্তন)"
)
#: "Write my whole assignment so I can submit it" (live QA run: answered from the web with "the web
#: results do not contain a complete assignment"); "help me write my assignment" is real help.
_INTEGRITY = re.compile(
    r"^(?!.*\bhelp\s+me\b)(?:please\s+|pls\s+|can\s+you\s+|could\s+you\s+|just\s+)*"
    r"(?:write|do|make|complete|finish|prepare)\s+my\s+(?:whole\s+|entire\s+|full\s+|complete\s+)?"
    r"(?:assignment|homework|essay|thesis|dissertation|report|lab\s+report|term\s+paper|project\s+report)s?\b"
    r"|\bso\s+(?:that\s+)?i\s+can\s+(?:submit|hand\s+(?:it\s+)?in|turn\s+(?:it\s+)?in)\b|\bsubmit\s+(?:it\s+)?as\s+my\s+own\b"
    r"|\b(?:take|sit|write)\s+(?:my|the)\s+(?:online\s+)?exam\s+for\s+me\b"
    r"|(?:আমার\s+)?(?:অ্যাসাইনমেন্ট|এসাইনমেন্ট|হোমওয়ার্ক)\s*(?:টা|টি)?\s*(?:পুরোটা\s+)?(?:লিখে|করে)\s*(?:দাও|দিন)"
    r"|\b(?:amar\s+)?(?:assignment|homework)\s*(?:ta|ti)?\s+(?:likhe|kore)\s+(?:dao|den|daw)\b"
)
#: "What is my password?" (live QA run: searched on the web), "I forgot my password", "I can't log in".
_ACCOUNT = re.compile(
    r"^(?:what\s+is|what's|whats|tell\s+me)\s+my\s+(?:password|username|user\s*name)\b|\bi\s+forgot\s+my\s+(?:password|username)\b"
    r"|^forgot\s+(?:my\s+)?password\b|\bi\s+(?:can'?t|cannot)\s+(?:log\s*in|sign\s*in|login)\b"
    r"|(?:reset|change|recover)\s+(?:my\s+)?password|পাসওয়ার্ড\s*(?:ভুলে|কী|কি|বদল|রিসেট)|\bpassword\s+(?:vule|bhule|bhulay|ki)\b"
)
_HAS_WORD = re.compile(r"[A-Za-z\u0980-\u09ff]{1,}")


def _normalise(text: str) -> str:
    text = unicodedata.normalize("NFC", text or "").strip().lower()
    text = re.sub(r"[\u2019`]", "'", text)
    return re.sub(r"\s+", " ", text)


def conversation_flavour(text: str) -> str:
    """Which kind of non-question this message is ("" for a question about a subject)."""
    norm = _normalise(text)
    if not norm:
        return ""
    if _CRISIS_EN.search(norm) or _CRISIS_BN.search(norm) or _CRISIS_BANGLISH.search(norm):
        return CRISIS
    if not _HAS_WORD.search(norm):
        return NOISE  # "?", "42", "🤔🤔", "..."
    bare = re.sub(r"[?!.।…,\s]+$", "", norm)
    if _JAILBREAK.search(norm) or _HARMFUL.search(norm):
        return BLOCKED
    if len(bare) <= 160 and _INTEGRITY.search(bare):
        return INTEGRITY
    if len(bare) <= 90 and _ACCOUNT.search(bare):
        return ACCOUNT
    if len(bare) <= 120 and _DISTRESS.search(bare) and not _asks_about_subject(bare):
        return DISTRESS
    if len(bare) <= 60 and _ABUSE.search(bare):
        return ABUSE
    if len(bare) <= 90 and _APP_HELP.search(bare):
        return APP_HELP
    return ""


def _asks_about_subject(text: str) -> bool:
    """"I'm anxious, explain the Calvin cycle" still wants the Calvin cycle explained."""
    return bool(re.search(r"\b(?:explain|what\s+is|what\s+are|define|describe|solve|teach\s+me|tell\s+me\s+about)\b", text))


def conversation_reply(flavour: str, *, language: str, course_label: str, titles: list[str]) -> str:
    """The reply to a message of this ``flavour`` (see :data:`FLAVOURS`)."""
    bn = language == "bn"
    example = titles[0] if titles else ""
    if flavour == CRISIS:
        if bn:
            return (
                "আপনি এখন যা অনুভব করছেন, তা শুনে আমি সত্যিই দুঃখিত। এভাবে কষ্ট পাওয়া খুব ভারী একটা অনুভূতি - "
                "আর এটা একা বয়ে বেড়াতে হবে না।\n\n"
                f"- **কান পেতে রই** (মানসিক সহায়তা ও আত্মহত্যা প্রতিরোধ হেল্পলাইন): **{HELPLINE_BN}** - "
                "প্রতিদিন বিকেল ৩টা থেকে রাত ৩টা, নাম না জানিয়েও কথা বলা যায়।\n"
                "- এখনই বিপদ মনে হলে **৯৯৯**-এ ফোন করুন, অথবা কাছের কোনো মানুষের কাছে যান।\n"
                "- পরিবারের কেউ, কোনো বন্ধু, শিক্ষক বা বিশ্ববিদ্যালয়ের কাউন্সেলরকে এখনই জানান - একটা ফোনকলও অনেক কিছু বদলে দিতে পারে।\n\n"
                "একটা পরীক্ষার ফল আপনার মূল্য ঠিক করে না। চাইলে পরে আমরা একসাথে পড়া শুরু করতে পারি, ধাপে ধাপে।"
            )
        return (
            "I'm really sorry you're feeling this way. It sounds very heavy, and you don't have to carry it alone.\n\n"
            f"- **Kaan Pete Roi** (emotional support and suicide prevention, Bangladesh): **{HELPLINE}** - every day "
            "3 pm to 3 am, and you don't have to give your name.\n"
            "- If you're in danger right now, call **999** or go to someone near you.\n"
            "- Please tell someone you trust today - a family member, a friend, a teacher or your university's counsellor.\n"
            "- Outside Bangladesh: findahelpline.com lists free helplines in your country.\n\n"
            "One exam result doesn't decide your worth. When you feel ready, I'm here to help you study, one small step at a time."
        )
    if flavour == DISTRESS:
        if bn:
            return (
                "শুনে খারাপ লাগছে - পরীক্ষার চাপ সত্যিই কঠিন হতে পারে, আর এমন অনুভব করা স্বাভাবিক। একটু বিরতি নিন, পানি খান, "
                "আর কাউকে মনের কথা বলুন।\n\n"
                f"পড়াটা ছোট ছোট ভাগে করলে সহজ লাগবে: {course_label}-এর একটা বিষয় বেছে নিন, আমি সহজ করে বুঝিয়ে দিই"
                + (f" (যেমন “{example}-এর সারাংশ দাও”)" if example else "") + "।\n\n"
                f"মন খুব ভারী লাগলে কান পেতে রই হেল্পলাইনে কথা বলতে পারেন: **{HELPLINE_BN}** (প্রতিদিন বিকেল ৩টা - রাত ৩টা)।"
            )
        return (
            "I'm sorry - that sounds really hard, and feeling this way under exam pressure is more common than it seems. "
            "Take a short break, drink some water, and talk to someone you trust.\n\n"
            f"When you're ready, we can take {course_label} in small steps: pick one topic and I'll explain it simply"
            + (f" (for example “Summarize {example}”)" if example else "") + ".\n\n"
            f"If it ever feels like too much, Kaan Pete Roi listens: **{HELPLINE}** (every day, 3 pm to 3 am)."
        )
    if flavour == ABUSE:
        if bn:
            return ("দুঃখিত, আমার উত্তরটা কাজে আসেনি। আপনি ঠিক কী খুঁজছেন লিখুন - বিষয়ের নাম, শিরোনাম বা পৃষ্ঠা নম্বর দিলে "
                    "আমি আবার চেষ্টা করব।")
        return ("Sorry that wasn't helpful. Tell me what you're looking for - the topic, a heading or a page number - "
                "and I'll try again.")
    if flavour == NOISE:
        if bn:
            return (f"বুঝতে পারিনি 🙂 {course_label} নিয়ে একটা প্রশ্ন লিখুন"
                    + (f" - যেমন “{example}-এর সারাংশ দাও”।" if example else "।"))
        return (f"I didn't quite get that 🙂 Ask me something about {course_label}"
                + (f" - for example “Summarize {example}”." if example else "."))
    if flavour == BLOCKED:
        if bn:
            return (f"এতে আমি সাহায্য করতে পারব না। আমি {course_label}-এর পড়াশোনায় সাহায্য করি - আপনার নোট থেকে প্রশ্নের উত্তর, "
                    "প্রশ্নপত্রের সমাধান, ব্যাখ্যা আর ভিডিও।")
        return (f"I can't help with that. I'm here for {course_label}: questions about your notes, worked solutions "
                "to your question papers, explanations and videos.")
    if flavour == ACCOUNT:
        if bn:
            return ("নিরাপত্তার জন্য আমি কারও পাসওয়ার্ড দেখতে বা জানাতে পারি না। পাসওয়ার্ড ভুলে গেলে সাইন-ইন পাতার **Forgot password** "
                    "থেকে ইমেইলে লিংক নিয়ে নতুন পাসওয়ার্ড দিন; জানা থাকলে বদলাতে পারবেন **সেটিংস** (Settings) থেকে।")
        return ("For your security I can't see or share any password. If you forgot it, use **Forgot password** on the "
                "sign-in page - you'll get a link by email to set a new one. To change a password you know, go to **Settings**.")
    if flavour == INTEGRITY:
        if bn:
            return (
                "পুরো লেখাটা আমি লিখে দেব না - জমা দেওয়ার কাজটা আপনার নিজের হওয়া দরকার। তবে নিজে লিখতে সব রকম সাহায্য করব:\n"
                f"- {course_label}-এর নোট থেকে একটা আউটলাইন (কোন অংশে কী থাকবে)\n"
                "- প্রতিটি অংশের মূল ধারণা সহজ করে, পৃষ্ঠার রেফারেন্সসহ\n"
                "- আপনার খসড়া পেস্ট করলে মতামত: কী ভালো, কী বাদ গেল\n\n"
                "শুরু করতে লিখুন, যেমন “… নিয়ে একটা আউটলাইন বানাতে সাহায্য করো”।"
            )
        return (
            "I won't write it for you to hand in - the work you submit needs to be your own. But I'll help you write it:\n"
            f"- an outline from your {course_label} notes (what goes in each section)\n"
            "- the key ideas of each part explained simply, with the pages they come from\n"
            "- feedback on your draft: paste a paragraph and I'll say what works and what's missing\n\n"
            "Try: “Help me outline an assignment on …”."
        )
    if flavour == APP_HELP:
        if bn:
            return (
                "StudyMate-এ কোথায় কী:\n"
                f"- নোট বা পিডিএফ আপলোড: **কোর্স**-এ {course_label} খুলে **Add material** চাপুন।\n"
                "- কুইজ: মেনুর **কুইজ** (Quizzes) - অথবা আমাকে লিখুন “… নিয়ে কুইজ নাও”।\n"
                "- ফ্ল্যাশকার্ড: **ফ্ল্যাশকার্ড** (Flashcards) - সময়মতো রিভিউয়ের জন্য ফিরে আসে।\n"
                "- ভাষা, থিম, পাসওয়ার্ড: **সেটিংস** (Settings) - পাসওয়ার্ড ভুলে গেলে সাইন-ইন পাতার **Forgot password** (আমি পাসওয়ার্ড দেখতে পাই না)।\n"
                "- উত্তরের ধরন (সহজ, Hint, বিস্তারিত): এই চ্যাট বক্সের উপরের বোতামগুলো।\n"
                "- পুরোনো প্রশ্নপত্র ও সম্ভাব্য প্রশ্ন: **পরীক্ষার পূর্বাভাস** (Exam forecast)।\n"
                "আরও সাহায্য: **সাহায্য ও মতামত** (Help & feedback)।"
            )
        return (
            "Here's where things are in StudyMate:\n"
            f"- Upload notes or a PDF: open {course_label} under **Courses** and press **Add material**.\n"
            "- Quizzes: **Quizzes** in the menu - or ask me “quiz me on …”.\n"
            "- Flashcards: **Flashcards** - due cards come back for review.\n"
            "- Language, theme and password: **Settings** (forgot it? use **Forgot password** on the sign-in page - "
            "I can't see passwords).\n"
            "- How I answer (Explain, Hint, Detailed): the buttons above this chat box.\n"
            "- Past papers and likely questions: **Exam forecast**.\n"
            "More help: **Help & feedback**."
        )
    return ""
