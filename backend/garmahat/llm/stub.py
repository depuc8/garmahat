import re

from garmahat.contracts import Need, TriageOutput
from garmahat.domain.keywords import NUMBERS, scan


def questions(facts: TriageOutput, text: str) -> list[str]:
    if facts.medical_red_flags or facts.report_kind == "not_a_report":
        return []
    missing = ["responsive"] if facts.responsive == "unknown" else []
    family = re.search("family|parivar|परिवार", text, re.IGNORECASE)
    woman = any(p.sex == "female" and p.age_group == "adult" for p in facts.people)
    children = any(
        p.age_group in ("child", "infant") or "with_children" in p.conditions for p in facts.people
    )
    if (
        (woman or family)
        and not children
        and not re.search("alone|akeli|no children|अकेली|बच्चे नहीं", text, re.IGNORECASE)
    ):
        missing.append("children_present")
    if facts.people_count_confidence == "low":
        missing.append("people_count")
    return missing[:2]


def stub_triage(
    text: str, language: str, script: str, items: dict[str, list[str]], **context: object
) -> TriageOutput:
    facts = scan(text, language=language).facts
    facts.report_script = script
    words = set(re.findall(r"[\w\u0900-\u097f-]+", text.casefold()))
    count = re.search(
        r"(?<!\w)(\d{1,2})\s+(?:people|men|women|log|आदमी|महिला|बुजुर्ग)", text, re.IGNORECASE
    )
    if count:
        facts.people_count = min(50, max(1, int(count[1])))
    if count or any(words.intersection(group.split()) for group in NUMBERS):
        facts.people_count_confidence = "high"
    n = facts.people_count
    person = facts.people[0]
    if words & {"aadmi", "man", "men", "आदमी"}:
        person.sex = "male"
        if person.age_group == "unknown":
            person.age_group = "adult"
    facts.people = [person.model_copy(deep=True) for _ in range(min(n, 20))]
    # Supplement the shared scanner with common wording and alternate Hindi spelling.
    cues = {
        "confused": "confused|disoriented|uljhan mein|उलझन में",
        "shivering_stopped": "काँपना बंद|stopped shivering",
        "unresponsive": "won't wake|unresponsive|jawab (?:bhi )?nahi|aankh (?:bhi )?nahi khol|जगाया नहीं",
    }
    for flag, pattern in cues.items():
        if flag not in facts.medical_red_flags and re.search(pattern, text, re.IGNORECASE):
            facts.medical_red_flags.append(flag)
    if "unresponsive" in facts.medical_red_flags:
        facts.responsive = "no"
    elif re.search("baat ki|jaag gaye|बात कर|asked|talking|awake", text, re.IGNORECASE):
        facts.responsive = "yes"
    needs = [
        code
        for code, aliases in items.items()
        if any(
            re.search(r"(?<!\w)" + re.escape(alias.casefold()) + r"(?!\w)", text.casefold())
            for alias in [code, *aliases]
        )
    ]
    if (
        "blanket" in items
        and "blanket" not in needs
        and re.search("कंबल|कम्बल|ब्लैंकेट|blankets", text, re.IGNORECASE)
    ):
        needs.append("blanket")
    if re.search("sleep|asleep|shelter|beds?|so rah|basera|सो रह|बिस्तर", text, re.IGNORECASE):
        needs.append("shelter_bed")
    facts.needs = [Need(item=code, quantity=n) for code in needs[:11]]
    en = "One person reported in the cold." if n == 1 else f"{n} people reported in the cold."
    hi, roman = f"ठंड में {n} लोगों की सूचना।", f"Thand mein {n} logon ki soochna."
    if facts.medical_red_flags:
        facts.needs.append(Need(item="medical_help", quantity=1))
        en = f"Medical help needed ({n} reported)."
        hi, roman = "चिकित्सा सहायता चाहिए।", "Chikitsa sahayata chahiye."
    elif (
        words & {"donate", "volunteer", "स्वयंसेवक"} or words and words <= {"hello", "hi", "नमस्ते"}
    ) and (person.age_group == "unknown"):
        facts.report_kind = "not_a_report"
        facts.people, facts.needs = [], []
        en, hi, roman = "General enquiry.", "सामान्य पूछताछ।", "Saamanya poochhtachh."
    facts.summary_en = en
    facts.summary_local = (
        hi
        if script == "devanagari" or "Deva" in language
        else (roman if language.startswith("hi") else en)
    )
    facts.missing_info = questions(facts, text)
    facts.confidence = 0.6
    facts.rationale = "Stub: keyword scan and configured item matches."
    return TriageOutput.model_validate(facts.model_dump())
