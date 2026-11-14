"""What kind of message did the student send the tutor?

* ``smalltalk`` - a greeting, "are you there?", "thanks", "what can you do?".
  Searching the material for these finds nothing and the tutor used to answer
  "not found in your uploaded material"; they get a short, friendly reply
  that says what the tutor can do instead.
* ``overview`` - "summarize the pdf of proposal", "what the proposal says?",
  "key ideas". A similarity search returns the few passages that share words
  with the request, not the document; these read passages spread over the
  named document (or every document of the course).
* ``question`` - everything else: the normal retrieval-augmented answer.

The classifier is deterministic (no model call), works for English, Banglish
and Bengali script, and errs towards ``question``: a message is small talk
only when *all* of it is small talk ("hi, what is chlorophyll?" is a
question).
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

SMALLTALK = "smalltalk"
OVERVIEW = "overview"
QUESTION = "question"

# -- small talk -------------------------------------------------------------
_GREETING = (
    r"hi|hii+|hello+|hey|hiya|yo|hey there|hi there|hello there|good (?:morning|afternoon|evening|night|day)"
    r"|assalamu ?alaikum|as-?salamu ?alaikum|assalamualaikum|salam|salaam|namaskar|adab"
)
_PRESENCE = (
    r"(?:are )?(?:you|u) (?:there|here|online|awake|alive|available)|anyone (?:there|here)|you there"
    r"|tumi (?:ki )?acho|apni (?:ki )?achen|acho|achen|kemon acho|kemon achen|how are you|how r u"
)
_THANKS = (
    r"thanks?(?: a lot| so much| very much)?|thank you(?: so much| very much)?|thx|ty|tysm"
    r"|ok|okay|okey|k|cool|great|nice|good|got it|alright|all right|fine|perfect|awesome"
    r"|dhonnobad|dhonyobad|dhonnobaad|shukriya|bye|goodbye|see you"
)
_IDENTITY = (
    r"who are you|what are you|what can you do|what do you do|how (?:can|do) you help(?: me)?|help|help me"
    r"|how does this work|tumi ke|apni ke|ki korte paro|ki korte paren"
)
_BENGALI_SMALLTALK = (
    r"হ্যালো|হাই|সালাম|আসসালামু ?আলাইকুম|নমস্কার|আদাব|ধন্যবাদ|শুভ সকাল|শুভ রাত্রি"
    r"|তুমি কি আছো|তুমি আছো|আপনি কি আছেন|আপনি আছেন|আছো|আছেন|কেমন আছো|কেমন আছেন"
    r"|তুমি কে|আপনি কে|তুমি কী করতে পারো|আপনি কী করতে পারেন|ঠিক আছে|আচ্ছা"
)
_SMALLTALK_PHRASE = rf"(?:{_GREETING}|{_PRESENCE}|{_THANKS}|{_IDENTITY}|{_BENGALI_SMALLTALK})"
_SMALLTALK_RE = re.compile(rf"^{_SMALLTALK_PHRASE}(?:[\s,.;!]+{_SMALLTALK_PHRASE})*$")

# -- whole-document requests -----------------------------------------------
_OVERVIEW_RE = re.compile(
    r"\b(?:summari[sz]e|sumari[sz]e|summeri[sz]e|summary|summery|sumary|summarisation|summarization"
    r"|sum up|overview|tl;?dr|gist|recap|outline"
    r"|main (?:points?|ideas?|takeaways?)|key (?:ideas?|points?|takeaways?|concepts?))\b"
    r"|\bwhat\s+(?:does\s+|do\s+|did\s+)?(?:the\s+|this\s+|that\s+|my\s+|our\s+)?[\w.-]+(?:\s+[\w.-]+){0,3}\s+says?\b"
    r"|\bwhat(?:'s|\s+is|\s+are)\s+(?:this|the|these|that|my)\s+[\w.-]+(?:\s+[\w.-]+){0,3}\s+about\b"
    r"|\b(?:songkhepe|shongkhepe|sarangsho|saransho|sharangsho)\b"
    r"|সারাংশ|সারসংক্ষেপ|সংক্ষেপে|মূল (?:বিষয়|পয়েন্ট|কথা|ধারণা)"
)

#: Words that say "summarize" or fill the sentence; what is left names the document.
_FILLER = set(
    """summarize summarise sumarize sumarise summerize summerise summary summery sumary summarisation summarization
    sum up overview tldr tl dr gist recap outline main key ideas idea points point takeaways takeaway concepts concept
    give me provide write make show tell can could would you please pls plz a an the of this that these those my our
    what whats is are does do did say says about in short brief briefly quick quickly entire whole full all
    pdf document documents doc docs file files uploaded upload material materials
    ta koro korun dao den daw bolo bolun er ki""".split()
)
_BENGALI_FILLER = {"সারাংশ", "সারসংক্ষেপ", "সংক্ষেপে", "দাও", "দিন", "করো", "করুন", "বলো", "বলুন", "মূল", "বিষয়", "পয়েন্ট", "কথা", "ধারণা", "এর", "কী"}


@dataclass
class Intent:
    kind: str
    #: For ``overview``: the words that may name a document ("proposal").
    topic: list[str] = field(default_factory=list)
    #: For ``smalltalk``: greeting, presence, thanks or identity.
    flavour: str = ""


def _normalise(text: str) -> str:
    text = unicodedata.normalize("NFC", text or "").strip().lower()
    text = re.sub(r"[\u2019']", "'", text)
    text = re.sub(r"[?।!.…\s]+$", "", text)  # trailing punctuation (incl. the Bangla danda)
    return re.sub(r"\s+", " ", text).strip()


def _flavour(text: str) -> str:
    if re.search(rf"^(?:{_THANKS})\b|ধন্যবাদ", text):
        return "thanks"
    if re.search(rf"\b(?:{_IDENTITY})\b|তুমি কে|আপনি কে|করতে পার", text):
        return "identity"
    if re.search(rf"(?:{_PRESENCE})|আছো|আছেন", text):
        return "presence"
    return "greeting"


def classify_intent(question: str) -> Intent:
    text = _normalise(question)
    if not text:
        return Intent(QUESTION)
    if len(text) <= 60 and _SMALLTALK_RE.match(text):
        return Intent(SMALLTALK, flavour=_flavour(text))
    if _OVERVIEW_RE.search(text):
        words = re.findall(r"[\w\u0980-\u09FF]+", text.replace("tl;dr", " "))
        topic = [w for w in words if w not in _FILLER and w not in _BENGALI_FILLER and not w.isdigit()]
        return Intent(OVERVIEW, topic=topic)
    return Intent(QUESTION)


def title_matches(topic: list[str], title: str) -> bool:
    """Does a topic word name this document ("proposal" ~ "SDP Proposal.pdf")?"""
    words = re.findall(r"[\w\u0980-\u09FF]+", (title or "").lower())
    for wanted in topic:
        if len(wanted) < 3:
            continue
        for word in words:
            if word == wanted or (len(wanted) >= 4 and (word.startswith(wanted) or wanted.startswith(word) and len(word) >= 4)):
                return True
    return False


def smalltalk_reply(intent: Intent, *, language: str, course_label: str, titles: list[str]) -> str:
    """A short reply that says what the tutor can do with *this* course."""
    shown = titles[:3]
    more = len(titles) - len(shown)
    if language == "bn":
        opening = {
            "thanks": "আপনাকেও ধন্যবাদ! 😊",
            "identity": "আমি StudyMate-এর টিউটর।",
            "presence": "হ্যাঁ, আমি আছি!",
        }.get(intent.flavour, "হ্যালো!")
        if not titles:
            return (f"{opening} আমি {course_label} কোর্সের টিউটর। এই কোর্সে এখনো কোনো ম্যাটেরিয়াল নেই - "
                    "নোট বা স্লাইড আপলোড করুন, তারপর সেগুলো নিয়ে যেকোনো প্রশ্ন করুন।")
        listed = ", ".join(f"“{t}”" for t in shown) + (f" এবং আরও {more}টি" if more > 0 else "")
        return (
            f"{opening} আমি {course_label} কোর্সের টিউটর - আপনার আপলোড করা ম্যাটেরিয়াল ({listed}) থেকে উত্তর দিই, "
            "প্রতিটি উত্তরের সাথে পৃষ্ঠার রেফারেন্সসহ।\n\nজিজ্ঞেস করে দেখতে পারেন:\n"
            f"- “{shown[0]}-এর সারাংশ দাও”\n- আপনার নোটের কোনো বিষয় নিয়ে প্রশ্ন\n"
            "- ধাপে ধাপে সাহায্যের জন্য Hint মোড"
        )
    opening = {
        "thanks": "You're welcome! 😊",
        "identity": "I'm StudyMate's tutor.",
        "presence": "Yes, I'm here!",
    }.get(intent.flavour, "Hi!")
    if not titles:
        return (f"{opening} I'm your tutor for {course_label}. This course has no material yet - upload your notes "
                "or slides and ask me anything about them.")
    listed = ", ".join(f"“{t}”" for t in shown) + (f" and {more} more" if more > 0 else "")
    return (
        f"{opening} I'm your tutor for {course_label}: I answer from your uploaded material ({listed}), "
        "with the page each answer comes from.\n\nTry asking:\n"
        f"- “Summarize {shown[0]}”\n- a question about any topic in your notes\n"
        "- Hint mode, for step-by-step help instead of the answer"
    )
