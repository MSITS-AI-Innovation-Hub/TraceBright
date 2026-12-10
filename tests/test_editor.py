"""The editor's edits, as code applies them: only what is safe. Synthetic text and the public fixture sections."""
import pytest

from agents import editor
from agents.runner import Kit
from agents.scripted_model import Call, ScriptedModel
from core.draft import Block, Citation, Finding, Flag
from core.runs import RunContext, RunRequest
from tests.conftest import make_draft
from tests.fakeweb import load_fixture_sections, make_run

RECORD = "must maintain for each applicant and eligible individual a record of services"
REFERRAL = "Processing referrals and applications"


def cite(quote=RECORD, ref="34-cfr-361#361.47"):
    return Citation(section_ref=ref, quote=quote, label="34 CFR " + ref.partition("#")[2], check="verified")


def block(block_id, text, *citations, kind="paragraph"):
    return Block(block_id=block_id, kind=kind, text=text, citations=list(citations), actor="Program Auditor" if kind == "step" else None,
                 basis="cited" if citations else "none_identified")


def flag(n, text, block_id=None, raised_by="writer"):
    return Flag(flag_id=f"flag-{n}", type="open_question", block_id=block_id, text=text, raised_by=raised_by)


@pytest.fixture(autouse=True)
def no_pause(monkeypatch):
    from agents import runner
    monkeypatch.setattr(runner, "MODEL_RETRY_PAUSE", 0)


FINDINGS = {
    "f-01": Finding(finding_id="f-01", angle="a", point="The unit keeps a record of services.", section_ref="34-cfr-361#361.47", quote=RECORD),
    "f-02": Finding(finding_id="f-02", angle="a", point="Referrals are processed promptly.", section_ref="34-cfr-361#361.41", quote=REFERRAL),
    "f-03": Finding(finding_id="f-03", angle="a", point="A rule for another facility.", section_ref="34-cfr-361#361.41", quote=REFERRAL,
                    bears="background"),
}


@pytest.fixture
def draft():
    made = make_draft()
    for section in made.sections:
        section.blocks = []
    made.sections[6].blocks = [block("7.p1", "What the Program Auditor looks for."),
                               block("7.1", "The Program Auditor e-mails the Review Summary to the manager.", kind="step"),
                               block("7.2", "The Program Auditor checks the record of services.", cite(), kind="step"),
                               block("7.3", "The Program Auditor creates the Review Summary.", kind="step")]
    made.sections[8].blocks = [block("9.p1", "The Program Auditor checks the record of services and reports it.", cite()),
                               block("9.p2", "Results go to the manager [to be set].")]
    made.sections[10].blocks = [block("11.p1", "The unit keeps a record of services.", cite())]
    made.flags = [flag(1, "Who gets the results?", "9.p2"), flag(2, "Who receives the results, and when?"),
                  flag(3, "No authority was found for this.", "7.1", raised_by="code"), flag(4, "Is the summary a report?", "9.p1"),
                  flag(5, "When is the summary sent?", "7.1")]
    return made


def test_a_block_told_elsewhere_goes_and_its_open_item_moves_to_the_block_that_keeps_the_fact(draft):
    edited, done = editor.apply(draft, FINDINGS, remove=[{"block_id": "9.p1", "why": "told_elsewhere", "same_as": "7.2"}])
    assert "9.p1" not in [b.block_id for b in edited.blocks()] and done["removed"] == ["9.p1 (told_elsewhere, see 7.2)"]
    assert next(f for f in edited.flags if f.flag_id == "flag-4").block_id == "7.2"
    assert {c.section_ref for b in edited.blocks() for c in b.citations} == {"34-cfr-361#361.47"}  # no source lost


def test_a_step_the_last_block_of_a_section_and_a_block_holding_the_only_citation_of_a_source_all_stay(draft):
    draft.sections[8].blocks.append(block("9.p3", "Referrals are processed promptly.", cite(REFERRAL, "34-cfr-361#361.41")))
    edited, done = editor.apply(draft, FINDINGS, remove=[{"block_id": "7.2", "why": "not_needed"}, {"block_id": "11.p1", "why": "told_elsewhere"},
                                                         {"block_id": "9.p3", "why": "not_needed"}, {"block_id": "8.p9", "why": "not_needed"}])
    assert [b.block_id for b in edited.blocks()] == [b.block_id for b in draft.blocks()] and "removed" not in done
    refused = " | ".join(done["refused"])
    assert "7.2: a step is never taken out" in refused and "11.p1: its section would be left empty" in refused
    assert "9.p3: a source it cites would no longer be cited" in refused


def test_only_a_writers_open_item_can_be_dropped(draft):
    edited, done = editor.apply(draft, FINDINGS, drop=[{"item": "flag-2", "why": "duplicate", "see": "flag-1"},
                                                       {"item": "flag-3", "why": "noise"}, {"item": "flag-99", "why": "noise"}])
    assert [f.flag_id for f in edited.flags] == ["flag-1", "flag-3", "flag-4", "flag-5"]
    assert done["dropped"][0].startswith("flag-2 (duplicate)") and done["refused"] == ["drop flag-3: code raised it"]


def test_steps_are_put_in_working_order_and_renumbered_and_their_open_items_follow(draft):
    edited, done = editor.apply(draft, FINDINGS, order=["7.2", "7.3", "7.1"])
    section = edited.sections[6]
    assert [b.block_id for b in section.blocks] == ["7.p1", "7.1", "7.2", "7.3"]
    assert [b.text[:35] for b in section.blocks[1:]] == ["The Program Auditor checks the reco", "The Program Auditor creates the Rev",
                                                         "The Program Auditor e-mails the Rev"]
    assert {f.flag_id: f.block_id for f in edited.flags}["flag-5"] == "7.3" and {f.flag_id: f.block_id for f in edited.flags}["flag-3"] == "7.3"
    assert "7.1 is now 7.3" in done["reordered"]
    same, done = editor.apply(draft, FINDINGS, order=["7.2", "7.1"])  # a step is missing from the list: nothing moves
    assert [b.block_id for b in same.sections[6].blocks] == ["7.p1", "7.1", "7.2", "7.3"] and "reorder the steps" in done["refused"][0]


def test_a_finding_nobody_cited_is_attached_and_one_already_cited_or_background_is_not(draft):
    assert [f.finding_id for f in editor.orphans(draft, FINDINGS)] == ["f-02"]  # f-01 is cited; f-03 governs something else
    edited, done = editor.apply(draft, FINDINGS, attach=[{"finding_id": "f-02", "block_id": "9.p2"}, {"finding_id": "f-01", "block_id": "9.p2"},
                                                         {"finding_id": "f-03", "block_id": "9.p2"}])
    target = next(b for b in edited.blocks() if b.block_id == "9.p2")
    assert [c.section_ref for c in target.citations] == ["34-cfr-361#361.41"] and target.basis == "cited"
    assert done["attached"] == ["f-02 to 9.p2"] and len(done["refused"]) == 2


def test_a_citation_comes_off_only_when_the_block_and_the_draft_keep_their_sources(draft):
    draft.sections[8].blocks[0] = block("9.p1", "The record of services is reported.", cite(), cite(REFERRAL, "34-cfr-361#361.41"))
    edited, done = editor.apply(draft, FINDINGS, not_governing=[{"block_id": "9.p1", "finding_id": "f-01"}])
    assert [c.section_ref for c in next(b for b in edited.blocks() if b.block_id == "9.p1").citations] == ["34-cfr-361#361.41"]
    same, done = editor.apply(draft, FINDINGS, not_governing=[{"block_id": "9.p1", "finding_id": "f-02"},   # the draft's only use
                                                              {"block_id": "11.p1", "finding_id": "f-01"}])  # the block's only source
    assert len(next(b for b in same.blocks() if b.block_id == "9.p1").citations) == 2 and len(done["refused"]) == 2


def test_the_editor_sees_what_each_passage_governs_and_a_failed_editor_changes_nothing(draft, tmp_path):
    run = make_run(tmp_path, load_fixture_sections())
    text = editor.shown(draft, {**FINDINGS, "f-01": FINDINGS["f-01"].model_copy(update={"governs": "records of people served"})},
                        editor.orphans(draft, FINDINGS))
    assert "[7.2 step] (Program Auditor) The Program Auditor checks" in text and "cites f-01: 34 CFR 361.47; governs: records of people served" in text
    assert "open item flag-3 (code): No authority was found" in text and "## Checked findings that no block cites" in text and "f-02:" in text
    made = []

    def models(role, label):
        made.append((role, label))
        return ScriptedModel([Call("submit_edits", {"remove": [{"block_id": "9.p1", "why": "told_elsewhere", "same_as": "7.2"}],
                                                    "drop_items": [{"item": "flag-2", "why": "duplicate"}]})])

    kit = Kit(run, models)
    kit.findings.update(FINDINGS)
    edited, done = editor.edit(draft, kit)
    assert made == [("editor", "editor")] and done["removed"] and done["dropped"] and "seconds" in done
    assert len(edited.blocks()) == len(draft.blocks()) - 1
    silent = Kit(run, lambda role, label: ScriptedModel(["I have no edits."]))
    silent.findings.update(FINDINGS)
    same, note = editor.edit(draft, silent)
    assert same == draft and "no edits" in note["note"]
    broken = Kit(run, lambda role, label: ScriptedModel([RuntimeError("down")] * 6))
    broken.findings.update(FINDINGS)
    assert editor.edit(draft, broken)[0] == draft


# the outline before writing, and the claim check after

def test_the_outline_gives_each_finding_one_home_and_keeps_what_it_was_not_told(tmp_path):
    from agents import outline
    findings = {"f-01": FINDINGS["f-01"].model_copy(update={"sections": [11, 9]}),
                "f-02": FINDINGS["f-02"].model_copy(update={"sections": [5]}),
                "f-03": FINDINGS["f-03"].model_copy(update={"sections": [4]}),            # background: never placed
                "f-04": FINDINGS["f-01"].model_copy(update={"finding_id": "f-04", "sections": [9]})}
    plan, done = outline.apply(findings, homes=[{"section": 7, "finding_ids": ["f-01", "f-99", "f-03"]},
                                                {"section": 9, "finding_ids": ["f-01", "f-02"]},     # f-01 already has a home
                                                {"section": 3, "finding_ids": ["f-04"]}],            # no writer writes section 3
                               steps=[{"does": "set the sample  and get the files", "finding_ids": ["f-02", "f-77"]},
                                      {"does": "", "finding_ids": ["f-01"]}, {"does": "check the record of services", "finding_ids": ["f-01"]}])
    assert findings["f-01"].sections == [7, 11, 9] and findings["f-02"].sections == [9, 5]
    assert findings["f-03"].sections == [4] and findings["f-04"].sections == [9]
    assert plan == ["set the sample and get the files (f-02)", "check the record of services (f-01)"]
    assert done == {"placed": 2, "moved": 2, "left_to_their_researchers": 2, "steps": 2}
    run = make_run(tmp_path, load_fixture_sections())
    made = []

    def models(role, label):
        made.append((role, label))
        return ScriptedModel([Call("submit_outline", {"homes": [{"section": 9, "finding_ids": ["f-01"]}],
                                                      "steps": [{"does": "check the record", "finding_ids": ["f-01"]}]})])

    kit = Kit(run, models)
    kit.findings.update({k: v.model_copy(update={"sections": [11]}) for k, v in FINDINGS.items()})
    steps, record = outline.make(kit)
    assert made == [("lead", "outline")] and steps == ["check the record (f-01)"] and kit.findings["f-01"].sections == [9, 11]
    silent = Kit(run, lambda role, label: ScriptedModel(["No outline."]))
    silent.findings.update(FINDINGS)
    assert outline.make(silent)[0] == [] and silent.findings["f-01"] == FINDINGS["f-01"]  # nothing handed in: nothing changes
    shown = outline.lines(list(kit.findings.values()), lambda f: "34 CFR 361.47")
    assert "f-01 | 34 CFR 361.47 | The unit keeps a record of services." in shown and "f-03" not in shown


def test_the_writers_are_given_the_planned_steps_and_only_the_writer_of_section_7_is_told_to_write_them(tmp_path):
    from agents.writer import GROUPS, Brief, GroupWriter
    from core.runs import Angle, Plan
    run = make_run(tmp_path, load_fixture_sections())
    kit = Kit(run, lambda role, label: ScriptedModel([]))
    kit.findings.update(FINDINGS)
    plan = Plan(procedure_kind="new", angles=[Angle(name="A", question="q"), Angle(name="B", question="q")])
    brief = Brief(plan, list(FINDINGS.values()), kit, steps=["set the sample (f-02)", "check the record (f-01)"])
    assert "planned in working order before writing began:\n1. set the sample (f-02)\n2. check the record (f-01)" in brief.shared
    told = {group.name: GroupWriter(group, brief)._prompt()[2]["text"] for group in GROUPS}
    assert "Write the steps of section 7 from the plan above, in that order" in told["Procedure"]
    assert "Do not describe those steps again" in told["Escalation and reporting"] and "plan above" not in told["For staff review"]
    plain = Brief(plan, list(FINDINGS.values()), kit)
    assert "planned in working order" not in plain.shared and "plan above" not in GroupWriter(GROUPS[2], plain)._prompt()[2]["text"]


def test_the_claim_check_shows_each_part_alone_with_its_passages_and_code_applies_only_what_is_safe(draft, tmp_path):
    from agents import claims
    governs = {**FINDINGS, "f-01": FINDINGS["f-01"].model_copy(update={"governs": "records of people served", "who": "designated State unit"})}
    shown = dict(claims.parts(draft, governs))
    assert set(shown) == {"7.2", "9.p1", "11.p1"}  # only parts that cite something
    assert shown["7.2"].startswith("PART 7.2 (step, done by Program Auditor): The Program Auditor checks the record of services.")
    assert "cites f-01 | 34 CFR 361.47 | governs: records of people served | names as responsible: designated State unit" in shown["7.2"]
    assert "9.p1" not in shown["7.2"] and "Review Summary" not in shown["7.2"]  # nothing of the rest of the draft
    draft.sections[8].blocks[0] = block("9.p1", "The record of services is reported.", cite(), cite(REFERRAL, "34-cfr-361#361.41"))
    problems = [{"block_id": "9.p1", "kind": "not_governing", "finding_id": "f-01", "note": "The passage is about clients' files (f-01)."},
                {"block_id": "11.p1", "kind": "not_governing", "finding_id": "f-01", "note": "The passage is about clients' files, not review papers."},
                {"block_id": "7.2", "kind": "exception", "note": "The source allows an agreed extension, which the step leaves out."},
                {"block_id": "7.2", "kind": "officer", "note": "A second problem on the same part."},
                {"block_id": "9.p1", "kind": "absence", "note": "The passage sets 45 working days."},
                {"block_id": "9.p2", "kind": "officer", "note": "This part cites nothing, so it was never shown."},
                {"block_id": "1.x", "kind": "officer", "note": "No such part."}, {"block_id": "7.2", "kind": "style", "note": "Not a kind."}]
    checked, done = claims.apply(draft, FINDINGS, problems)
    by_id = {b.block_id: b for b in checked.blocks()}
    assert [c.section_ref for c in by_id["9.p1"].citations] == ["34-cfr-361#361.41"]  # taken off: the part and the draft keep sources
    assert len(by_id["11.p1"].citations) == 1                                        # its only source: an open item instead
    new = [f for f in checked.flags if f not in draft.flags]
    assert [(f.block_id, f.raised_by) for f in new] == [("9.p1", "code"), ("7.2", "code"), ("11.p1", "code")]  # most serious first
    assert new[0].text == "This part says nothing sets it, while a passage it cites does: The passage sets 45 working days."
    assert all("f-0" not in f.text for f in new) and len(done["items"]) == 3
    assert any("7.2 (officer)" in row for row in done["recorded_only"])  # one item a part, three a draft: the rest is kept on file
    assert {c.section_ref for b in checked.blocks() for c in b.citations} == {c.section_ref for b in draft.blocks() for c in b.citations}

    run = make_run(tmp_path, load_fixture_sections())
    asked = []

    def models(role, label):
        asked.append((role, label))
        return ScriptedModel([Call("submit_checks", {"problems": [{"block_id": "7.2", "kind": "exception", "note": "An extension is allowed."},
                                                                  {"block_id": "2.p9", "kind": "officer", "note": "Not in this batch."}]})])

    kit = Kit(run, models)
    kit.findings.update(FINDINGS)
    assert claims.read(draft, kit) == [{"block_id": "7.2", "kind": "exception", "finding_id": None, "note": "An extension is allowed."}]
    assert asked == [("editor", "claims 1")]
    broken = Kit(run, lambda role, label: ScriptedModel([RuntimeError("down")] * 6))
    broken.findings.update(FINDINGS)
    assert claims.read(draft, broken) == [] and claims.apply(draft, FINDINGS, [])[0] == draft

    # the run's status is told how many parts each reader has read, the moment it hands in, and only then
    told = []
    kit = Kit(run, lambda role, label: ScriptedModel([[Call("submit_checks", {"problems": []}),
                                                       Call("submit_checks", {"problems": []})]]))
    kit.findings.update(FINDINGS)
    claims.read(draft, kit, told.append)
    assert told == [len(claims.parts(draft, FINDINGS))]  # one batch, counted once though handed in twice
    told.clear()
    claims.read(draft, broken, told.append)
    assert told == []
