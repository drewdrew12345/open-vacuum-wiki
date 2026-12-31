"""One exact Shark FAQ question and a complete, unambiguous answer on the same model page.

Called after the product, context and copied-answer checks in page_answers. A closed
vocabulary is intentional. A new answer form needs review, even for a known question.
"""
import re

_CUP = "dust_cup_capacity"
_QUESTIONS = {
    "What is the total cord length?": "cord_length_ft",
    "What is the weight of the vacuum?": "weight_lb",
    "What is the weight of the handheld vacuum?": "weight_lb",
    "What are the dimensions of the vacuum?": "dimensions",
    "What are the dimensions of the handheld vacuum?": "dimensions",
    "What is maximum dirt capacity of the dust cup container?": _CUP,
    "What is the maximum dirt capacity of the dust cup container?": _CUP,
    "What is the maximum dirt capacity for the dust cup container?": _CUP,
    "What is the maximum dirt capacity for the dust bin container?": _CUP,
    "How long does my robot take to charge?": "charge_time_h",
    "How long should my battery charge last?": "runtime_min",
}
_NUM = r"[0-9]+(?:\.[0-9]+)?"
_DIM = rf'{_NUM}["”] high x {_NUM}["”] wide x {_NUM}["”] deep'
_HAND = rf'{_NUM}" L X {_NUM}" W X {_NUM}" H'
_SUFFIX = (" It has an easy, bottom-empty design for quick removal of debris."
           " The top also opens to remove stubborn debris.")


def reading(question, answer, kind):
    """Return field, printed value, unit and required qualification. Never convert units."""
    field = _QUESTIONS.get(question)
    if not field:
        return None
    if ("robot" in question or "dust bin" in question) != (kind == "robot"):
        return None
    if "handheld" in question and kind != "handheld":
        return None
    if kind != "upright" and ("full upright" in answer or "Lift-Away® pod" in answer):
        return None
    if field == "cord_length_ft":
        if match := re.fullmatch(rf"The (?:power )?cord is ({_NUM}) feet long\.", answer):
            return field, match[1], "ft", ""
    elif field == "dimensions":
        if re.fullmatch(_HAND if "handheld" in question else _DIM, answer):
            return field, answer, "", ""
    elif field == "weight_lb":
        if "handheld" in question:
            if match := re.fullmatch(rf"The vacuum weighs ({_NUM}) lbs\. without accessories\.", answer):
                return field, match[1], "lb", "Without accessories."
        elif match := re.fullmatch(rf"About ({_NUM}) lbs\. without the cord or accessories", answer):
            return field, match[1], "lb", "Approximate weight without the cord or accessories."
        elif match := re.fullmatch(rf"The full (?:unit|upright) weighs only ({_NUM}) lbs\."
                                   rf"(?: The (?:canister alone is|Lift-Away® pod weighs) {_NUM} lbs\.)?", answer):
            return field, match[1], "lb", "Full unit."
    elif field == _CUP:
        if kind == "robot":
            if match := re.fullmatch(rf"({_NUM}) dry quarts to the MAX FILL line\.", answer):
                return field, match[1], "dry qt", "To the max fill line."
        elif match := re.fullmatch(rf'The dust cup holds ({_NUM}) dry quarts up to the (?:Max Fill|MAX fill|"Max Fill") line\.', answer):
            return field, match[1], "dry qt", "To the max fill line."
        elif match := re.fullmatch(rf"The dust cup holds ({_NUM}) (dry quarts|Liters)\.", answer.removesuffix(_SUFFIX)):
            return field, match[1], "L" if match[2] == "Liters" else "dry qt", ""
    elif field == "charge_time_h":
        if match := re.fullmatch(rf"Your Shark ION™ Robot needs about ({_NUM}) hours to fully charge\.", answer):
            return field, match[1], "h", "Approximate time to fully charge the robot."
    elif field == "runtime_min":
        if match := re.fullmatch(rf"A full charge can last up to ({_NUM}) minutes on the (bare floor|carpet) setting\.", answer):
            return field, match[1], "min", f"Up to this time on the {match[2]} setting."


def problem(field, claim, doc, data, lines, n, m):
    import verify_quotes as V
    code = (doc.get("model_number") or {}).get("v")
    if doc.get("brand") != "shark" or not code or not any(V.names_exactly(t, code, "shark") for t in V.maker_titles(data)):
        return "a Shark spec answer needs the exact machine code in the maker's title"
    # Some older captures also label each FAQ with a model code.
    import html
    tags = re.findall(r"""fireFAQgaEvent\s*\(\s*['"]([^'"]+)['"]""", html.unescape(data.decode(errors="replace")))
    if any(c != code for c in tags):
        return "the FAQ is marked for a different model"
    if n != m + 1 or n >= len(lines) or lines[n] != "Was this information helpful?" or claim.get("quote") != lines[n - 1]:
        return "a spec needs the whole single-line answer, ending at Shark's feedback form"
    item = reading(lines[m - 1], lines[n - 1], doc.get("type"))
    if not item or field != "specs." + item[0]:
        return "the exact question and answer do not establish this Shark spec"
    if sum(_QUESTIONS.get(line) == item[0] for line in lines) != 1:
        return "more than one question for this spec"
    if (str(claim.get("v")), claim.get("unit", ""), claim.get("note", "")) != item[1:]:
        return "the value, unit or qualification differs from the whole-machine answer"
