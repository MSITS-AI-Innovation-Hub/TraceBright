"""Defects in a saved draft that code can count, with no reader and no answer key.

The first measure of any change: these counts do not tire, do not prefer the longer draft, and cost nothing.
Each uses the same check the engine uses on a writer's work (checks/review.py), applied to the finished draft.
"""
import json
from pathlib import Path

from checks import review
from core.draft import Draft, Finding
from core.sources import SourceStore

COUNTS = ("parts", "words", "open_items", "told_twice", "one_source_runs", "over_budget", "duplicate_items",
          "out_of_order", "nothing_exists", "wrong_officer", "exception_dropped", "on_background", "failed_quotes")


def told_twice(draft: Draft) -> list[str]:
    """Blocks that are not steps, most of whose words stand in blocks of other sections that cite the same
    sources: a fact told again. Counted whether or not it could safely be taken out."""
    blocks = [(section.number, block) for section in draft.sections if section.number != 3 for block in section.blocks]
    found = []
    for number, block in blocks:
        if block.kind == "step" or not block.citations or len(block.text) < 120:
            continue
        refs = {citation.section_ref for citation in block.citations}
        others = [other for other_number, other in blocks if other_number != number
                  and refs & {citation.section_ref for citation in other.citations}]
        words = review._words(block.text)
        said = set().union(*(review._words(other.text) for other in others)) if others else set()
        if len(words) >= 8 and len(words & said) / len(words) >= review.COVERED:
            found.append(block.block_id)
    return found


def count(folder: Path, store: SourceStore | None = None) -> dict:
    """The counts for one saved draft. `store` (the library) is needed only for two of them; without it they
    are left out."""
    draft = Draft.model_validate(json.loads((folder / "draft.json").read_text(encoding="utf-8")))
    saved = folder / "findings.json"
    findings = [Finding.model_validate(row) for row in json.loads(saved.read_text(encoding="utf-8"))] if saved.is_file() else []
    by_quote = {(f.section_ref, f.quote): f for f in findings}
    body = [(section, block) for section in draft.sections if section.number not in (3, 12) for block in section.blocks]
    items = [flag for flag in draft.flags if not flag.resolved]
    seen, duplicates = [], 0
    for flag in items:
        if any(review.squeeze(flag.text) == review.squeeze(other.text) or review._within(flag.text, other.text) >= 0.6
               or review.same_question(flag.text, other.text) for other in seen):
            duplicates += 1
        seen.append(flag)
    steps = [block for _section, block in body if block.kind == "step"]
    cited = lambda block: [by_quote[(c.section_ref, c.quote)] for c in block.citations if (c.section_ref, c.quote) in by_quote]  # noqa: E731
    result = {
        "parts": len(body), "words": sum(len(block.text.split()) for _section, block in body), "open_items": len(items),
        "told_twice": len(told_twice(draft)),
        "over_budget": sum(1 for section in draft.sections if review.too_long(section)),
        "duplicate_items": duplicates,
        "out_of_order": len(review.sent_before_made(steps)),
        "nothing_exists": sum(1 for _section, block in body if any(review.unscoped(s) for s in review.says_nothing_exists(block.text))),
        "wrong_officer": sum(len(review.officer_left_out(block, cited(block))) for _section, block in body),
        "exception_dropped": sum(1 for _section, block in body if review.exception_dropped(block)),
        "on_background": sum(1 for _section, block in body if review.only_background(cited(block))),
        "failed_quotes": sum(1 for _section, block in body for citation in block.citations if citation.check != "verified"),
    }
    if store is not None:
        result["one_source_runs"] = sum(len(review.one_extract_a_block(section, store)) for section in draft.sections
                                        if section.number not in (3, 4, 7, 12))
    return result


def total(counts: dict) -> int:
    """One number for a draft: every counted defect, each once. Size is not a defect and is left out."""
    return sum(value for name, value in counts.items() if name not in ("parts", "words", "open_items"))
