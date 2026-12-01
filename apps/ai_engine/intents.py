"""What kind of message did the student send the tutor?

* ``smalltalk`` - a greeting, "are you there?", "thanks", "what can you do?".
  Searching the material for these finds nothing and the tutor used to answer
  "not found in your uploaded material"; they get a short, friendly reply
  that says what the tutor can do instead.
* ``overview`` - "summarize the pdf of proposal", "what the proposal says?",
  "key ideas". A similarity search returns the few passages that share words
  with the request, not the document; these read passages spread over the
  named document (or every document of the course).
* ``videos`` - "youtube video on LDA", "suggest youtube classes on recursion",
  "ভিডিও দাও": the tutor suggests YouTube videos for the topic, ranked
  against the student's notes (apps/learner/videos.py), and asks no model.
* ``solve`` - "solve the questions of the attached PDF", "solve all the
  question by your self and teach me", "প্রশ্নগুলোর সমাধান করো": the tutor
  reads the uploaded paper itself and works its questions out step by step
  (apps/api/chat_solve.py). Searching the material for these words finds
  nothing, and the web then matched homework-helper sites.
* ``question`` - everything else: the normal retrieval-augmented answer.

:func:`refers_to_material` spots a message about the student's own file
("the attached pdf", "my notes", "এই পিডিএফে"): such a message is never
looked up on the web by itself.

:func:`web_search_query` spots an explicit request to search the web ("search
the web and tell me who is the PM of Bangladesh", "google kore bolo ...",
"ইন্টারনেটে খুঁজে বলো ...") and returns what to search for; the tutor then
answers from web results, labelled as external (apps/api/chat_web.py).

The classifier is deterministic (no model call), works for English, Banglish
and Bengali script, and errs towards ``question``: a message is small talk
only when *all* of it is small talk ("hi, what is chlorophyll?" is a
question).
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

from .conversation import FLAVOURS as CONVERSATION_FLAVOURS
from .conversation import conversation_flavour, conversation_reply

SMALLTALK = "smalltalk"
OVERVIEW = "overview"
VIDEOS = "videos"
SOLVE = "solve"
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
#: Flavours inside the small-talk phrases (\"good night\" and \"ok\" were answered \"You're welcome!\").
_THANKS_ONLY = r"thanks?(?: a lot| so much| very much)?|thank you(?: so much| very much)?|thx|ty|tysm|dhonnobad|dhonyobad|dhonnobaad|shukriya|ধন্যবাদ"
_BYE = r"bye|goodbye|good ?night|see you|শুভ রাত্রি"
_POSITIVE_EMOJI_RE = re.compile(r"^[\s👍👌🙏😊🙂😀😄❤️♥️✅🔥👏]+$")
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

# -- the whole course, or one page (live QA run: both went to the web) --------------
def _nfc(pattern: str) -> re.Pattern:
    """Compile with the pattern in NFC, as the text is: "য়" is two code points in NFC."""
    return re.compile(unicodedata.normalize("NFC", pattern))


#: "What topics are covered in this course?", "এই কোর্সে কী কী পড়ানো হয়?", "syllabus".
_COURSE_OVERVIEW_RE = _nfc(
    r"\bwhat\s+(?:topics?|chapters?|subjects?|lessons?|units?|lectures?)\s+(?:are|is|were|do|does|did|will|have|has|we|i)\b"
    r"|\btopics?\s+(?:are\s+|is\s+|were\s+)?(?:covered|included|taught)\b|\b(?:list|name)\s+(?:all\s+)?(?:the\s+)?(?:topics?|chapters?|lectures?)\b"
    r"|\bwhat\s+(?:does|will|did)\s+(?:this|the|my|our)\s+(?:course|class|subject)\s+(?:cover|teach|include)"
    r"|\bsyllabus\b|\bcourse\s+(?:content|contents|outline)\b"
    r"|\bwhat\s+(?:have|did)\s+(?:we|i)\s+(?:learn|learnt|learned|study|studied|cover|covered)\b"
    r"|কোর্সে.*(?:কী\s*কী|বিষয়|টপিক|অধ্যায়)|(?:কী\s*কী|কোন\s*কোন)\s*(?:বিষয়|টপিক|অধ্যায়)|সিলেবাস"
    r"|\b(?:ki\s*ki|kon\s*kon)\s+(?:topic|chapter|bishoy|bisoy)"
)
_PAGE_RE = _nfc(
    r"\b(?:pages?|pg|slides?|p\.)\s*(?:no\.?\s*|number\s*)?(\d{1,3})\b"
    r"|(?:পৃষ্ঠা|পেজ|স্লাইড)\s*(?:নং|নম্বর)?\s*([০-৯\d]{1,3})|([০-৯\d]{1,3})\s*(?:নং|নম্বর)?\s*(?:পৃষ্ঠা|পেজ|স্লাইড)"
)
#: The page itself is asked about ("what does page 5 say", "explain slide 3"), not a topic on it.
_PAGE_ASK_RE = _nfc(
    r"\b(?:say|says|said|explain|summari[sz]e|summary|overview|about|contain|contains|cover|covers|show|shows"
    r"|describe|read|mean|means)\b|\bwhat(?:'s|\s+is|\s+are)\s+(?:on|in)\b|\bki\s+(?:ache|bola|lekha)\b"
    r"|কী\s*(?:আছে|বলা|লেখা)|ব্যাখ্যা|সারাংশ|বুঝিয়ে"
)
_PAGE_FILLER = frozenset("""page pages pg slide slides p no number on in of from the this that what whats does do say says and
    said explain summarize summarise summary overview about contain contains cover covers show shows describe read
    mean means is are it there please me tell lecture lectures notes note pdf document file ki ache bola lekha""".split())
_BN_DIGITS = str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789")
#: Endings of a Bangla word ("বিষয়গুলো" -> "বিষয়", "কোর্সের" -> "কোর্স") when it is checked against filler.
_BN_SUFFIX_RE = _nfc(r"(?:গুলোর|গুলো|গুলি|গুলা|টির|টার|টি|টা|দের|য়ের|ের|এর|র|কে|তে|য়|ে)$")
_COURSE_FILLER = frozenset(unicodedata.normalize("NFC", w) for w in """course courses class subject topic topics covered
    cover covers chapter chapters lesson lessons unit units list name taught teach included include learn learnt
    learned study studied syllabus content contents we i have has will were
    এই কোর্স কোর্সে বিষয় টপিক অধ্যায় কী কোন পড়ানো হয় হবে আছে সিলেবাস ki kon bishoy bisoy
    স্লাইড পৃষ্ঠা পেজ নং নম্বর লেখা বলা""".split())


def _is_filler(word: str) -> bool:
    stem = _BN_SUFFIX_RE.sub("", word) if re.search(r"[\u0980-\u09ff]", word) else word
    return any(w in _FILLER or w in _BENGALI_FILLER or w in _COURSE_FILLER or w in _PAGE_FILLER for w in {word, stem})


def page_numbers(text: str) -> list[int]:
    """The pages a request is about ("page 5", "স্লাইড ৩", "৫ নং পৃষ্ঠা")."""
    found = []
    for match in _PAGE_RE.finditer(text):
        value = next(group for group in match.groups() if group)
        number = int(value.translate(_BN_DIGITS))
        if 0 < number < 1000 and number not in found:
            found.append(number)
    return found


# -- video suggestions ------------------------------------------------------
_VIDEO_RE = re.compile(
    r"\byt\s+videos?\b|ভিডিও"
    r"|\bvideos?\s+(?:on(?!\s+demand)|about|for|of|regarding|related\s+to|explaining|covering)\b"
    r"|\b(?:suggest|recommend)\b(?:\s+[\w'-]+){0,3}?\s+class(?:es)?\s+(?:on|about)\b"
    r"|\b(?:suggest|recommend|share|give|find|show|send)\b(?:\s+[\w'-]+){0,3}?\s+(?:videos?|tutorials?)\b"
    r"|\b(?:any|some|good|best|kono|kichu|ekta)\s+(?:good\s+|nice\s+|short\s+|video\s+)?(?:videos?|tutorials?)\b"
    r"|\btutorials?\s+(?:on|about|for)\b"
    r"|\bclass\s+videos?\b|\bvideo\s+(?:class(?:es)?|lectures?|tutorials?)\b|\bonline\s+class(?:es)?\b"
    r"|\bwatch\b(?:\s+[\w'-]+){0,2}?\s+(?:videos?|lectures?|tutorials?|class(?:es)?)\b"
    r"|\b(?:any|some|good|best)\s+(?:good\s+|nice\s+|short\s+|video\s+|online\s+)?(?:lectures?|class(?:es)?)\s+(?:on|about|for)\b"
    r"|\b(?:niye|nie|upor|opor|sombondhe)\s+(?:kono\s+|ekta\s+|kichu\s+|bhalo\s+|valo\s+)?(?:class(?:es)?|lectures?|tutorials?)"
    r"\s+(?:suggest|recommend|dao|daw|den|din|chai|lagbe)\b"
    r"|(?:নিয়ে|সম্পর্কে|উপর|ওপর)\s+(?:কোনো\s+|ভালো\s+|কিছু\s+|একটা\s+)?(?:ক্লাস|লেকচার|টিউটোরিয়াল)"
    r"|\bvideos?\s+(?:dao|daw|den|din|chai|lagbe|suggest|recommend|link)\b"
    r"|\b(?:er|niye|nie|upor|opor|sombondhe)\s+(?:kono\s+|ekta\s+|kichu\s+|bhalo\s+|valo\s+)?videos?\b"
)
#: A request verb: "suggest a video to summarize" stays a video request.
_SUGGEST_RE = re.compile(r"\b(?:suggest|recommend|share|find|show|send|watch|search|look\s+up)\b|সাজেস্ট|দাও|দিন|খুঁজ|খুজ")
#: "YouTube" alone is no request ("how does YouTube's algorithm work?"): it
#: needs a video word or a request verb with it.
_YOUTUBE_RE = re.compile(r"\byoutube\b|ইউটিউব")
_VIDEO_WORD_RE = re.compile(
    r"\b(?:videos?|tutorials?|class(?:es)?|lectures?|channels?|playlists?|links?)\b"
    r"|ভিডিও|ক্লাস|টিউটোরিয়াল|লেকচার|চ্যানেল|প্লেলিস্ট|লিংক|লিঙ্ক"
)
#: A question about something ("what is video compression?", "ভিডিও কম্প্রেশন কী?")...
_QUESTION_RE = re.compile(
    r"^(?:how|what|whats|why|when|where|which|who|explain|define|describe|does|do|did|is|are|was|were)\b"
)
_BN_QUESTION_RE = re.compile(r"(?:^|\s)(?:কী|কি|কেন|কিভাবে|কীভাবে|কাকে)(?=\s|$|[?।])")
#: ...stays a question unless it asks the tutor for videos: "videos on X",
#: "can you suggest", "suggest me", or a Bangla imperative ("দাও", "সাজেস্ট করো").
_ASKS_FOR_VIDEOS_RE = re.compile(
    r"\b(?:videos?|tutorials?)\s+(?:on|about|for|regarding|explaining|covering)\b"
    r"|\b(?:you|u)\s+(?:[\w'-]+\s+){0,2}?(?:suggest|recommend|share|find|show|send|give)\b"
    r"|\b(?:suggest|recommend|share|find|show|send|give)\s+(?:me|us)\b"
    r"|(?:^|\s)(?:দাও|দিন|দেখাও|দেখান|চাই|লাগবে|সাজেস্ট\s*(?:করো|করুন|কর|দাও|দিন))(?=\s|$|[?।!,.])"
)
_BANGLA_RE = re.compile(r"\b(?:bangla|bengali|banglay|banglai|bangla[-\s]?te)\b|বাংলা")

#: Words around the topic of a video request ("suggest some youtube videos on ... please").
_VIDEO_FILLER = frozenset(unicodedata.normalize("NFC", word) for word in """
    suggest suggests suggestion suggestions recommend recommendation recommendations share give find show send
    get me us i we my some any a an the good best nice great short simple easy quick free full
    youtube yt video videos class classes tutorial tutorials lecture lectures channel channels link links playlist
    on about for of regarding related to explaining explain explains explained covering cover covers that which
    watch please pls plz can could would you will kindly want need like is are there with in into
    bangla bengali banglay banglai english language
    er r upor opor niye nie sombondhe kono ekta kichu bhalo valo dao daw den din koro korun kor chai lagbe
    ta ti gula gulo amake amar jonno ache achhe hobe ki
    what whats how why when where which who explain define describe does do did tell
    ভিডিও ভিডিওর ভিডিওতে ইউটিউব ইউটিউবে ইউটিউবের দাও দিন নিয়ে নিয়ে সম্পর্কে উপর ওপর এর কিছু কোনো কোন একটা একটি ক্লাস টিউটোরিয়াল বাংলায় বাংলা
    সাজেস্ট করো করুন লিংক লিঙ্ক আমাকে চাই ভালো আছে জন্য দেখাও দেখান সাজেশন প্লিজ কী কি কেন কিভাবে কীভাবে
""".split())
#: Only at the end of a question ("how does X work?").
_TRAILING_FILLER = frozenset("work works mean means meaning happen happens বলে".split())
#: Only at the start ("search youtube and suggest ...", "videos to learn SQL joins",
#: "youtube e search kore ...", "ইউটিউবে খুঁজে ..."): "linear search" keeps its last word.
_LEADING_FILLER = frozenset(unicodedata.normalize("NFC", word) for word in """
    search searching look up and then also e te theke kore kre learn understand study revise master
    খুঁজে খুজে খুঁজো সার্চ করে থেকে শিখতে বুঝতে
""".split())
_EDGE_PUNCT = ",.?!;:\"'()[]{}।…“”‘’"


def mentions_bangla(text: str) -> bool:
    """Does the student ask for Bangla ("in bangla", "বাংলায়")?"""
    return bool(_BANGLA_RE.search(unicodedata.normalize("NFC", text or "").lower()))


def video_topic(text: str) -> str:
    """The topic of a video request: the request words around it removed, casing kept ("LDA", "C++")."""
    tokens = unicodedata.normalize("NFC", text or "").split()

    def filler(token: str) -> bool:
        bare = token.strip(_EDGE_PUNCT).casefold()
        return not bare or bare in _VIDEO_FILLER

    while tokens and (filler(tokens[0]) or tokens[0].strip(_EDGE_PUNCT).casefold() in _LEADING_FILLER):
        tokens.pop(0)
    while tokens and (filler(tokens[-1]) or tokens[-1].strip(_EDGE_PUNCT).casefold() in _TRAILING_FILLER):
        tokens.pop()
    return " ".join(tokens).strip(_EDGE_PUNCT + " ")


# "videos are wrong", "you r suggesting wrong videos", "ভিডিওগুলো ভুল": a complaint about the videos
# the tutor suggested. Seen live: it was searched on the web and answered with YouTube playback
# tips. It is a request for better videos (the open page's, or the last question's topic).
_COMPLAINT_WORDS = (r"(?:wrong|incorrect|irrelevant|unrelated|not\s+related|not\s+relevant|useless|off[-\s]?topic"
                    r"|not\s+about|nothing\s+to\s+do|vul|bhul|thik\s+na|mile\s+na|milche\s+na)")
#: Only after the videos (\"the videos are bad\"): \"show me different videos on X\" is a request.
_COMPLAINT_AFTER = rf"(?:{_COMPLAINT_WORDS}|different|bad|not\s+good|not\s+helpful)"
_VIDEO_COMPLAINT_RE = re.compile(
    rf"\b(?:videos?|vodeos?|vids?)(?:\s+(?:gula|gulo|guli))?\s+(?:(?:you|u)\s+(?:gave|suggested|showed|sent)\s+)?"
    rf"(?:(?:are|r|is|were|was|seem|look|all|so|totally|completely|have|has)\s+){{0,3}}{_COMPLAINT_AFTER}\b"
    rf"|\b{_COMPLAINT_WORDS}\s+(?:youtube\s+)?(?:videos?|vodeos?|vids?)\b"
    rf"|\b(?:suggest\w*|recommend\w*|giving|gave|showing|showed|sending|sent)\s+(?:me\s+)?(?:the\s+)?"
    rf"{_COMPLAINT_WORDS}\s+(?:videos?|vodeos?)\b"
    r"|\b(?:videos?|vodeos?)\s+(?:should|must|need\s+to)\s+be\s+(?:about|on|related|based)\b"
    r"|ভিডিও\S*(?:\s+\S+){0,5}?\s+(?:ভুল|মিলছে\s+না|মেলে\s+না|মিলে\s+না|সম্পর্ক\s+নেই|অপ্রাসঙ্গিক|সম্পর্কিত\s+না)"
)


def video_complaint(text: str) -> bool:
    """Is the message a complaint about the suggested videos (\"videos are wrong\")?"""
    return bool(_VIDEO_COMPLAINT_RE.search(_normalise(text)))


def is_video_request(text: str) -> bool:
    text = _normalise(text)
    youtube = bool(_YOUTUBE_RE.search(text)) and bool(_VIDEO_WORD_RE.search(text) or _SUGGEST_RE.search(text))
    if not (youtube or _VIDEO_RE.search(text)):
        return False
    if (_QUESTION_RE.match(text) or _BN_QUESTION_RE.search(text)) and not _ASKS_FOR_VIDEOS_RE.search(text):
        # A question ABOUT videos or YouTube ("how does YouTube suggest videos?").
        return False
    # "summarize the youtube transcript" asks about the material, not for videos.
    return not (_OVERVIEW_RE.search(text) and not _SUGGEST_RE.search(text))


# -- solving the paper's questions -------------------------------------------
# A request verb in request position (first, or after "please", "can you",
# "teach me how to", "how do I" ...): "what do these questions test?" is a
# question about the paper, not a request to solve it.
_SOLVE_LEAD = (
    r"(?:^|(?:please|pls|plz|kindly|can you|could you|would you|will you|can u|could u|will u|would u|help me"
    r"|i want you to|i need you to|i'd like you to|teach me(?: how)? to|show me how to"
    r"|how (?:do|can|should|would|to) (?:i|we|you)|how to|let'?s|now|then|and|also|just|first|ok|okay)\s+)"
)
#: Words between the verb and its object, never a pronoun ("do you have the questions?" is no request).
_SOLVE_GAP = r"(?:\s+(?!(?:you|u|i|we|they|it|he|she|me)\b)[\w'-]+){0,3}?"
_PLURAL = r"(?:questions|ques|qs|q's|problems|exercises|mcqs|cqs|sums)"
_SINGULAR = r"(?:question|problem|exercise|mcq|cq|sum)"
_PAPER = (
    r"(?:(?:question|exam|test|board|final|midterm|mid|practice)\s*papers?|papers?|assignments?|worksheets?"
    r"|problem sets?|homeworks?|model tests?|pdf|sheets?)"
)
_DET = r"(?:all|every|each|the|these|those|this|that|remaining|rest of the|whole|entire|my|both|attached|uploaded)"
_ADJ = r"(?:[\w-]+\s+){0,2}?"
_NUMBERED = (
    r"(?:(?:question|ques|qn|q|problem|number|no)\.?\s*(?:no\.?\s*|number\s*)?\d+"
    r"|\d+\s*(?:no\.?|number)\s+(?:question|q)\b|\d+\s*\([a-z]\))"
)
_SOLVE_ANY = (  # "solve / answer / explain the questions", "all the question", "the first question", "question 3"
    rf"{_SOLVE_LEAD}(?:solve|answer|do|work out|attempt|complete|explain|go through|teach me|help me with|help with)\b"
    rf"{_SOLVE_GAP}\s+(?:{_DET}\s+(?:of\s+)?(?:the\s+|these\s+|those\s+)?{_ADJ}{_PLURAL}\b"
    rf"|(?:all|every|each)\s+(?:of\s+)?(?:the\s+)?{_ADJ}{_SINGULAR}\b"
    rf"|(?:the|this|that)\s+(?:first|second|third|fourth|fifth|last|next|\d+(?:st|nd|rd|th))\s+{_SINGULAR}\b"
    rf"|{_NUMBERED})"
)
_SOLVE_THIS = rf"{_SOLVE_LEAD}(?:solve|attempt|work out)\s+(?:the|this|that)\s+{_SINGULAR}\b"  # not "explain the problem of evil"
_SOLVE_PAPER = (  # "solve the paper / my homework / the attached pdf" - not "explain the paper by Watson and Crick"
    rf"{_SOLVE_LEAD}(?:solve|answer|do|work out|attempt|complete|go through|teach me|help me with|help with)\b"
    rf"{_SOLVE_GAP}\s+{_DET}\s+{_ADJ}{_PAPER}\b"
)
_SOLVE_EN_RE = re.compile(rf"{_SOLVE_ANY}|{_SOLVE_THIS}|{_SOLVE_PAPER}|\banswers?\s+(?:to|of|for)\s+{_NUMBERED}")
#: Banglish: a question word, a solve/answer word and a Bangla particle ("gula", "kore dao").
_SOLVE_BL_NOUN_RE = re.compile(r"\b(?:question|qustion|ques|prosno|proshno|prosn|proshn|proshner|prosner|mcq|cq)\w*")
_SOLVE_BL_VERB_RE = re.compile(r"\b(?:solve|uttor|uttar|answer|somadhan|shomadhan)\w*")
_SOLVE_BL_PARTICLE_RE = re.compile(r"\b(?:gula|gulo|guli|gulor|gular|sob|shob|sobgula|kore|kre|koro|dao|daw|den|bujhiye|er)\b")
#: Bangla script: প্রশ্ন with সমাধান or উত্তর ("প্রশ্নগুলোর সমাধান করো", "সব প্রশ্নের উত্তর দাও").
_SOLVE_BN_RE = re.compile(
    r"(?:প্রশ্ন|\bmcqs?\b|\bcqs?\b|এমসিকিউ|সৃজনশীল)[\w\u0980-\u09FF]*.*(?:সমাধান|উত্তর)|(?:সমাধান|উত্তর).*(?:প্রশ্ন|\bmcqs?\b|এমসিকিউ)"
)
#: The problem is in the message itself ("solve this question: ...", "solve x^2 - 5x + 6 = 0").
_INLINE_PROBLEM_RE = re.compile(r"[:=]\s*\S{2,}|\^|\d\s*[+\-*/]\s*\d|\b[a-z]\s*[+\-*/]\s*\d")
_SOLVE_FILLER = frozenset("""solve solved solving answer answers do work out attempt complete explain go through teach
    show how me to can could would will you please pls plz kindly help i we let lets now then and also just first ok
    okay all every each the these those this that remaining rest whole entire my our both of in on from for with by your
    self yourself myself one step steps question questions ques qs problem problems exercise exercises mcq mcqs cq cqs
    sum sums paper papers assignment assignments worksheet worksheets sheet sheets homework set sets pdf file document
    attached uploaded upload no number creative short gula gulo guli sob shob kore koro dao daw den bujhiye er prosno
    proshno uttor somadhan shomadhan gulor page গুলো গুলোর""".split())


def solve_request(text: str) -> bool:
    """Does the student ask the tutor to solve the questions of their uploaded paper?"""
    text = _normalise(text)
    if not text:
        return False
    material = bool(_MATERIAL_RE.search(text))
    bangla = _SOLVE_BN_RE.search(text)
    if bangla and not re.search(r"(?:^|\s)(?:কিভাবে|কীভাবে|কেন|কী)(?=\s|$|[?।])", text[:bangla.start()]):
        return True
    if _SOLVE_BL_NOUN_RE.search(text) and _SOLVE_BL_VERB_RE.search(text) and _SOLVE_BL_PARTICLE_RE.search(text):
        return True
    if not _SOLVE_EN_RE.search(text):
        return False
    return material or not _INLINE_PROBLEM_RE.search(text)


def solve_topic(text: str) -> list[str]:
    """The words of a solve request that may name the document ("math" in "solve the math paper")."""
    words = re.findall(r"[\w\u0980-\u09FF]+", _normalise(text))
    return [w for w in words if w not in _SOLVE_FILLER and not w.isdigit() and len(w) > 1
            and not re.fullmatch(r"q\d+|[\u09E6-\u09EF]+|প্রশ্ন\w*|সমাধান|উত্তর|করো|করে|দাও|দিন|সব|নং|বুঝিয়ে", w)]


# -- the student's own file ------------------------------------------------------
_MATERIAL_RE = re.compile(
    r"\b(?:attached|uploaded|this|the|my|our|these|that)\s+(?:pdf|pdfs|file|files|document|documents|doc|docs|slides?"
    r"|notes?|paper|lecture|chapter|material|materials|sheet|book|handout)\b"
    r"|\b(?:pdf|file)\s+(?:e|er|te|theke)\b"
    r"|পিডিএফ|ফাইল|নোট|স্লাইড|লেকচার"
)


def refers_to_material(text: str) -> bool:
    """Is the message about the student's own file ("the attached pdf", "my notes", "এই পিডিএফে")?"""
    return bool(_MATERIAL_RE.search(_normalise(text)))


# --------------------------------------------------------------------------
# "search the web and tell me ..." (see web_search_query)
# --------------------------------------------------------------------------
#: Words before the request: "please", "can you", "tell me" ("tell me from the internet who ...").
_WEB_POLITE = (
    r"(?:(?:please|pls|plz|kindly|hey|ok(?:ay)?|now|so|also|just)\s*,?\s+)*"
    r"(?:(?:can|could|would|will)\s+you\s+(?:please\s+)?(?:just\s+)?)?"
    r"(?:(?:tell|show)\s+me\s+|let\s+me\s+know\s+)?"
)
_WEB_PLACE = r"(?:the\s+)?(?:web|internet|net|online|google|bing)"
#: English request phrases: a search verb aimed at the web.
_WEB_EN = (
    r"(?:search(?:ing)?|look(?:ing)?\s+(?:it\s+|this\s+|that\s+)?up|lookup|check(?:ing)?|find(?:ing)?(?:\s+out)?|browse|browsing)"
    rf"(?:\s+(?:it|this|that))?(?:\s+(?:on|in|from|using|through|via|at))?\s+{_WEB_PLACE}(?![\w-])"
    r"|(?:do|run|make|perform)\s+an?\s+(?:quick\s+)?(?:web|internet|online|google)\s+search"
    r"|(?:web|internet|online)\s+search(?=\s*[:,-]|\s+for\b)"
    r"|google\s+(?:it|this|that)(?![\w-])"
    r"|(?:use|using|from|via)\s+the\s+(?:web|internet)(?![\w-])"
)
#: "google who is ..." at the start (not "google colab", "Google Scholar vs ...").
_WEB_GOOGLE_VERB = (
    r"google(?=\s+(?!(?:search|maps?|drive|docs?|colab|cloud|scholar|sheets?|slides?|forms?|classroom|play|chrome|"
    r"android|meet|translate|lens|photos|gemini|account|is|was|does|did|has|and|vs|or|it|this|that|things?)\b)\S)"
)
#: Banglish: "web e search kore", "google kore", "internet theke khuje".
_BANGLISH_SEARCH = r"(?:search|sarch|khuj(?:e|o|ia)?|khoj|dekh(?:e|o)?)"
_BANGLISH_DO = r"(?:kore|kre|koro|kor)"
#: The particle ("web *e*", "internet *theke*") or "kore" makes it Banglish:
#: a bare "web search" is the English noun.
_WEB_BANGLISH = (
    rf"(?:internet|web|online|google|gugol|net)\s*(?:(?:e|a|te|theke|thke)\s+{_BANGLISH_SEARCH}(?:\s+{_BANGLISH_DO})?"
    rf"|\s+{_BANGLISH_SEARCH}\s+{_BANGLISH_DO})(?![\w-])"
    r"|(?:google|gugol)\s+kor(?:e|o)(?![\w-])"
)
#: Bengali script: "ইন্টারনেটে খুঁজে", "অনলাইনে সার্চ করে", "ওয়েব থেকে দেখে".
_WEB_BN = (
    r"(?:ইন্টারনেট|ওয়েব|অনলাইন|গুগল|নেট)(?:ে|এ)?\s*(?:থেকে\s*)?"
    r"(?:সার্চ\s*কর(?:ে|ো)|খুঁজ(?:ে|ো)|খুজ(?:ে|ো)|দেখ(?:ে|ো)|কর(?:ে|ো))"
)
_WEB_PHRASE = rf"(?:{_WEB_EN}|{_WEB_BANGLISH}|{_WEB_BN})"
#: "... and tell me", "for", ":" after a leading request; "বলো", "bolo" in Bangla.
_WEB_TELL = (
    r"(?:\s*(?:and|then)\s+)?(?:\s*(?:tell|show|give)\s+me|\s*let\s+me\s+know|\s*find\s+out|\s*say)?"
    r"(?:\s*(?:for|about|on|regarding|whether|if))?"
    r"(?:\s*(?:বলো|বলুন|বল|জানাও|জানান|দেখাও|দাও|bolo|bolun|bol|janao|jana|dao))?"
)
_WEB_LEADING_RE = re.compile(
    rf"^\s*{_WEB_POLITE}(?:{_WEB_PHRASE}|{_WEB_GOOGLE_VERB}){_WEB_TELL}(?=[\s:,.;!?।–—-]|$)[\s:,.;!?।–—-]*",
    re.IGNORECASE,
)
#: "..., search the web" / "... by searching online" at the end; a verb-final
#: Bangla/Banglish request needs only a space before it.
_WEB_TRAILING_RE = re.compile(
    rf"(?:[,.;:!?।–—-]\s*(?:and\s+|then\s+)?|\s+(?:and|then|by|after)\s+)"
    rf"{_WEB_POLITE}(?:{_WEB_EN}|{_WEB_BANGLISH}|{_WEB_BN})"
    r"(?:\s+(?:please|pls|for\s+me|now))?[\s.!?।]*$"
    rf"|\s+(?:{_WEB_BANGLISH}|{_WEB_BN})(?:\s*(?:বলো|বলুন|বল|জানাও|জানান|দাও|bolo|bolun|bol|janao|jana|dao))?[\s.!?।]*$",
    re.IGNORECASE,
)
_WEB_QUERY_EDGES = " \t\n,.;:!?।–—-\"'“”‘’()"


def web_search_query(text: str) -> str:
    """What to search for when the student asks the tutor to search the web; "" otherwise.

    \"search the web and tell me who is the pm of bd right now?\" -> \"who is
    the pm of bd right now\". A question ABOUT the web (\"how does a web
    search engine work?\", \"what is binary search?\") is no request, and
    neither is a request that names nothing to search for (\"google it\").
    Casing is kept (\"BUET\", \"FIFA\").
    """
    text = re.sub(r"\s+", " ", unicodedata.normalize("NFC", text or "")).strip()
    if not text:
        return ""
    leading = _WEB_LEADING_RE.match(text)
    if leading:
        query = text[leading.end():]
    else:
        trailing = _WEB_TRAILING_RE.search(text)
        if not trailing or trailing.start() == 0:
            return ""
        query = text[:trailing.start()]
    return query.strip(_WEB_QUERY_EDGES)


@dataclass
class Intent:
    kind: str
    #: For ``overview``: the words that may name a document ("proposal").
    topic: list[str] = field(default_factory=list)
    #: For ``smalltalk``: greeting, presence, thanks or identity.
    flavour: str = ""
    #: For ``overview``: the pages asked about ("what does page 5 of the LDA slides say?").
    pages: list[int] = field(default_factory=list)


def _normalise(text: str) -> str:
    text = unicodedata.normalize("NFC", text or "").strip().lower()
    text = re.sub(r"[\u2019']", "'", text)
    text = re.sub(r"[?।!.…\s]+$", "", text)  # trailing punctuation (incl. the Bangla danda)
    return re.sub(r"\s+", " ", text).strip()


def _flavour(text: str) -> str:
    if re.search(rf"\b(?:{_IDENTITY})\b|তুমি কে|আপনি কে|করতে পার", text):
        return "identity"
    if re.search(rf"(?:^|\s)(?:{_THANKS_ONLY})(?:\s|$|[,.!])", text):
        return "thanks"
    if re.search(rf"(?:^|\s)(?:{_BYE})(?:\s|$|[,.!])", text):
        return "bye"
    if re.search(rf"(?:{_PRESENCE})|আছো|আছেন", text):
        return "presence"
    if re.search(rf"^(?:{_THANKS})\b|ঠিক আছে|আচ্ছা", text):
        return "ack"
    return "greeting"


def classify_intent(question: str) -> Intent:
    text = _normalise(question)
    if not text:
        # "?", "...", "!!!" (the punctuation is trimmed above)
        return Intent(SMALLTALK, flavour=conversation_flavour(question)) if (question or "").strip() else Intent(QUESTION)
    if _POSITIVE_EMOJI_RE.match(question.strip()):
        return Intent(SMALLTALK, flavour="ack")
    # Crisis, distress, insults, "?", jailbreaks and "how do I upload a PDF?" (conversation.py):
    # answered from templates, never searched on the web.
    flavour = conversation_flavour(question)
    if flavour:
        return Intent(SMALLTALK, flavour=flavour)
    if len(text) <= 60 and _SMALLTALK_RE.match(text):
        return Intent(SMALLTALK, flavour=_flavour(text))
    if video_complaint(text):
        return Intent(VIDEOS, topic=[])  # no topic of its own: the open page's or the last question's
    if is_video_request(text):
        return Intent(VIDEOS, topic=video_topic(question).split())
    if solve_request(text):
        return Intent(SOLVE, topic=solve_topic(text))
    pages = page_numbers(text)
    if pages and _PAGE_ASK_RE.search(text):
        return Intent(OVERVIEW, topic=_document_words(text), pages=pages)
    if _COURSE_OVERVIEW_RE.search(text) or _OVERVIEW_RE.search(text):
        return Intent(OVERVIEW, topic=_document_words(text))
    return Intent(QUESTION)


def _document_words(text: str) -> list[str]:
    """The words of an overview request that may name a document ("blockchain" in "overview of the
    blockchain lecture"); none for the whole course ("What topics are covered in this course?")."""
    words = re.findall(r"[\w\u0980-\u09FF]+", text.replace("tl;dr", " "))
    return [w for w in words if not _is_filler(w) and not w.translate(_BN_DIGITS).isdigit()]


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
    """A short reply that fits the message: thanks, ok, bye, hello, "what can you do?" (and the
    conversation flavours of :mod:`apps.ai_engine.conversation`)."""
    if intent.flavour in CONVERSATION_FLAVOURS:
        return conversation_reply(intent.flavour, language=language, course_label=course_label, titles=titles)
    shown = titles[:3]
    more = len(titles) - len(shown)
    if language == "bn":
        if intent.flavour == "thanks":
            return f"আপনাকেও ধন্যবাদ! 😊 {course_label} নিয়ে আর কিছু জানতে চাইলে জিজ্ঞেস করুন।"
        if intent.flavour == "ack":
            return f"ঠিক আছে! {course_label} নিয়ে যেকোনো প্রশ্ন করুন, যখন সুবিধা।"
        if intent.flavour == "bye":
            return "ভালো থাকুন, পড়াশোনার জন্য শুভকামনা! 👋"
        if intent.flavour == "no_material":
            return (f"{course_label} কোর্সে এখনো কোনো ম্যাটেরিয়াল নেই, তাই সারাংশ করার মতো কিছু নেই। নোট বা স্লাইড আপলোড করুন "
                    "(Add material) - তারপর সারাংশ, প্রশ্নের উত্তর আর কুইজ সবই পাবেন।")
        if intent.flavour == "presence" and titles:
            listed = ", ".join(f"“{t}”" for t in shown) + (f" এবং আরও {more}টি" if more > 0 else "")
            return f"আমি আছি, সাহায্য করতে প্রস্তুত 🙂 {course_label} নিয়ে যেকোনো প্রশ্ন করুন - আপনার ম্যাটেরিয়াল: {listed}।"
        if not titles:
            return (f"হ্যালো! আমি {course_label} কোর্সের টিউটর। এই কোর্সে এখনো কোনো ম্যাটেরিয়াল নেই - "
                    "নোট বা স্লাইড আপলোড করুন (Add material), তারপর সেগুলো নিয়ে যেকোনো প্রশ্ন করুন।")
        listed = ", ".join(f"“{t}”" for t in shown) + (f" এবং আরও {more}টি" if more > 0 else "")
        if intent.flavour == "identity":
            return (
                f"আমি StudyMate-এর টিউটর, {course_label} কোর্সের জন্য। আমি যা পারি:\n"
                f"- আপনার আপলোড করা ম্যাটেরিয়াল ({listed}) থেকে উত্তর, প্রতিটির সাথে পৃষ্ঠার রেফারেন্স\n"
                "- আপলোড করা প্রশ্নপত্রের সমাধান ধাপে ধাপে (“প্রশ্নগুলোর সমাধান করো”)\n"
                "- সহজ, বিস্তারিত বা শুধু Hint দিয়ে ব্যাখ্যা - বাংলা বা ইংরেজিতে (Bangla/English)\n"
                "- কোনো বিষয়ের YouTube ভিডিও (“… নিয়ে ভিডিও দাও”)\n"
                "- নোটে না থাকলে ওয়েবে খোঁজা (উত্তরে ওয়েব বলে চিহ্নিত থাকে)"
            )
        return (
            f"হ্যালো! আমি {course_label} কোর্সের টিউটর - আপনার আপলোড করা ম্যাটেরিয়াল ({listed}) থেকে উত্তর দিই, "
            "প্রতিটি উত্তরের সাথে পৃষ্ঠার রেফারেন্সসহ।\n\nজিজ্ঞেস করে দেখতে পারেন:\n"
            f"- “{shown[0]}-এর সারাংশ দাও”\n- আপনার নোটের কোনো বিষয় নিয়ে প্রশ্ন\n"
            "- ধাপে ধাপে সাহায্যের জন্য Hint মোড"
        )
    if intent.flavour == "thanks":
        return f"You're welcome! 😊 Anything else about {course_label}?"
    if intent.flavour == "ack":
        return f"Great! Ask me anything about {course_label} whenever you're ready."
    if intent.flavour == "bye":
        return "Good luck with your studies - see you soon! 👋"
    if intent.flavour == "no_material":
        return (f"{course_label} has no material yet, so there is nothing to summarise. Upload your notes or slides "
                "(Add material) - then you can ask for summaries, answers and quizzes.")
    if intent.flavour == "presence" and titles:
        # "are you there?" and "how are you?" alike.
        listed = ", ".join(f"“{t}”" for t in shown) + (f" and {more} more" if more > 0 else "")
        return f"I'm here and ready to help 🙂 Ask me anything about {course_label} - your material: {listed}."
    if not titles:
        return (f"Hi! I'm your tutor for {course_label}. This course has no material yet - upload your notes "
                "or slides (Add material) and ask me anything about them.")
    listed = ", ".join(f"“{t}”" for t in shown) + (f" and {more} more" if more > 0 else "")
    if intent.flavour == "identity":
        return (
            f"I'm StudyMate's tutor for {course_label}. I can:\n"
            f"- answer from your uploaded material ({listed}), with the page each answer comes from\n"
            "- solve the questions of an uploaded question paper step by step (“solve the paper”)\n"
            "- explain simply, in detail, or with hints only - in English or Bangla\n"
            "- suggest YouTube videos on a topic (“videos on …”)\n"
            "- search the web when your notes don't cover something (marked as a web answer)"
        )
    return (
        f"Hi! I'm your tutor for {course_label}: I answer from your uploaded material ({listed}), "
        "with the page each answer comes from.\n\nTry asking:\n"
        f"- “Summarize {shown[0]}”\n- a question about any topic in your notes\n"
        "- Hint mode, for step-by-step help instead of the answer"
    )
