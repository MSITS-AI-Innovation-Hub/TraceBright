"""Checks a careful reader would make of a draft, done by code wherever code can know.

Four reviewers read sixteen drafts blind and listed about 125 errors. The same kinds were in every draft,
whatever model wrote it: a duty moved from the officer the source names to an MDRS title; law called "MDRS
practice"; a section padded far past its use; the same open item twice, or one that the draft itself
contradicts; a doubt nobody raised. None of these rules knows any one statute, title or procedure.

Some of them send a group of sections back to its writer once (agents/writer.py). The rest tidy the open
items and raise questions when the whole draft is assembled (agents/pipeline.py).

A second blind reading (twelve drafts, four readers) found what the first round left: the same fact told in
several sections, sections filled with what a source says whether or not this procedure needs it, open items
that repeat or contradict the draft, a draft saying no deadline exists when the law it cites sets one, a
deadline without its exceptions, and a step that sends a paper before the step that makes it. The checks
under "One fact, one place" and "What a draft may not say" are for those.
"""
import re
from typing import Callable

from checks import named
from checks.citation_check import squeeze
from core.draft import Block, Citation, Draft, DraftSection, Finding, Flag
from core.sources import SourceStore

# Parts and characters a section may hold before it is sent back once. First sized from 43 drafts so that nine in
# ten were under every limit (the draft that started this had 58 bullets in section 5). Blind readers still found
# about seven padded passages a draft, most in standards, reporting and records, so those limits were brought
# down to what the drafts they ranked best held.
SECTION_LIMITS = {1: (4, 700), 2: (6, 2000), 4: (10, 3000), 5: (7, 2600), 6: (6, 1800), 7: (32, 9000),
                  8: (6, 1800), 9: (10, 3600), 10: (5, 1500), 11: (8, 3000)}

_STOP = frozenset("the a an and or of to in for on by with that this these those is are be as at from it its not no "
                  "must shall may will each any all which who whom their his her has have had been was were than then "
                  "under into such other also only when where what does do if but so can should".split())


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+(?:[.\-][a-z0-9]+)*", text.casefold()) if len(w) > 2 and w not in _STOP}


def _alike(a: str, b: str) -> float:
    """How much two texts share: words in both over words in either."""
    first, second = _words(a), _words(b)
    return len(first & second) / len(first | second) if first and second else 0.0


def _within(a: str, b: str) -> float:
    """How much of the shorter text's words the longer one holds. Nothing when they share fewer than three."""
    first, second = _words(a), _words(b)
    shared = len(first & second)
    return shared / min(len(first), len(second)) if shared >= 3 else 0.0


# A section far longer than its use -------------------------------------------------------------

def too_long(section: DraftSection) -> str | None:
    """What to tell the writer of a section that is over its limit, or None."""
    limit = SECTION_LIMITS.get(section.number)
    if limit is None:
        return None
    parts, chars = len(section.blocks), sum(len(block.text) for block in section.blocks)
    if parts <= limit[0] and chars <= limit[1]:
        return None
    return (f"- section {section.number}: it has {parts} blocks and {chars:,} characters; a section {section.number} "
            f"holds at most {limit[0]} blocks and {limit[1]:,} characters. Keep what staff need to do the work. Put "
            "points on one subject in one block that cites their findings together, and take out blocks that only "
            "restate a source line by line: with fix_blocks, send the merged blocks and list in `remove` the ids of "
            "the blocks you take out.")


EXTRACTS = 3  # this many blocks of one section resting on one outside source alone is that source, restated


def one_extract_a_block(section: DraftSection, store: SourceStore) -> list[tuple[str, list[str]]]:
    """(source title, the blocks) where three or more blocks of a section each rest on one outside source and
    nothing else: a law or standard told back passage by passage. Steps are left alone (each cites what it
    checks), and so are MDRS's own papers, which are the process itself."""
    by_source: dict[str, list[str]] = {}
    own: set[str] = set()
    for block in section.blocks:
        sources = {citation.section_ref.partition("#")[0] for citation in block.citations}
        if block.kind == "step" or len(sources) != 1:
            continue
        source_id = next(iter(sources))
        by_source.setdefault(source_id, []).append(block.block_id)
        held = store.get(block.citations[0].section_ref)
        if held is not None and held.jurisdiction == "mdrs":
            own.add(source_id)
    found = []
    for source_id, blocks in by_source.items():
        if len(blocks) >= EXTRACTS and source_id not in own:
            record = store.get_source(source_id)
            title = " ".join((record.title if record else source_id).split("(")[0].split()).strip(" ,")[:70]
            found.append((title, blocks))
    return found


def repeated(sections: list[DraftSection]) -> list[tuple[str, str]]:
    """(block, the earlier block it repeats) for blocks whose text says the same thing in almost the same words."""
    seen: list[Block] = []
    pairs = []
    for section in sections:
        for block in section.blocks:
            if len(block.text) < 60:
                continue
            twin = next((other for other in seen if squeeze(other.text) == squeeze(block.text)
                         or _alike(other.text, block.text) >= 0.9), None)
            if twin is not None:
                pairs.append((block.block_id, twin.block_id))
            else:
                seen.append(block)
    return pairs


# Law is never called practice -------------------------------------------------------------------

_PRACTICE = re.compile(r"\bMDRS(?:'s|’s)? (?:own )?practice\b|\bas a matter of practice\b|\bpractice is\b", re.I)


def practice_named_law(block: Block, store: SourceStore) -> str | None:
    """The law, rule or standard whose words a block calls MDRS practice, or None. MDRS documents are practice;
    a statute, a rule or a standard never is, even when an MDRS document repeats it."""
    sentences = [s for s in re.split(r"(?<=[.;:])\s+", block.text) if _PRACTICE.search(s)]
    if not sentences or not block.citations:
        return None
    law, own = [], []
    for citation in block.citations:
        section = store.get(citation.section_ref)
        if section is None:
            continue
        (own if section.jurisdiction == "mdrs" else law).append(citation)
    if not law:
        return None
    if not own:
        return law[0].label
    for sentence in sentences:
        said = _words(_PRACTICE.sub(" ", sentence))
        if len(said) < 4:
            continue

        def share(citation) -> float:
            return len(said & _words(citation.quote)) / len(said)

        best = max(law, key=share)
        if share(best) >= 0.5 and share(best) > max(share(c) for c in own):
            return best.label
    return None


# The source's own officer -----------------------------------------------------------------------

_ROLE_NOUN = (r"(?:Director|Auditor|Board|Committee|Manager|Supervisor|Officer|Counselor|Administrator|"
              r"Coordinator|Commissioner|Secretary|Head|Chief|Specialist|Analyst|Examiner|Unit|Office|Division)")
_ROLE = re.compile(rf"\b(?:[A-Z][A-Za-z/&\-]+ ){{0,4}}{_ROLE_NOUN}s?\b(?: (?:of|for) (?:the )?(?:[A-Z][A-Za-z/&\-]+ ?){{1,5}})?")
_OFFICER_NOUN = re.compile(r"\b(?:director|head|committee|board|officer|auditor|administrator|commissioner|secretary|"
                           r"chief|governor|supervisor)\b", re.I)


def first_role(text: str) -> str | None:
    """The first job title or body a text names ("Director of Program Evaluation", "Program Auditor")."""
    found = _ROLE.search(text)
    return " ".join(found.group().split()).removeprefix("The ") if found else None


_LOOSE = frozenset("the a an of each every all any such its their his her or and by employed".split())


def officer(who: str) -> str:
    """The officer at the heart of what a source says: its title and up to two words before it. "University,
    community/junior college or the agency internal audit director" is "internal audit director"; "each
    auditor" is "auditor"."""
    words = re.findall(r"[a-z]+", who.casefold())
    at = next((n for n, word in enumerate(words) if _OFFICER_NOUN.fullmatch(word.rstrip("s")) or _OFFICER_NOUN.fullmatch(word)),
              None)
    if at is None:
        return " ".join(words)
    before = [word for word in words[max(0, at - 2):at] if word not in _LOOSE]
    return " ".join([*before, words[at].rstrip("s") if words[at] not in ("chief",) else words[at]])


def _names(text: str, who: str) -> bool:
    """Whether the text names the officer as the source does (each word of the title, in singular or plural)."""
    said = text.casefold()
    return all(re.search(r"\b" + re.escape(word) + r"s?\b", said) for word in officer(who).split())


def officer_left_out(block: Block, findings: list[Finding]) -> list[Finding]:
    """Findings the block cites whose source puts the duty on a named officer that the block's text does not
    name, while the text gives something to a title of its own. Steps are left alone: there the actor is the
    person doing the review, checking what the source asks of someone else."""
    if block.kind == "step" or first_role(block.text) is None:
        return []
    return [finding for finding in findings
            if finding.who and _OFFICER_NOUN.search(finding.who) and not _names(block.text, finding.who)]


# The open items, tidied -------------------------------------------------------------------------

# An item that says a source itself is missing from the research ("was not found", "no finding holds it"). An
# item that says what a source does not cover is a different thing, and is kept.
_NOT_THERE = re.compile(r"\b(?:(?:was|were|is|are) not (?:found|included|cited|held|located|available|read)|"
                        r"not (?:been )?(?:found|included|cited|located)|no finding (?:holds|cites|was|is)|"
                        r"could not be (?:found|cited|read|located))\b", re.I)
_NOT_HELD = re.compile(r"\bnot (?:held|available|in the (?:materials|library|findings)|found|included|obtained|supplied)\b|"
                       r"\bno finding holds\b|\bobtain\b|\bwithout (?:its|their|the) text\b|\bno (?:edition|text)\b", re.I)
_EDITION = re.compile(r"\b(?:edition|amend\w*|out of date|outdated|superseded|current (?:text|wording|version))\b", re.I)
_MADE_UP = re.compile(r"\bsynthetic\b|\bmade[- ]up\b|not an MDRS document", re.I)
# An item that asks only which MDRS role a source's officer is. An item that names an officer while asking
# something else (a deadline, a missing standard) is a different thing, and is kept.
_WHICH_ROLE = re.compile(r"\bwhich (?:MDRS )?(?:role|roles|position|positions|officer|officers|title)s? (?:is|are|hold|holds|at MDRS)\b|"
                         r"\bwho (?:at MDRS )?(?:is|are|holds|hold|serves as) the (?:agency |internal |state )", re.I)


WHOLE_DRAFT_ITEMS = 4  # a writer's open items that belong to no one block; the rest are on blocks or raised by code
_RESEARCH = re.compile(r"\bresearchers?\b", re.I)
_INTERNAL = re.compile(r"\s*\((?:findings? )?f-\d+(?:(?:,| and| or)\s*f-\d+)*\)|\s*\b(?:findings? )?f-\d+(?:(?:,| and| or)\s*f-\d+)*\b")


def plain_item(text: str) -> str:
    """An open item without the run's own reference numbers ("(f-06)"), which mean nothing to staff."""
    cleaned = _INTERNAL.sub("", text)
    return re.sub(r"\s+([,.;:])", r"\1", re.sub(r"[ \t]{2,}", " ", cleaned)).strip() or text


def _about(text: str) -> set[str]:
    """What an open item is about: its words without the ones nearly every item has ("the Director of Program
    Evaluation should confirm")."""
    return _stems(_words(text) - _ITEM_WORDS)


def same_question(a: str, b: str, common: set[str] = frozenset()) -> bool:
    """Whether two open items ask the same thing, wherever they sit: most of what the shorter one is about is
    in the longer one. `common` are words too many of the draft's items hold to tell two of them apart."""
    first, second = _about(a) - common, _about(b) - common
    shared = len(first & second)
    least = min(len(first), len(second))
    return least > 0 and ((shared >= 4 and shared / least >= 0.6) or (shared >= 3 and shared / least >= 0.8))


_ITEM_WORDS = frozenset("director program evaluation integrity staff confirm confirmed decide decided set sets materials "
                        "found mdrs should answer can who whether what which how needed available".split())
_ASKING = ("open_question", "missing_reference")  # two kinds of item that often ask the same thing


def _cited(draft: Draft, store: SourceStore) -> list[str]:
    return [label for block in draft.blocks() for label in named.citation_labels(block, store)]


def tidy_flags(draft: Draft, store: SourceStore, superseded: list[list[str]] = (),
               placed: list[str] = (), made_up: bool = False, gaps: list = ()) -> tuple[Draft, list[str]]:
    """The draft without the open items that are noise, and why each one went:
    the same item twice; two items on one block (or one on the block and one for the whole draft) that say the
    same thing; an item that says a named source is missing while a block of the draft cites it; and a writer's
    item about a source being out of date when code raises its own for that source (`superseded` holds each such
    source's names), which lists exactly the sections the draft cites. In the same way a writer's item gives way
    to code's own about which MDRS roles a source's officers are (`placed` holds those officers) and about a
    cited source that is a made-up example (`made_up`): one item for each doubt, not one a writer."""
    labels = _cited(draft, store)
    kept: list[Flag] = []
    gone: list[str] = []
    # Words that many of this draft's items hold (the programme's name, "case reviews") say nothing about
    # whether two of them ask the same thing.
    written = [_about(flag.text) for flag in draft.flags if flag.raised_by == "writer"]
    common = {stem for stem in set().union(*written) if sum(stem in words for words in written) >= max(3, len(written) * 0.3)} \
        if written else set()
    for flag in draft.flags:
        reason = None
        if flag.raised_by == "writer" and not flag.resolved:
            flag = flag.model_copy(update={"text": plain_item(flag.text)})
            same = next((k for k in kept if squeeze(k.text) == squeeze(flag.text)), None)
            near = next((k for k in kept if (k.block_id == flag.block_id or None in (k.block_id, flag.block_id))
                         and _within(k.text, flag.text) >= (0.5 if k.block_id == flag.block_id else 0.6)), None)
            near = near or next((k for k in kept if k.raised_by == "writer" and same_question(k.text, flag.text, common)
                                 and (k.type == flag.type or {k.type, flag.type} <= set(_ASKING))), None)
            if _RESEARCH.search(flag.text):
                reason = "says what the research read or did not read, which staff cannot act on"
            elif same is not None:
                reason = "the same item twice"
            elif near is not None:
                reason = f"says the same as {near.flag_id}"
                if near.block_id is None and flag.block_id is not None and near.raised_by == "writer":
                    kept[kept.index(near)] = flag  # keep the one that points at a block
                    gone.append(f"{near.flag_id}: says the same as {flag.flag_id}")
                    continue
            elif (flag.type == "outdated_reference" or _EDITION.search(flag.text)) and any(
                    len(name) >= 4 and re.search(r"(?<![\w.-])" + re.escape(name) + r"(?![\w-]|\.\d)", flag.text)
                    for names in superseded for name in names):
                reason = "code raises its own item for this source, naming the sections the draft cites"
            elif made_up and _MADE_UP.search(flag.text):
                reason = "code raises its own item for the made-up source"
            elif any(named.search(flag.text) for named in gaps) and _NOT_HELD.search(flag.text):
                reason = "code raises its own item for what the library is known not to hold"
            elif placed and _WHICH_ROLE.search(flag.text) and any(
                    all(re.search(r"\b" + re.escape(word) + r"s?\b", flag.text.casefold()) for word in who.split())
                    for who in placed):
                reason = "code raises one item for the officers this source names"
            elif _NOT_THERE.search(flag.text):
                names = named.named_in(flag.text)
                if names and all(name.cited_by(labels) for name in names):
                    reason = "says a source is missing that the draft cites"
        if reason:
            gone.append(f"{flag.flag_id}: {reason}")
        else:
            kept.append(flag)
    # A writer's items that belong to no block: the few that matter most. Which rule set is in force and a
    # standard that may be out of date come first; then the others in the order written.
    whole = [flag for flag in kept if flag.raised_by == "writer" and flag.block_id is None and not flag.resolved]
    if len(whole) > WHOLE_DRAFT_ITEMS:
        first = sorted(whole, key=lambda flag: flag.type not in ("conflicting_reference", "outdated_reference"))
        for flag in first[WHOLE_DRAFT_ITEMS:]:
            kept.remove(flag)
            gone.append(f"{flag.flag_id}: more than {WHOLE_DRAFT_ITEMS} writer's items on the whole draft")
    return draft.model_copy(update={"flags": kept}), gone


# Questions code can raise from the whole draft ---------------------------------------------------

def _finding_for(citation, findings: list[Finding]) -> Finding | None:
    return next((f for f in findings if f.section_ref == citation.section_ref and f.quote == citation.quote), None)


def officers_named(draft: Draft, store: SourceStore, findings: list[Finding]) -> list[str]:
    """The officers that the laws, rules and standards cited in the draft put duties on, each once."""
    listed: list[str] = []
    for block in draft.blocks():
        for citation in block.citations:
            finding = _finding_for(citation, findings)
            source = store.get(citation.section_ref)
            if finding is not None and finding.who and _OFFICER_NOUN.search(finding.who) and source is not None \
                    and source.jurisdiction != "mdrs" and officer(finding.who) not in listed + ["auditor"]:
                listed.append(officer(finding.who))
    return listed


def questions(draft: Draft, store: SourceStore, findings: list[Finding]) -> list[tuple[str | None, str]]:
    """(block id or None, text) for the doubts code can see in a whole draft:
    the sources that put duties on officers of their own, with nothing in the draft saying which MDRS roles those
    are (one item for all of them); and steps given to a role that section 4 never describes. A third question,
    one passage given to different roles in different sections, was dropped: it fired on passages that name two
    officers, and readers saw a conflict that was not there."""
    raised: list[tuple[str | None, str]] = []
    roles_section = next((s for s in draft.sections if s.number == 4), None)
    roles_text = " ".join(block.text for block in roles_section.blocks) if roles_section else ""
    step_actors = list(dict.fromkeys(block.actor.strip() for block in draft.blocks() if block.kind == "step" and block.actor))

    officers: dict[str, list[str]] = {}   # source id -> the officers its cited passages name
    for section in draft.sections:
        if section.number == 3:
            continue
        for block in section.blocks:
            for citation in block.citations:
                finding = _finding_for(citation, findings)
                if finding is None or not finding.who or not _OFFICER_NOUN.search(finding.who):
                    continue
                source = store.get(finding.section_ref)
                if source is None or source.jurisdiction == "mdrs":
                    continue
                listed = officers.setdefault(finding.section_ref.partition("#")[0], [])
                if officer(finding.who) not in listed and officer(finding.who) not in ("auditor",):
                    listed.append(officer(finding.who))

    by_source = []
    for source_id, listed in list(officers.items())[:4]:
        if not listed:
            continue
        record = store.get_source(source_id)
        title = " ".join((record.title if record else source_id).split("(")[0].split()).strip(" ,")[:80]
        by_source.append(f"{title} on {named.series([f'the {o}' for o in listed[:5]])}")
    if by_source:  # one item for every such source: the question is the same for each
        raised.append((None, f"{'; '.join(by_source)}: {'this source puts' if len(by_source) == 1 else 'these sources put'} "
                             "duties on officers in its own words. Which MDRS roles are these, and does each source "
                             "apply to this kind of review? The draft keeps the sources' own words until staff decide."))
    missing = [actor for actor in step_actors if roles_text and not _names(roles_text, actor)]
    if missing:
        raised.append((None, f"Section 7 gives steps to {named.series(missing)}, which section 4 (Roles and "
                             "responsibilities) does not describe. Add the role there, or change the steps."))
    return raised


# One fact, one place -----------------------------------------------------------------------------

REFER_CHARS = 280  # a block that only points to what another section states needs no more than this


def restates(block: Block, cited: list[Finding], mine: Callable[[Finding], bool],
             home: Callable[[Finding], int | None]) -> int | None:
    """The section that states in full what this block tells again, or None. Every finding belongs to one
    section (the first its researcher tagged). A block of another section that rests only on such findings may
    point to them in a sentence; a longer one is the same fact told twice. Steps are left alone: a step cites
    the authority for what it does."""
    if block.kind == "step" or len(block.text) <= REFER_CHARS or not cited or any(mine(f) for f in cited):
        return None
    homes = [number for number in (home(f) for f in cited) if number]
    if len(homes) < len(cited):
        return None  # a finding nobody owns may be stated anywhere
    return max(set(homes), key=homes.count)


def only_background(cited: list[Finding]) -> Finding | None:
    """The first finding of a block that rests on background alone: passages that govern something else."""
    return cited[0] if cited and all(f.bears == "background" for f in cited) else None


PRUNED = (9, 8, 11, 10, 5, 6, 2)   # sections that may lose a block that only tells again what others say, in this order
COVERED = 0.7                      # this share of a block's words, found in the blocks it shares sources with


def without_restatements(draft: Draft, home: Callable[[Citation], int | None] = lambda citation: None
                         ) -> tuple[Draft, list[str]]:
    """The draft without the blocks that only tell again what other sections already say, and what went.

    Writers work at the same time and cannot see each other's sections, so the same reporting chain can end
    up in the procedure, in reporting and in records. A block goes only when all of this holds: it is not a
    step; it is in a section after the facts (reporting, escalation, records, training, standards, review
    types, purpose); every source it cites is cited by a block that stays, in another section; most of its
    words are in those blocks; it is not in the section its findings belong to; and its section keeps at least
    one other block. So no citation is lost and no section is emptied. Open items on a block that goes move to
    the block that says the same."""
    kept: dict[str, Block] = {}
    section_of: dict[str, int] = {}
    for section in draft.sections:
        for block in section.blocks:
            kept[block.block_id] = block
            section_of[block.block_id] = section.number
    gone: dict[str, str] = {}   # block that went -> block that says the same
    notes: list[str] = []
    left = {section.number: len(section.blocks) for section in draft.sections}
    for number in PRUNED:
        section = next((s for s in draft.sections if s.number == number), None)
        for block in reversed(section.blocks if section else []):
            if block.kind == "step" or not block.citations or left[number] <= 1 or len(block.text) < 120:
                continue
            if any(home(citation) == number for citation in block.citations):
                continue  # the section its findings belong to states them
            refs = {citation.section_ref for citation in block.citations}
            others = [other for other_id, other in kept.items() if section_of[other_id] not in (number, 3)
                      and refs & {citation.section_ref for citation in other.citations}]
            still_cited = {citation.section_ref for other in others for citation in other.citations}
            if not refs <= still_cited:
                continue
            words = _words(block.text)
            said = set().union(*(_words(other.text) for other in others)) if others else set()
            if len(words) < 8 or len(words & said) / len(words) < COVERED:
                continue
            twin = max(others, key=lambda other: len(words & _words(other.text)))
            del kept[block.block_id]
            left[number] -= 1
            gone[block.block_id] = twin.block_id
            notes.append(f"{block.block_id}: tells again what {twin.block_id} and other sections say")
    if not gone:
        return draft, []
    sections = [section.model_copy(update={"blocks": [b for b in section.blocks if b.block_id in kept]})
                for section in draft.sections]
    flags = [flag.model_copy(update={"block_id": gone[flag.block_id]}) if flag.block_id in gone else flag
             for flag in draft.flags]
    return draft.model_copy(update={"sections": sections, "flags": flags}), notes


# What a draft may not say ------------------------------------------------------------------------

# "No deadline exists", "the law sets no period", "there is no requirement": a draft cannot know that. It read a
# library, not the law. What it may say is that none was found in the sources read.
_NOTHING = re.compile(
    r"\bthere (?:is|are) no\b|\bno such\b|"
    r"\b(?:sets?|gives?|contains?|establish(?:es)?|provides?|specif(?:y|ies)|prescribes?|imposes?|states?|includes?|has|have) no\b|"
    r"\b(?:does|do|did) not (?:set|give|establish|specify|prescribe|require|address|provide|state|say|include|cover)\b|"
    r"\bno [a-z ,/\-]{0,70}?(?:exists?|is set|are set|is required|are required|is specified|are specified|"
    r"is established|are established|appl(?:y|ies)|was found|were found|is given|are given|is stated|are stated)\b|"
    r"\b(?:is|are) not (?:set|specified|stated|established|addressed|given|covered) (?:in|by)\b", re.I)
_FOUND_ONLY = re.compile(r"\b(?:was|were|been) (?:not )?found\b|\bnot found\b|\bfound in\b|\b(?:sources|materials|"
                         r"sections|documents|library|findings)\b[^.]{0,40}\b(?:read|found|searched|held)\b|"
                         r"\bin the library\b", re.I)
_TIME = re.compile(r"\b(?:deadline|timeline|time ?frame|time ?limit|period|how long|how soon|when|days?|months?|"
                   r"timing|due date|frequency|how often|interval)s?\b", re.I)
_PERIOD = re.compile(r"(?:\b[a-z\-]+ \(\d+\)|\b\d+)[ -](?:(?:working|calendar|business|consecutive) )?"
                     r"(?:day|month|year|week|hour)s?\b|\b(?:annually|quarterly|monthly|semi-?annually|biennially)\b", re.I)
_SENTENCE = re.compile(r"(?<=[.;:])\s+|\n+")


def says_nothing_exists(text: str) -> list[str]:
    """The sentences of a text that say something does not exist or was not found."""
    return [sentence.strip() for sentence in _SENTENCE.split(text) if _NOTHING.search(sentence)]


_REQUIRED = re.compile(r"\b(?:requirements?|deadlines?|periods?|timelines?|time ?limits?|rules?|laws?|statutes?|standards?|"
                       r"authorit(?:y|ies)|provisions?|limits?|dut(?:y|ies)|obligations?)\b", re.I)


def unscoped(sentence: str) -> bool:
    """Whether a sentence says that no requirement exists, without keeping to what was read ("none was found in
    the sources read"). What a procedure leaves out ("this does not cover ...") is not such a sentence."""
    return bool(_NOTHING.search(sentence)) and bool(_REQUIRED.search(sentence)) and not _FOUND_ONLY.search(sentence)


def findings_with_periods(text: str, findings: list[Finding], limit: int = 3) -> list[Finding]:
    """The findings whose quotes set a period (so many days, months, each year) on what this text says has
    none. A block that says no deadline was found while a checked finding holds one is wrong in a way code can
    see. Only texts about time are looked at."""
    sentences = [sentence for sentence in says_nothing_exists(text) if _TIME.search(sentence)]
    if not sentences:
        return []
    topic = _stems(_words(text) - _GENERIC)
    scored = []
    for finding in findings:
        if not _PERIOD.search(finding.quote):
            continue
        shared = topic & _stems(_words(f"{finding.point} {finding.quote}") - _GENERIC)
        if len(shared) >= 3:
            scored.append((len(shared), finding))
    scored.sort(key=lambda row: row[0], reverse=True)
    return [finding for _shared, finding in scored[:limit]]


def periods_unquoted(text: str, quotes: list[str], limit: int = 2) -> list[str]:
    """The passages of a source section that set a period which none of the quotes taken from it holds, each
    with the words around the period. A researcher who quotes a duty and stops before its deadline leaves the
    writers to say that no deadline was found."""
    held = squeeze(" ".join(quotes))
    found = []
    for match in _PERIOD.finditer(text):
        if squeeze(match.group()) in held:
            continue
        start = max(0, match.start() - PASSAGE_CHARS // 2)
        passage = " ".join(text[start:match.end() + PASSAGE_CHARS // 4].split())
        if all(squeeze(match.group()) not in squeeze(other) for other in found):
            found.append(passage)
        if len(found) >= limit:
            break
    return found


PASSAGE_CHARS = 300


def _stems(words: set[str]) -> set[str]:
    """Words cut down so that "respond" and "response", "action" and "actions" count as one."""
    return {re.sub(r"(?:ies|ing|ed|es|s|ly)$", "", word)[:6] for word in words}


_GENERIC = frozenset("materials found sources read library draft procedure review reviews case cases mdrs staff "
                     "director program evaluation integrity confirm set decide question none such period periods "
                     "deadline deadlines timeline timelines requirement requirements rule rules law specified "
                     "established written routine ovr ovrb auditor auditors audit".split())

_EXCEPTION = re.compile(r"\b(?:unless|except(?:ions?|ed|ing)?|excluding|other than|provided that|extensions?|extended|"
                        r"waive[rd]?s?|if not|or if)\b", re.I)
_CUT_SHORT = re.compile(r"\b(?:unless|except|except that|provided that|provided|subject to|if|until|when|and|or)\W*$", re.I)


def cut_short(quote: str) -> str | None:
    """The word a quote stops at when it stops in the middle of a condition ("... within 60 days, unless")."""
    found = _CUT_SHORT.search(quote.strip())
    return found.group().strip(" ,;:.") if found else None


def exception_dropped(block: Block) -> Citation | None:
    """A citation whose quote sets a number with an exception, when the block gives the number and no
    exception. A check written that way would report cases the source allows."""
    if _EXCEPTION.search(block.text):
        return None
    numbers = set(re.findall(r"\b\d+\b", block.text))
    for citation in block.citations:
        if _EXCEPTION.search(citation.quote) and numbers & set(re.findall(r"\b\d+\b", citation.quote)):
            return citation
    return None


def goes_on(citation: Citation, store: SourceStore, chars: int = 320) -> str:
    """The source's own words from where the quote ends to the end of its sentence, for telling a writer what
    the exception is."""
    section = store.get(citation.section_ref)
    if section is None:
        return ""
    at = section.text.find(citation.quote)
    if at < 0:
        return ""
    rest = section.text[at + len(citation.quote):at + len(citation.quote) + chars]
    end = re.search(r"[.;](?:\s|$)", rest)
    return " ".join(rest[:end.end()].split()) if end else " ".join(rest.split())


# Steps in working order ---------------------------------------------------------------------------

_PAPER = re.compile(r"\b(?:[A-Z][A-Za-z/&\-]+ ){1,4}(?:Summary|Report|Form|Instrument|Checklist|Log|Letter|Notice|"
                    r"Memorandum|Memo|Plan|Worksheet|Spreadsheet|Sheet|List|Record)\b")
_MAKES = r"(?:creat|prepar|complet|compil|draft|writ|produc|generat|develop|fill|assembl)\w*"
_SENDS = r"(?:send|sent|e-?mail|submit|forward|deliver|distribut|issu|transmit|provid|releas)\w*"


def sent_before_made(steps: list[Block]) -> list[tuple[str, str, str]]:
    """(the step that sends it, the later step that makes it, the paper) for each named paper that a step sends
    on before the step that makes it."""
    papers = list(dict.fromkeys(" ".join(found.group().split()).removeprefix("The ")
                                for step in steps for found in _PAPER.finditer(step.text)))
    wrong = []
    for paper in papers:
        name = re.escape(paper)

        def first(verb: str) -> int | None:
            pattern = re.compile(rf"\b{verb}\b[^.;]{{0,60}}?\b{name}\b", re.I)
            return next((n for n, step in enumerate(steps) if pattern.search(step.text)), None)

        made, sent = first(_MAKES), first(_SENDS)
        if made is not None and sent is not None and sent < made:
            wrong.append((steps[sent].block_id, steps[made].block_id, paper))
    return wrong
