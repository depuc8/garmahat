"""Safety scan for every report, with optional keyword-only triage (§6.9)."""

import re
import unicodedata
from dataclasses import dataclass

from garmahat.contracts import Person, TriageOutput

STRONG = {
    "breathing_difficulty": "saans nahi|saans dheemi|not breathing|सांस नहीं|सांस धीमी",
    "unresponsive": "behosh|hil nahi raha|unconscious|hosh nahi|jaag nahi raha|बेहोश|हिल नहीं रहा|होश नहीं|जाग नहीं रहा",
    "seizure": "mirgi|daura pad raha|seizure|मिर्गी|दौरा पड़ रहा",
    "bleeding_or_injury": "khoon beh raha|bleeding heavily|खून बह रहा",
    "shivering_stopped": "kaanpna band|कांपना बंद",
    "child_alone": "bachcha akela|child alone|बच्चा अकेला",
}
WEAK = {"saans", "सांस", "daura", "दौरा", "fits", "khoon", "खून", "chot", "चोट"}
VARIANTS = {"sans": "saans", "nhi": "nahi", "rahe": "raha", "rahi": "raha"}
VARIANTS.update({"साँस": "सांस", "रही": "रहा", "रहे": "रहा"})
CONDITIONS = {
    "no_blanket": "kambal nahi|no blanket|कंबल नहीं",
    "wet": "geela|baarish|wet|rain|गीला|बारिश",
    "lying_on_ground": "zameen|footpath|sadak|pavement|जमीन|फुटपाथ|सड़क",
}
NUMBERS = ("one ek एक", "two do दो", "three teen तीन", "four chaar चार", "five paanch पाँच")


@dataclass(frozen=True)
class Triage:
    facts: TriageOutput
    ask_resp: bool
    review_audio: bool
    flags: tuple[str, ...]


def scan(
    text: str,
    model: TriageOutput | None = None,
    *,
    language: str | None = None,
    answering_resp: bool = False,
) -> Triage:
    # Python's \b splits words at combining marks, including Hindi vowel signs.
    normalized = unicodedata.normalize("NFC", text.casefold())
    tokens = "".join(
        c if c.isalnum() or c == "_" or unicodedata.category(c).startswith("M") else " "
        for c in normalized
    ).split()
    words = [VARIANTS.get(w, w) for w in tokens]
    vocab = set(words)
    padded = " " + " ".join(words) + " "

    def matches(pattern: str) -> bool:
        gap = r" (?:(?:bahut|kaafi|bilkul|very|बहुत|काफी|बिल्कुल) )?"
        phrases = unicodedata.normalize("NFC", pattern).replace(" ", gap)
        return bool(re.search(f" (?:{phrases}) ", padded))

    red = {flag for flag, pattern in STRONG.items() if matches(pattern)}
    fallback = model is None
    if model is None:
        female = matches("aurat|mahila|woman|औरत|महिला")
        age = "adult" if female else "unknown"
        if matches("bachcha|baby|child|बच्चा|बच्चे"):
            age = "child"
        elif matches("buzurg|budha|old|elderly|बुजुर्ग|बूढ़ा"):
            age = "elderly"
        count = next(
            (i for i, group in enumerate(NUMBERS, 1) if vocab.intersection(group.split())), None
        )
        conditions = [k for k, v in CONDITIONS.items() if matches(v)]
        devanagari = re.search(r"[\u0900-\u097f]", text)
        script = "devanagari" if devanagari else "latin" if words else "voice_only"
        sex = "female" if female else "unknown"
        summary = "Keyword fallback"
        data = {
            "report_language": language or ("hi" if devanagari else "en"),
            "report_script": script,
            "summary_en": summary,
            "summary_local": summary,
            "people_count": count or 1,
            "people_count_confidence": "low",
            "responsive": "unknown",
            "confidence": 0.3,
            "people": [Person(age_group=age, sex=sex, conditions=conditions)],
            "needs": [{"item": item, "quantity": 1} for item in ("blanket", "shelter_bed")],
            "landmark_text": "",
            "missing_info": [],
            "follow_up_question": None,
            "rationale": summary,
        }
        review = age == "unknown" and not count
    else:
        data = model.model_dump()
        red.update(model.medical_red_flags)
        review = False
    if answering_resp and matches("nahi|नहीं|no"):
        data.update(responsive="no", follow_up_question=None)
    if data["responsive"] == "no":
        red.add("unresponsive")
    ask = bool(vocab & WEAK) and not red
    if ask:
        data.update(missing_info=["responsive"], follow_up_question="RESP")
    facts = TriageOutput.model_validate(dict(data, medical_red_flags=sorted(red)))
    return Triage(facts, ask, review, ("NEEDS_REVIEW",) if fallback else ())
