"""What code searches and reads before the models work: the search for the lead, the sections read for each
researcher, and the follow-ups for sections those texts name. Fixture sections only."""
import pytest

from agents import reading, researcher, runner, survey
from agents.runner import Kit
from agents.scripted_model import Call, ScriptedModel
from core.runs import Angle, Plan, Search
from core.search import SearchHit
from core.sources import Section, SourceRecord
from tests.fakeweb import load_fixture_sections, make_run


@pytest.fixture(autouse=True)
def no_pause(monkeypatch):
    monkeypatch.setattr(runner, "MODEL_RETRY_PAUSE", 0)


@pytest.fixture
def run(tmp_path):
    run = make_run(tmp_path, load_fixture_sections())
    for source_id, title in (("34-cfr-361", "34 CFR Part 361"), ("crm-synthetic", "Case Review Manual (synthetic)")):
        first = run.store.get(f"{source_id}#{run.store.list_source(source_id)[0][0]}")
        run.store.put_source(SourceRecord(source_id=source_id, title=title, url=first.url, retrieved=first.retrieved,
                                          status=first.status, kind=first.kind, jurisdiction=first.jurisdiction))
    return run


def plan(*angles: Angle, **more) -> Plan:
    return Plan(**{"procedure_kind": "new", **more,
                   "angles": list(angles) or [Angle(name="A", question="q"), Angle(name="B", question="q")]})


# the search for the lead

class CountingSearcher:
    def __init__(self, fail=()):
        self.calls, self.fail = [], set(fail)

    def search(self, query, jurisdiction=None, kind=None, max_results=8):
        self.calls.append((query, jurisdiction, kind))
        if (jurisdiction, kind) in self.fail:
            raise ConnectionError("down")
        if (jurisdiction, kind) == ("federal", "law"):
            return [SearchHit(section_ref="34-cfr-361#361.47", citation="34 CFR 361.47", heading="Record of services",
                              snippet="must maintain for each applicant a record of services", status="in_force", score=1)]
        if (jurisdiction, kind) == ("mdrs", "manual"):
            return [SearchHit(section_ref="crm-synthetic#CRM-2.1", citation="Case Review Manual, CRM-2.1", heading="Eligible",
                              snippet="Was eligibility decided within 60 days", status="synthetic", score=1)]
        return []


def test_the_library_is_searched_once_for_each_kind_of_source_with_the_request(run):
    searcher = CountingSearcher()
    found = survey.survey(run.request, run, searcher)
    assert len(searcher.calls) == len(survey.KINDS) and {q for q, _, _ in searcher.calls} == {found.query}
    assert {(j, k) for _, j, k in searcher.calls} == {(j, k) for j, k, _ in survey.KINDS}
    assert found.refs() == {"34-cfr-361#361.47", "crm-synthetic#CRM-2.1"} and not found.failed
    assert list(found.contents)[0] == "crm-synthetic"  # an MDRS manual for this work comes first
    text = survey.survey_text(found)
    assert "[ref 34-cfr-361#361.47] status: in_force" in text and "34-cfr-361#361.41: " in text
    assert "### 34 CFR Part 361 (source 34-cfr-361" in text


def test_a_search_that_fails_leaves_its_group_empty_and_says_so(run):
    found = survey.survey(run.request, run, CountingSearcher(fail={("federal", "law")}))
    assert found.failed and found.refs() == {"crm-synthetic#CRM-2.1"}


def test_staff_see_one_line_for_each_kind_of_source_that_matched(run):
    said = []
    found = survey.survey(run.request, run, CountingSearcher())
    survey.said(found, lambda kind, who, text, **about: said.append((kind, who, text, about)))
    assert [(kind, who) for kind, who, _, _ in said] == [("search", "TraceBright")] * 2
    assert said[1][2] == ("Searched federal regulations and statutes: 1 section may bear on this, such as "
                          "34 CFR 361.47 (Record of services)")
    assert said[1][3] == {"section_ref": "34-cfr-361#361.47", "citation": "34 CFR 361.47"}
    empty = []
    nothing = survey.Survey(query="q")
    survey.said(nothing, lambda kind, who, text, **about: empty.append(text))
    assert empty == ["Searched the library for this request: nothing matched"]
    assert survey.survey_text(nothing) == "The search of the library found nothing for this request."


# what is read for each researcher

def test_a_source_is_found_by_its_id_or_by_the_way_staff_cite_it(run):
    assert reading.resolve_source("34-cfr-361", run) == "34-cfr-361"
    assert reading.resolve_source("34 CFR Part 361", run) == "34-cfr-361"
    assert reading.resolve_source("Miss. Admin. Code, Title 32, Part 21", run) == "ms-admin-code-32-21"
    assert reading.resolve_source("Mississippi Code § 25-65", run) == "ms-code-25-65"
    assert reading.resolve_source("99 CFR Part 1", run) is None and reading.resolve_source(" ", run) is None


def test_each_angle_gets_the_sections_sources_and_search_hits_the_lead_named_and_no_section_twice(run):
    manual = Angle(name="Manual", question="What does the checklist ask?", sources=["crm-synthetic"])
    rules = Angle(name="Rules", question="What must the record hold?",
                  sections=["34-cfr-361#361.47", "34 CFR 361.41", "crm-synthetic#CRM-2.1", "no-such#1"],
                  searches=[Search(query="case file documentation required forms", source="Miss. Admin. Code, Title 32, Part 21")])
    readings = reading.gather(plan(manual, rules), run, None)
    by_name = {r.angle.name: [s.ref for s in r.sections] for r in readings}
    assert by_name["Rules"][:3] == ["34-cfr-361#361.47", "34-cfr-361#361.41", "crm-synthetic#CRM-2.1"]
    assert "ms-admin-code-32-21#1.1.4" in by_name["Rules"]
    manual = [ref for name, refs in by_name.items() if name.startswith("Manual") for ref in refs]
    assert "crm-synthetic#CRM-2.2" in manual and "crm-synthetic#CRM-2.1" not in manual
    everything = [ref for refs in by_name.values() for ref in refs]
    assert len(everything) == len(set(everything))


def test_a_long_reading_is_shared_out_and_a_short_one_is_left_alone(run, monkeypatch):
    sections = [run.store.get(f"34-cfr-361#{section_id}") for section_id, _ in run.store.list_source("34-cfr-361")]
    angle = Angle(name="Rules", question="What must the record hold?")
    monkeypatch.setenv("TB_RESEARCHER_SECTIONS", "7")  # the fast setting
    assert [r.angle.name for r in reading.split([reading.Reading(angle, sections[:5])])] == ["Rules"]
    many = (sections * 8)[:30]
    parts = reading.split([reading.Reading(angle, many, minimum=1)])
    assert [r.angle.name for r in parts] == ["Rules (1 of 3)", "Rules (2 of 3)", "Rules (3 of 3)"]
    assert [len(r.sections) for r in parts] == [10, 10, 10] and all(r.minimum == 1 and r.part for r in parts)
    assert all(r.angle.question == angle.question for r in parts)
    assert [len(r.sections) for r in reading.split([reading.Reading(angle, many[:9])])] == [5, 4]
    assert [len(r.sections) for r in reading.split([reading.Reading(angle, many[:8])])] == [8]
    monkeypatch.setenv("TB_RESEARCHER_SECTIONS", "0")  # never shared out: fewer, broader researchers
    assert [r.angle.name for r in reading.split([reading.Reading(angle, many)])] == ["Rules"]
    monkeypatch.setenv("TB_RESEARCHER_SECTIONS", "15")
    monkeypatch.setenv("TB_RESEARCHER_PARTS", "2")
    assert [len(r.sections) for r in reading.split([reading.Reading(angle, many)])] == [15, 15]


def test_an_angle_with_nothing_named_reads_nothing_and_a_failed_search_reads_nothing(run):
    class Broken:
        def search(self, *args, **kwargs):
            raise ConnectionError("down")

    angle = Angle(name="Rules", question="q", searches=[Search(query="record of services", jurisdiction="federal", kind="law")])
    readings = reading.gather(plan(angle, Angle(name="Other", question="q")), run, Broken())
    assert [r.sections for r in readings] == [[], []]


def test_one_researchers_reading_stays_within_its_size(run, monkeypatch):
    monkeypatch.setattr(reading, "ANGLE_CHARS", 1500)
    angle = Angle(name="Manual", question="q", sources=["34-cfr-361"])
    read = reading.gather(plan(angle, Angle(name="Other", question="q")), run, None)[0]
    assert 0 < read.chars() <= 1500 and len(read.sections) < len(run.store.list_source("34-cfr-361"))


def test_an_existing_procedure_gets_a_researcher_that_reads_the_mdrs_draft(run):
    draft = Section(source_id="mdrs-draft-synthetic", section_id="sampling", citation="Synthetic case review draft, Sampling",
                    heading="Sampling", text="The auditor reviews ten synthetic cases for each counselor each quarter.",
                    kind="practice", jurisdiction="mdrs", status="unknown", url="internal", retrieved="2026-11-26")
    run.store.put(draft)
    existing = plan(Angle(name="A", question="q", sections=[draft.ref]), Angle(name="B", question="q"),
                    procedure_kind="existing", held_draft_ref=draft.ref)
    readings = reading.gather(existing, run, None)
    assert readings[0].angle.name == reading.HELD_ANGLE and [s.ref for s in readings[0].sections] == [draft.ref]
    assert readings[0].minimum == 1 and "MDRS practice" in readings[0].angle.question
    assert readings[1].sections == []  # the draft is read once, by its own researcher
    assert reading.held_reading(plan(), run) is None


def test_sections_the_texts_read_name_get_follow_up_researchers_that_start_with_the_others(run):
    manual = Angle(name="Manual", question="q", sections=["crm-synthetic#CRM-2.1", "crm-synthetic#CRM-6.2"])
    rules = Angle(name="Rules", question="q", sections=["34-cfr-361#361.41"])
    readings = reading.gather(plan(manual, rules), run, None)
    extra = reading.follow_ups(readings, run)
    refs = [s.ref for r in extra for s in r.sections]
    assert "34-cfr-361#361.43" in refs and "34-cfr-361#361.41" not in refs  # 361.41 is already being read
    assert all(r.minimum == 1 and r.angle.name.startswith("Sections the sources point to") for r in extra)
    assert "named by Program Evaluation OVR/OVRB Case Review Manual, CRM-6.2" in extra[0].angle.question


# the researcher that starts from what was read

def test_a_researcher_cites_what_code_read_for_it_in_one_turn_and_staff_see_each_section_read(run):
    said = []

    class Seen:
        def say(self, kind, who, text, **about):
            said.append((kind, who, text, about))

    section = run.store.get("34-cfr-361#361.47")
    model = ScriptedModel([Call("submit_findings", {"findings": [
        {"point": "The unit must keep a record of services for each applicant.", "section_ref": section.ref,
         "quote": "must maintain for each applicant and eligible individual a record of services",
         "sections": [11, 7, 11, 99]}]})])
    kit = Kit(run, lambda role, label: model, progress=Seen())
    statuses = []
    result = researcher.run_researcher(Angle(name="Records", question="What must the record hold?"), kit,
                                       on_status=statuses.append, minimum=1, reading=[section])
    assert model.calls == 1 and result.state == "done" and not result.thin
    assert result.findings[0].sections == [11, 7]
    prompt = model.seen[0][0]["content"][0]["text"]
    assert "Code has read these 1 sections for you" in prompt and "Section ref: 34-cfr-361#361.47" in prompt
    assert "11. Records" in prompt and section.text[:200] in prompt
    assert said[0] == ("read", "Records", "Read 34 CFR 361.47 (Record of services)",
                       {"section_ref": section.ref, "citation": "34 CFR 361.47"})
    assert said[1][0] == "finding" and said[1][3]["quote"].startswith("must maintain")
    assert statuses[-1].sections_read == 1 and statuses[-1].findings == 1


def test_words_past_the_part_of_a_long_section_shown_in_the_prompt_are_still_refused(run, monkeypatch):
    monkeypatch.setattr(researcher, "SECTION_CHARS", 60)
    section = run.store.get("34-cfr-361#361.47")
    late_words = " ".join(section.text[200:].split()[1:9])
    model = ScriptedModel([Call("submit_findings", {"findings": [
        {"point": "The record holds more.", "section_ref": section.ref, "quote": late_words}]})])
    result = researcher.run_researcher(Angle(name="Records", question="q"), Kit(run, lambda role, label: model),
                                       minimum=1, reading=[section])
    assert result.findings == [] and result.rejected[0].reason == "not_read_this_run"
    assert "call again with start=60" in model.seen[0][0]["content"][0]["text"]


def test_a_researcher_that_leaves_sections_without_a_finding_is_told_which_once(run):
    from agents.scripted_model import last_tool_results
    record, timing = run.store.get("34-cfr-361#361.47"), run.store.get("34-cfr-361#361.41")
    replies = []

    def second(messages):
        replies.extend(last_tool_results(messages))
        return Call("submit_findings", {"findings": [
            {"point": "The unit processes referrals and applications.", "section_ref": timing.ref,
             "quote": "Processing referrals and applications"}]})

    model = ScriptedModel([Call("submit_findings", {"findings": [
        {"point": "The unit must keep a record of services for each applicant.", "section_ref": record.ref,
         "quote": "must maintain for each applicant and eligible individual a record of services"}]}), second])
    result = researcher.run_researcher(Angle(name="Rules", question="What must the record hold?"),
                                       Kit(run, lambda role, label: model), minimum=1, reading=[record, timing])
    assert "none of your findings is from them: 34 CFR 361.41 (ref 34-cfr-361#361.41)" in replies[0]
    assert "361.47 (ref" not in replies[0] and "once more" in replies[0]
    assert {f.section_ref for f in result.findings} == {record.ref, timing.ref} and model.calls == 2
    one_turn = ScriptedModel([Call("submit_findings", {"findings": [
        {"point": "The unit must keep a record of services.", "section_ref": record.ref,
         "quote": "must maintain for each applicant and eligible individual a record of services"}]})])
    researcher.run_researcher(Angle(name="Rules", question="q"), Kit(run, lambda role, label: one_turn), minimum=1,
                              reading=[record])
    assert one_turn.calls == 1  # every section read has a finding: no second turn


def test_a_short_source_the_lead_named_two_sections_of_is_read_whole(run):
    manual = [f"crm-synthetic#{section_id}" for section_id, _ in run.store.list_source("crm-synthetic")]
    assert len(manual) >= 4
    angle = Angle(name="Manual", question="What does the checklist ask?", sections=manual[:2])
    other = Angle(name="Rules", question="q", sections=["ms-code-25-65#25-65-9"])
    by_name = {r.angle.name: [s.ref for s in r.sections] for r in reading.gather(plan(angle, other), run, None)}
    assert set(manual) <= set(by_name["Manual"])            # two named: the whole short source is read
    assert by_name["Rules"] == ["ms-code-25-65#25-65-9"]    # one named: only that one


# what the first searches clearly reached is read whatever the plan says

def test_the_best_matches_of_each_search_are_read_by_someone_even_when_the_plan_left_them_out(tmp_path):
    from types import SimpleNamespace
    from agents import reading
    from tests.fakeweb import load_fixture_sections, make_run
    run = make_run(tmp_path, load_fixture_sections())
    get = run.store.get
    records, referrals, closure = get("34-cfr-361#361.47"), get("34-cfr-361#361.41"), get("34-cfr-361#361.56")
    state_rule, manual = get("ms-admin-code-32-21#1.1.4"), get("crm-synthetic#CRM-2.1")
    hit = lambda section: SimpleNamespace(section_ref=section.ref)  # noqa: E731
    found = SimpleNamespace(groups=[
        SimpleNamespace(jurisdiction="federal", kind="law", hits=[hit(records), hit(closure), hit(referrals)]),
        SimpleNamespace(jurisdiction="mississippi", kind="rule", hits=[hit(state_rule)]),
        SimpleNamespace(jurisdiction="mdrs", kind="manual", hits=[hit(manual)])])
    angle = lambda name: reading.Angle(name=name, question="q", toolsets=["library"])  # noqa: E731
    federal, other = reading.Reading(angle("Federal rules"), [records]), reading.Reading(angle("Manual"), [])
    extra = reading.search_found([federal, other], found, run)
    assert extra == []  # nobody new: the researchers already at work take them
    assert [s.ref for s in federal.sections] == [records.ref, closure.ref, referrals.ref]  # the same source: its researcher
    assert [s.ref for s in other.sections] == [state_rule.ref]  # no one reads that source: the one with least to read
    assert manual.ref not in {s.ref for r in (federal, other) for s in r.sections}  # MDRS's own papers are the plan's to pick
    assert reading.search_found([federal, other], found, run) == [] and len(federal.sections) == 3  # nothing twice
    alone = reading.search_found([], found, run)
    assert len(alone) == 1 and alone[0].angle.name == reading.FOUND_ANGLE and len(alone[0].sections) == 4
    assert reading.search_found([federal], None, run) == []  # no search was made: nothing to add, and no failure
