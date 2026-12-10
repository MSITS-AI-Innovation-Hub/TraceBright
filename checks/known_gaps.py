"""Things the library is known not to hold, and what a draft says when its sources name one of them.

The library's own list of gaps is api/gaps.json (the page shows it). A draft whose sources name something on
that list cannot check anything against it, and staff should be told so once, in plain words, whichever writer
noticed or did not. Only gaps that a source can name are here; each has the words that give it away.
"""
import re

GAPS = [
    {"what": "the IIA standards", "named": re.compile(r"\bIIA\b|Institute of Internal Auditors"),
     "detail": re.compile(r"\bIIA Standards? (?:No\. ?)?#?(\d{3,4}(?:\.[A-Z]\d)?)\b"),
     "why": "their full text is licensed, so the library does not hold it",
     "then": "Ask whether MDRS holds a licence, and check each part that rests on them against the edition now in "
             "force: a standard named by an older source may have been replaced by a later edition."},
    {"what": "POMS DI 30005 and the fraud-referral sections GN 04110.005 and GN 04111.005",
     "named": re.compile(r"\bDI 30005\b|\bGN 0411[01]\.005\b"), "detail": None,
     "why": "they are not on the public POMS site, so the library does not hold them",
     "then": "Check each part that rests on them against SSA's own copy."},
]


def items(material: list[str]) -> list[tuple[re.Pattern, str]]:
    """(the words that give the gap away, the open item) for each known gap that this draft's material names.
    `material` is everything the draft rests on and says: the request, the findings and the draft's own text."""
    text = "\n".join(part for part in material if part)
    raised = []
    for gap in GAPS:
        if not gap["named"].search(text):
            continue
        numbers = list(dict.fromkeys(gap["detail"].findall(text))) if gap["detail"] else []
        which = f" (named here: {', '.join(numbers[:6])})" if numbers else ""
        raised.append((gap["named"], f"The sources of this procedure name {gap['what']}{which}, and nothing in this draft could be "
                                     f"checked against them: {gap['why']}. {gap['then']}"))
    return raised
