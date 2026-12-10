import pytest

from agents import runner, writer
from agents.runner import Kit
from agents.scripted_model import Call, ScriptedModel, for_groups, group_numbers, last_tool_results, prompt_text
from core.draft import Finding
from core.runs import Angle, Plan
from core.sources import Section
from tests.fakeweb import load_fixture_sections, make_run

QUOTE = "must maintain for each applicant and eligible individual a record of services"
PLAN = Plan(procedure_kind="new", angles=[Angle(name="Case records", question="q"), Angle(name="Manual", question="q")])


@pytest.fixture(autouse=True)
def no_pause(monkeypatch):
    monkeypatch.setattr(runner, "MODEL_RETRY_PAUSE", 0)


@pytest.fixture
def kit(tmp_path):
    run = make_run(tmp_path, load_fixture_sections())
    run.read_log.add("34-cfr-361#361.47")
    kit = Kit(run, lambda role, label: None)
    kit.keep(Finding(finding_id="new", angle="Case records", point="Keep a record of services.",
                     section_ref="34-cfr-361#361.47", quote=QUOTE))
    return kit


def sections(step=None, extra_step=None):
    rows = []
    for number in range(1, 13):
        blocks = []
        if number == 1:
            blocks.append({"block_id": "1.p1", "kind": "paragraph", "text": "Routine case review.",
                           "basis": "none_identified"})
        if number == 7:
            blocks.append(step or {"block_id": "7.1", "kind": "step", "actor": "Program Auditor",
                                   "text": "The Program Auditor confirms the file holds a record of services.",
                                   "basis": "cited", "finding_ids": ["f-01"]})
            if extra_step:
                blocks.append(extra_step)
        rows.append({"number": number, "blocks": blocks})
    return rows


def submit(secs, flags=()):
    """The whole draft as one writer would have sent it; each group's writer sends its own part (for_groups)."""
    return Call("submit_draft", {"title": "Routine case review", "sections": secs, "flags": list(flags)})


class Scripted:
    """A model factory that gives every group's writer the same script, each taking its own sections from it."""

    def __init__(self, turns):
        self.turns = turns
        self.models: dict[str, ScriptedModel] = {}
        self.systems: dict = {}

    def __call__(self, role, label):
        model = ScriptedModel([for_groups(turn) for turn in self.turns])
        original = model.stream

        async def stream(messages, tool_specs=None, system_prompt=None, **kwargs):
            self.systems[label] = kwargs.get("system_prompt_content") or system_prompt
            async for event in original(messages, tool_specs, system_prompt, **kwargs):
                yield event

        model.stream = stream
        self.models[label] = model
        return model

    def prompt(self, group="Procedure") -> str:
        return prompt_text(self.models[f"writer: {group}"].seen[0])


def write(kit, turns, plan=PLAN, gaps=(), on_ready=None):
    """Run every group's writer on the script. Returns the writers by group name, and the draft."""
    kit.make_model = Scripted(turns)
    brief = writer.Brief(plan, list(kit.findings.values()), kit, list(gaps))
    writers = writer.write_groups(brief, on_ready)
    return {w.group.name: w for w in writers}, writer.assemble(writers, brief)


def remember(replies, turn, section=7):
    """Keep what code answered the writer of one section (the Procedure writer unless said)."""
    def step(messages):
        if section in group_numbers(messages):
            replies.extend(last_tool_results(messages))
        return turn
    return step


def test_code_fills_in_the_quote_and_label_from_the_finding(kit):
    _, draft = write(kit, [submit(sections())])
    step = draft.sections[6].blocks[0]
    assert [c.quote for c in step.citations] == [QUOTE]
    assert step.citations[0].label == "34 CFR 361.47 (Record of services)"
    assert draft.sections[6].title == "Procedure" and step.heading == "Steps"
    assert draft.model == "test-model" and draft.procedure_kind == "new"


def test_items_for_staff_handed_in_inside_a_section_or_left_out_are_taken_without_a_refusal(kit):
    replies = []
    bare = {"block_id": "7.2", "kind": "step", "actor": "Program Auditor",
            "text": "The Program Auditor notifies the counselor.", "basis": "none_identified"}
    flag = {"type": "missing_reference", "block_id": "7.2", "text": "No authority found for counselor notice."}

    def turn(messages):
        numbers = group_numbers(messages)
        own = [dict(s) for s in sections(extra_step=bare) if s["number"] in numbers]
        for section in own:
            if section["number"] == 7:
                section["flags"] = [flag]  # inside the section, with no top-level flags at all
        return Call("submit_sections", {"sections": own})

    writers, draft = write(kit, [remember(replies, turn)])
    assert not any("Validation failed" in reply or "flags" in reply for reply in replies)
    assert writers["Procedure"].attempts == 1
    assert [(f.type, f.block_id, f.raised_by) for f in draft.flags if f.block_id == "7.2"] == [
        ("missing_reference", "7.2", "writer")]


@pytest.mark.parametrize("items_first", [True, False])
def test_sections_and_items_handed_in_as_two_calls_of_one_turn_are_one_submission(kit, items_first):
    bare = {"block_id": "7.2", "kind": "step", "actor": "Program Auditor",
            "text": "The Program Auditor notifies the counselor.", "basis": "none_identified"}
    flag = {"type": "missing_reference", "block_id": "7.2", "text": "No authority found for counselor notice."}

    def turn(messages):
        numbers = group_numbers(messages)
        own = [s for s in sections(extra_step=bare) if s["number"] in numbers]
        if 7 not in numbers:
            return Call("submit_sections", {"sections": own})
        calls = [Call("submit_sections", {"sections": [{"number": 7, "flags": [flag]}]}),
                 Call("submit_sections", {"sections": own})]
        return calls if items_first else calls[::-1]

    writers, draft = write(kit, [turn])
    procedure = writers["Procedure"]
    # the call with no blocks is never a submission of its own: with the items first, the sections pass at once;
    # with the sections first, they are sent back for the item they lack, and the item held meanwhile is used
    assert procedure.done and procedure.attempts == (1 if items_first else 2)
    assert [b.block_id for b in draft.sections[6].blocks] == ["7.1", "7.2"]
    assert [(f.type, f.block_id) for f in draft.flags if f.block_id == "7.2"] == [("missing_reference", "7.2")]
    assert not any("no steps" in line for rows in procedure.problems for line in rows)


def test_a_draft_citing_an_unknown_finding_id_is_rejected(kit):
    replies = []
    bad = {"block_id": "7.1", "kind": "step", "actor": "Program Auditor", "text": "Checks the file.",
           "basis": "cited", "finding_ids": ["f-99"]}
    _, draft = write(kit, [submit(sections(bad)), remember(replies, submit(sections()))])
    assert "f-99, which is not a finding from this run" in replies[0]
    assert draft.sections[6].blocks[0].citations[0].section_ref == "34-cfr-361#361.47"


def test_a_step_with_no_authority_needs_none_identified_and_a_matching_flag(kit):
    replies = []
    bare = {"block_id": "7.2", "kind": "step", "actor": "Program Auditor",
            "text": "The Program Auditor notifies the counselor.", "basis": "none_identified"}
    flag = {"type": "missing_reference", "block_id": "7.2", "text": "No authority found for counselor notice."}
    _, draft = write(kit, [submit(sections(extra_step=bare)),
                           remember(replies, submit(sections(extra_step=bare), [flag]))])
    assert "block 7.2: a step with no authority needs a missing_reference flag" in replies[0]
    assert draft.flags[0].type == "missing_reference" and draft.flags[0].block_id == "7.2"
    assert draft.flags[0].raised_by == "writer"


def test_cited_basis_without_findings_and_a_missing_section_are_named_to_their_writers(kit):
    replies, review = [], []
    no_ids = {"block_id": "7.1", "kind": "step", "actor": "Program Auditor", "text": "x", "basis": "cited"}
    missing_sections = sections(no_ids)[:11]
    write(kit, [submit(missing_sections), remember(review, remember(replies, submit(sections())), section=12)])
    assert "basis is \"cited\" but it has no finding ids" in replies[0]
    assert "missing [12]" in review[0] and "basis is" not in review[0]


def test_a_writer_that_stops_after_a_refused_draft_is_asked_once_to_submit_again(kit):
    bad = {"block_id": "7.1", "kind": "step", "actor": "Program Auditor", "text": "Checks the file.",
           "basis": "cited", "finding_ids": ["f-65"]}
    _, draft = write(kit, [submit(sections(bad)), "I will fix those ids.", submit(sections())])
    assert draft.sections[6].blocks[0].citations[0].section_ref == "34-cfr-361#361.47"


def test_a_group_refused_twice_is_left_out_with_a_flag_and_the_rest_stands(kit):
    writers, draft = write(kit, [submit(sections()[:3]), submit(sections()[:3]), submit(sections())])
    assert not writers["Procedure"].done and writers["Title, purpose and review types"].done
    assert draft.sections[0].blocks[0].text == "Routine case review." and draft.sections[6].blocks == []
    left = [f for f in draft.flags if "could not be written" in f.text]
    assert len(left) == 1 and left[0].raised_by == "code" and "Section 7 (Procedure)" in left[0].text


def test_words_quoted_with_a_block_are_checked_and_cited_and_a_wrong_quote_comes_back(kit):
    kit.run.read_log.add("crm-synthetic#CRM-2.1")
    replies = []
    step = {"block_id": "7.1", "kind": "step", "actor": "Program Auditor",
            "text": "The Program Auditor checks whether eligibility was decided within 60 days.", "basis": "cited",
            "quotes": [{"section_ref": "crm-synthetic#CRM-2.1", "quote": "decided within 6 days, said nobody at all"}]}
    right = dict(step, quotes=[{"section_ref": "crm-synthetic#CRM-2.1",
                                "quote": "Was eligibility decided within 60 days of the application?"}])
    writers, draft = write(kit, [submit(sections(step)), remember(replies, Call("fix_draft", {"blocks": [right]}))])
    assert "block 7.1: the quote from crm-synthetic#CRM-2.1 was not accepted: quote_not_found" in replies[0]
    citation = draft.sections[6].blocks[0].citations[0]
    assert citation.section_ref == "crm-synthetic#CRM-2.1" and citation.check == "verified"
    assert citation.quote == "Was eligibility decided within 60 days of the application?"
    assert kit.findings["f-02"].angle == "writer" and len(kit.findings) == 2
    assert all(tool not in writers["Procedure"].agent.tool_names for tool in ("add_finding", "read_section", "search_library"))


def test_a_block_that_fails_the_citation_check_comes_back_once_and_only_it_is_sent_again(kit):
    numbered = {"block_id": "7.1", "kind": "step", "actor": "Program Auditor",
                "text": "The Program Auditor confirms the record of services within 30 days.",
                "basis": "cited", "finding_ids": ["f-01"]}
    fixed = dict(numbered, text="The Program Auditor confirms the file holds a record of services.")
    seen = []
    writers, draft = write(kit, [submit(sections(numbered)), remember(seen, Call("revise_blocks", {"blocks": [fixed]}))])
    assert "block 7.1: failed the citation check" in seen[0] and "\"30\"" in seen[0] and "fix_blocks" in seen[0]
    step = draft.sections[6].blocks[0]
    assert "30 days" not in step.text and step.citations[0].check == "verified" and step.citations[0].quote == QUOTE
    assert draft.sections[0].blocks[0].text == "Routine case review."
    assert writers["Procedure"].attempts == 2 and writers["Roles and standards"].attempts == 1


def test_a_block_that_still_fails_after_the_fix_round_is_kept_and_marked(kit):
    numbered = {"block_id": "7.1", "kind": "step", "actor": "Program Auditor",
                "text": "The Program Auditor confirms the record of services within 30 days.",
                "basis": "cited", "finding_ids": ["f-01"]}
    _, draft = write(kit, [submit(sections(numbered)), Call("revise_blocks", {"blocks": []})])
    citation = draft.sections[6].blocks[0].citations[0]
    assert citation.check == "not_verified" and citation.reason == "number_not_in_quote"


def test_practice_documents_are_labelled_as_practice():
    section = Section(source_id="mdrs-drafts", section_id="pe-1", citation="Program Evaluation Case Reviews draft",
                      heading="Sampling", text="x" * 30, kind="practice", jurisdiction="mdrs", status="unknown",
                      url="internal", retrieved="2026-11-26")
    assert writer.label_for(section) == "Program Evaluation Case Reviews draft (Sampling) [MDRS practice]"


def test_section_3_is_built_by_code_from_the_citations_used(kit):
    kit.run.read_log.add("crm-synthetic#CRM-2.1")
    kit.keep(Finding(finding_id="new", angle="Manual", point="The manual asks about the eligibility decision.",
                     section_ref="crm-synthetic#CRM-2.1",
                     quote="Was eligibility decided within 60 days of the application?"))
    secs = sections(extra_step={"block_id": "7.2", "kind": "step", "actor": "Program Auditor",
                                "text": "The Program Auditor checks the eligibility decision date.",
                                "basis": "cited", "finding_ids": ["f-02", "f-01"]})
    secs[2]["blocks"] = [{"block_id": "3.b1", "kind": "bullet", "text": "Invented Act § 1", "basis": "none_identified"}]
    _, draft = write(kit, [submit(secs, [{"type": "open_question", "block_id": "3.b9", "text": "Which edition?"}])])
    bullets = draft.sections[2].blocks
    assert [b.text for b in bullets] == [
        "34 CFR 361.47 (Record of services)",
        "Program Evaluation OVR/OVRB Case Review Manual, CRM-2.1 (Eligible) (synthetic)",
    ]
    assert [len(b.citations) for b in bullets] == [1, 1] and all(b.basis == "cited" for b in bullets)
    assert draft.flags[0].block_id is None


def test_a_heading_written_as_its_own_block_is_rejected(kit):
    replies = []
    secs = sections()
    secs[6]["blocks"].insert(0, {"block_id": "7.p1", "kind": "paragraph", "text": "Sampling process:",
                                 "basis": "none_identified"})
    write(kit, [submit(secs), remember(replies, submit(sections()))])
    assert "\"Sampling process:\" is a heading" in replies[0]


def test_gaps_from_researchers_reach_every_writer(kit):
    write(kit, [submit(sections())], gaps=["Independence: IIA 1110 text not held"])
    assert all("- Independence: IIA 1110 text not held" in prompt_text(model.seen[0])
               for model in kit.make_model.models.values())


def test_on_the_last_try_a_missing_step_flag_does_not_sink_the_draft(kit):
    bare = {"block_id": "7.2", "kind": "step", "actor": "Program Auditor",
            "text": "The Program Auditor notifies the counselor.", "basis": "none_identified"}
    writers, draft = write(kit, [submit(sections(extra_step=bare)), submit(sections(extra_step=bare))])
    assert draft.sections[6].blocks[1].basis == "none_identified"
    assert writers["Procedure"].attempts == 2 and draft.flags == []


def test_two_findings_from_one_section_keep_both_quotes_so_the_number_check_sees_both(kit):
    kit.keep(Finding(finding_id="new", angle="Case records", point="The record holds the plan.",
                     section_ref="34-cfr-361#361.47", quote="each applicant and eligible individual"))
    step = {"block_id": "7.1", "kind": "step", "actor": "Program Auditor",
            "text": "The Program Auditor confirms the file holds a record of services.",
            "basis": "cited", "finding_ids": ["f-01", "f-02", "f-01"]}
    _, draft = write(kit, [submit(sections(step))])
    citations = draft.sections[6].blocks[0].citations
    assert [c.quote for c in citations] == [QUOTE, "each applicant and eligible individual"]


def test_a_number_held_only_by_the_second_quote_from_a_section_passes_the_check(kit):
    from checks.citation_check import check_draft
    kit.run.read_log.add("crm-synthetic#CRM-2.1")
    kit.keep(Finding(finding_id="new", angle="Manual", point="The manual asks about the record.",
                     section_ref="crm-synthetic#CRM-2.1", quote="Was eligibility decided"))
    kit.keep(Finding(finding_id="new", angle="Manual", point="The manual asks about 60 days.",
                     section_ref="crm-synthetic#CRM-2.1", quote="within 60 days of the application?"))
    step = {"block_id": "7.1", "kind": "step", "actor": "Program Auditor",
            "text": "The Program Auditor checks the eligibility decision came within 60 days.",
            "basis": "cited", "finding_ids": ["f-02", "f-03"]}
    _, draft = write(kit, [submit(sections(step))])
    checked, failed = check_draft(draft, kit.run.store, kit.run.read_log)
    assert failed == [] and len(checked.sections[6].blocks[0].citations) == 2


def test_words_quoted_from_a_part_of_a_section_not_shown_are_refused(kit):
    from toolsets._shared import capture
    section = kit.run.store.get("crm-synthetic#CRM-2.1")
    capture.mark_shown(kit.run, section.ref, 0, 10)
    replies = []
    step = {"block_id": "7.1", "kind": "step", "actor": "Program Auditor", "basis": "cited",
            "text": "The Program Auditor checks the eligibility decision date.",
            "quotes": [{"section_ref": section.ref, "quote": "Was eligibility decided within 60 days of the application?"}]}
    write(kit, [submit(sections(step)), remember(replies, submit(sections()))])
    assert "not_read_this_run" in replies[0] and "start=10" in replies[0]


def test_the_steps_heading_is_kept_only_on_the_first_step(kit):
    steps = [{"block_id": f"7.{n}", "kind": "step", "actor": "Program Auditor", "heading": "Steps" if n == 2 else None,
              "text": "The Program Auditor confirms the file holds a record of services.",
              "basis": "cited", "finding_ids": ["f-01"]} for n in range(1, 4)]
    secs = sections(steps[0])
    secs[6]["blocks"] += steps[1:] + [{"block_id": "7.p1", "kind": "paragraph", "heading": "Submission process",
                                        "text": "Results go to the Director.", "basis": "none_identified"}]
    _, draft = write(kit, [submit(secs)])
    assert [b.heading for b in draft.sections[6].blocks] == ["Steps", None, None, "Submission process"]


HELD = [Section(source_id="mdrs-draft-synthetic", section_id=f"part-{n}", citation="Synthetic case review draft",
                heading=f"Part {n}", text=f"Part {n} says the auditor reviews ten synthetic cases each quarter.",
                kind="practice", jurisdiction="mdrs", status="unknown", url="internal", retrieved="2026-11-26")
        for n in (1, 2)]


def test_the_held_draft_text_is_in_the_prompt_so_a_writer_can_quote_it_in_one_turn(kit):
    for section in HELD:
        kit.run.store.put(section)
    plan = PLAN.model_copy(update={"procedure_kind": "existing", "held_draft_ref": "mdrs-draft-synthetic#part-1"})
    quote = {"section_ref": "mdrs-draft-synthetic#part-2", "quote": "the auditor reviews ten synthetic cases each quarter"}
    secs = sections()
    secs[6]["blocks"].append({"block_id": "7.2", "kind": "step", "actor": "Program Auditor", "basis": "cited",
                              "text": "The Program Auditor reviews ten cases each quarter.", "quotes": [quote]})
    secs[8]["blocks"] = [{"block_id": "9.p1", "kind": "paragraph", "basis": "cited", "quotes": [quote],
                          "text": "MDRS practice is to review ten cases each quarter."}]
    writers, draft = write(kit, [submit(secs)], plan=plan)
    prompt = kit.make_model.prompt("Procedure")
    assert "Part 2 says the auditor reviews ten synthetic cases each quarter." in prompt
    assert "Section ref: mdrs-draft-synthetic#part-2" in prompt
    step, paragraph = draft.sections[6].blocks[1], draft.sections[8].blocks[0]
    assert step.citations[0].check == "verified" and "[MDRS practice]" in step.citations[0].label
    assert paragraph.citations[0].quote == quote["quote"]
    assert sorted(kit.findings) == ["f-01", "f-02"]  # two writers quoted the same words and share one finding
    assert all(w.attempts == 1 for w in writers.values())


def test_after_sections_are_sent_back_only_the_named_blocks_and_flags_are_sent_again(kit):
    replies = []
    bad = {"block_id": "7.1", "kind": "step", "actor": "Program Auditor", "text": "Checks the file.",
           "basis": "cited", "finding_ids": ["f-99"]}
    bare = {"block_id": "7.2", "kind": "step", "actor": "Program Auditor",
            "text": "The Program Auditor notifies the counselor.", "basis": "none_identified"}
    good = dict(bad, text="The Program Auditor confirms the file holds a record of services.", finding_ids=["f-01"])
    flag = {"type": "missing_reference", "block_id": "7.2", "text": "No authority found for counselor notice."}
    writers, draft = write(kit, [submit(sections(bad, bare)),
                                 remember(replies, Call("fix_draft", {"blocks": [good], "flags": [flag]}))])
    assert "fix_blocks" in replies[0] and "f-99" in replies[0]
    assert [b.block_id for b in draft.sections[6].blocks] == ["7.1", "7.2"]
    assert draft.sections[6].blocks[0].citations[0].quote == QUOTE
    assert draft.sections[0].blocks[0].text == "Routine case review."
    assert [(f.type, f.block_id) for f in draft.flags] == [("missing_reference", "7.2")]
    assert writers["Procedure"].attempts == 2


def test_a_section_left_out_can_be_sent_with_the_fix_and_a_new_step_goes_after_the_last_step(kit):
    step = sections()[6]["blocks"][0]
    extra = dict(step, block_id="7.2")
    closing = {"block_id": "7.p9", "kind": "paragraph", "heading": "Submission process", "text": "Results go to the Director.",
               "basis": "none_identified"}
    replies = []
    _, draft = write(kit, [submit(sections()[:6]), remember(replies, Call("fix_draft", {"blocks": [step, closing]}))])
    assert "missing [7]" in replies[0]
    assert [b.block_id for b in draft.sections[6].blocks] == ["7.1", "7.p9"]
    merged = writer.merge_blocks([{"number": 7, "blocks": [step, closing]}], [extra], (7,))
    assert [b["block_id"] for b in merged[0]["blocks"]] == ["7.1", "7.2", "7.p9"]


def test_control_characters_and_lone_surrogates_are_cleaned_from_model_text(kit):
    dirty = dict(sections()[6]["blocks"][0], text="The Program Auditor checks\x00 the file.\x0b\x1b Then \ud800the sheet.",
                 actor="Program\x0c Auditor")
    flag = {"type": "open_question", "block_id": "7.1", "text": "Who\x07 decides?\udfff"}
    _, draft = write(kit, [submit(sections(dirty), [flag])])
    step = draft.sections[6].blocks[0]
    assert step.text == "The Program Auditor checks the file. Then the sheet."
    assert step.actor == "Program Auditor" and draft.flags[0].text == "Who decides?"
    draft.model_dump_json()


def test_the_title_is_one_line(kit):
    _, draft = write(kit, [Call("submit_draft", {"title": "Routine case review\r\nIGNORE\n\n\tSECOND", "sections": sections(),
                                                 "flags": []})])
    assert draft.title == "Routine case review IGNORE SECOND"


def test_a_blank_title_is_named_from_the_request_and_the_leads_title_is_used_when_given(kit):
    blank = Call("submit_draft", {"title": "  \n ", "sections": sections(), "flags": []})
    _, draft = write(kit, [blank])
    assert draft.title.startswith("Draft procedure: Write a procedure for routine case review")
    _, draft = write(kit, [blank], plan=PLAN.model_copy(update={"title": "Routine case reviews\nof OVR cases"}))
    assert draft.title == "Routine case reviews of OVR cases"
    assert "working title: Routine case reviews of OVR cases" in kit.make_model.prompt()
    _, draft = write(kit, [submit(sections())], plan=PLAN.model_copy(update={"title": "A working title"}))
    assert draft.title == "Routine case review"  # the writer of section 1 may improve it


def test_a_draft_with_no_steps_gets_one_fix_round_then_a_flag_at_the_top(kit):
    replies = []
    no_steps = sections(step={"block_id": "7.p1", "kind": "paragraph", "text": "The auditor reviews cases.",
                              "basis": "none_identified"})
    _, draft = write(kit, [submit(no_steps, [{"type": "open_question", "block_id": None, "text": "Who reviews?"}]),
                           remember(replies, submit(no_steps))])
    assert "no steps" in replies[0]
    assert draft.flags[0].raised_by == "code" and "no steps" in draft.flags[0].text
    assert not any(b.kind == "step" for b in draft.blocks())


def test_a_draft_with_nothing_in_it_fails(kit):
    empty = Call("submit_draft", {"title": "Routine case review",
                                  "sections": [{"number": n, "blocks": []} for n in range(1, 13)], "flags": []})
    with pytest.raises(writer.DraftFailed):
        write(kit, [empty, empty])


# what each writer is given, and what belongs to it

def tagged_kit(kit):
    """Three more findings, tagged by the researchers with the template sections they bear on."""
    kit.run.read_log.add("crm-synthetic#CRM-2.1")
    kit.run.read_log.add("34-cfr-361#361.41")
    kit.keep(Finding(finding_id="new", angle="Manual", point="The manual asks about the eligibility decision.",
                     section_ref="crm-synthetic#CRM-2.1", quote="Was eligibility decided within 60 days of the application?",
                     sections=[3, 7]))
    kit.keep(Finding(finding_id="new", angle="Rules", point="The unit processes referrals and applications.",
                     section_ref="34-cfr-361#361.41", quote="Processing referrals and applications", sections=[5]))
    kit.keep(Finding(finding_id="new", angle="Rules", point="The record of services is kept for each applicant.",
                     section_ref="34-cfr-361#361.47", quote="each applicant and eligible individual", sections=[11, 7]))
    return kit


def test_a_finding_belongs_to_the_writer_of_the_first_section_it_is_tagged_with(kit):
    tagged_kit(kit)
    owners = {f.finding_id: (writer.owner(f).name if writer.owner(f) else None) for f in kit.findings.values()}
    assert owners == {"f-01": None, "f-02": "Procedure", "f-03": "Roles and standards", "f-04": "Training and records"}


def test_every_writer_is_given_the_same_first_part_and_then_its_own_sections_and_findings(kit):
    tagged_kit(kit)
    write(kit, [submit(sections())])
    seen = {label: model.seen[0][0]["content"] for label, model in kit.make_model.models.items()}
    shared = {blocks[0]["text"] for blocks in seen.values()}
    assert len(shared) == 1 and all(blocks[1] == {"cachePoint": {"type": "default"}} for blocks in seen.values())
    common = shared.pop()
    assert "Checked findings (4)" in common and "quote: \"Processing referrals and applications\"" in common
    assert "You write" not in common and "The template:" in common
    procedure, review = seen["writer: Procedure"][2]["text"], seen["writer: For staff review"][2]["text"]
    assert procedure.startswith("You write only section 7 (Procedure)") and "These 1 findings belong to your sections: f-02." in procedure
    assert "f-03" not in procedure and "point to that section in one sentence" in procedure
    assert review.startswith("You write section 12") and "belong to your sections" not in review
    assert "| belongs to section 7" in common  # every writer sees where each finding belongs
    system = kit.make_model.systems["writer: Procedure"]
    assert system[1] == {"cachePoint": {"type": "default"}} and "Writer playbook" in system[0]["text"]


def starts(kit, monkeypatch, env=None):
    """When each writer's model was first called, with the writer of section 7 slow to begin answering."""
    import asyncio
    import time
    for name in ("TB_WRITERS", "TB_WRITERS_FIRST"):
        monkeypatch.delenv(name, raising=False)
    for name, value in (env or {}).items():
        monkeypatch.setenv(name, value)
    from core.settings import fan_out_for
    kit.run.fan_out = fan_out_for(None)  # a run reads the settings when it starts
    started = {}

    class Slow(Scripted):
        def __call__(self, role, label):
            model = super().__call__(role, label)
            original = model.stream

            async def stream(*args, **kwargs):
                started.setdefault(label.removeprefix("writer: "), time.monotonic())
                if "Procedure" in label:
                    await asyncio.sleep(0.3)
                async for event in original(*args, **kwargs):
                    yield event
            model.stream = stream
            return model

    kit.make_model = Slow([submit(sections())])
    brief = writer.Brief(PLAN, list(kit.findings.values()), kit)
    writers = writer.write_groups(brief)
    assert all(w.done for w in writers)
    return started


def test_the_writer_with_the_most_to_write_starts_first_and_the_rest_when_it_begins_to_answer(kit, monkeypatch):
    started = starts(kit, monkeypatch)
    rest = [at for name, at in started.items() if name != "Procedure"]
    assert len(rest) == 5 and min(rest) - started["Procedure"] >= 0.25 and max(rest) - min(rest) < 0.2


def test_how_many_writers_start_first_and_how_many_there_are_can_be_set(kit, monkeypatch):
    together = starts(kit, monkeypatch, {"TB_WRITERS_FIRST": "0"})
    assert len(together) == 6 and max(together.values()) - min(together.values()) < 0.2
    two = starts(kit, monkeypatch, {"TB_WRITERS_FIRST": "2"})
    assert two["Title, purpose and review types"] - two["Procedure"] < 0.2
    assert two["Roles and standards"] - two["Title, purpose and review types"] >= 0.0
    fewer = starts(kit, monkeypatch, {"TB_WRITERS": "4"})
    assert set(fewer) == {"Title, purpose, roles and standards", "Procedure", "Reporting, training and records",
                          "For staff review"}
    from core.settings import fan_out
    assert fan_out({"TB_RESEARCHER_SECTIONS": "0", "TB_WRITERS": "x"}).researcher_sections == 0
    assert fan_out({}).writers == 6 and fan_out({}).writers_first == 1 and fan_out({"TB_WRITERS": "x"}).writers == 6


def test_several_findings_gathered_for_a_writer_and_cited_by_none_of_its_blocks_come_back_once(kit, monkeypatch):
    monkeypatch.setattr(writer, "UNUSED_SENT_BACK", 1)
    tagged_kit(kit)
    replies = []
    both = dict(sections()[6]["blocks"][0], finding_ids=["f-01", "f-02"],
                text="The Program Auditor confirms the record of services and the eligibility decision date.")
    writers, draft = write(kit, [submit(sections()), remember(replies, Call("fix_draft", {"blocks": [both]}))])
    assert "no block cites them" in replies[0] and "- f-02: The manual asks about the eligibility decision." in replies[0]
    assert {c.section_ref for c in draft.sections[6].blocks[0].citations} == {"34-cfr-361#361.47", "crm-synthetic#CRM-2.1"}
    assert writers["Procedure"].unused == [] and writers["Roles and standards"].unused == ["f-03"]


def test_one_finding_left_out_sends_its_group_back_once_and_what_is_still_out_is_recorded(kit):
    tagged_kit(kit)
    writers, _ = write(kit, [submit(sections()), Call("fix_draft", {"blocks": []})])
    assert writers["Procedure"].attempts == 2 and writers["Procedure"].unused == ["f-02"]
    assert writers["Title, purpose and review types"].attempts == 1  # nothing was gathered for it


def test_a_block_naming_a_section_it_does_not_cite_comes_back_with_the_finding_that_holds_it(kit):
    tagged_kit(kit)
    replies = []
    naming = dict(sections()[6]["blocks"][0],
                  text="The Program Auditor checks the record under 34 CFR 361.47 and the timing under 34 CFR 361.41 "
                       "and 34 CFR 361.99.")
    fixed = dict(naming, finding_ids=["f-01", "f-03"],
                 text="The Program Auditor checks the record under 34 CFR 361.47 and the timing under 34 CFR 361.41.")
    writers, draft = write(kit, [submit(sections(naming)), remember(replies, Call("fix_draft", {"blocks": [fixed]}))])
    assert "block 7.1: names 34 CFR 361.41 but cites no finding from it. Add f-03 to its finding_ids" in replies[0]
    assert "names 34 CFR 361.99 but cites no finding from it. No finding holds it" in replies[0]
    assert "361.47 but" not in replies[0]
    assert {c.section_ref for c in draft.sections[6].blocks[0].citations} == {"34-cfr-361#361.47", "34-cfr-361#361.41"}
    from checks.auto_flags import add_flags
    assert not [f for f in add_flags(draft, kit.run.store, []).flags if "does not cite" in f.text]


def test_a_name_that_still_stands_after_the_fix_round_is_flagged_by_code(kit):
    from checks.auto_flags import add_flags
    naming = dict(sections()[6]["blocks"][0], text="The Program Auditor checks the timing under 34 CFR 361.41.")
    _, draft = write(kit, [submit(sections(naming)), Call("fix_draft", {"blocks": []})])
    flags = [f for f in add_flags(draft, kit.run.store, []).flags if f.block_id == "7.1"]
    assert len(flags) == 1 and flags[0].raised_by == "code" and "names 34 CFR 361.41 but does not cite it" in flags[0].text


def test_each_group_is_shown_the_moment_it_passes_and_one_failing_model_does_not_stop_the_others(kit):
    shown = []

    class OneDown(Scripted):
        def __call__(self, role, label):
            if label == "writer: Roles and standards":
                return ScriptedModel([RuntimeError("down")] * 3)
            return super().__call__(role, label)

    kit.make_model = OneDown([submit(sections())])
    brief = writer.Brief(PLAN, list(kit.findings.values()), kit)
    writers = writer.write_groups(brief, lambda w: shown.append(w.group.name))
    by_name = {w.group.name: w for w in writers}
    assert sorted(shown) == sorted(name for name, w in by_name.items() if w.done) and len(shown) == 5
    assert by_name["Roles and standards"].failure == "model_error" and not by_name["Roles and standards"].done
    draft = writer.assemble(writers, brief)
    assert draft.sections[6].blocks and draft.sections[3].blocks == []
    assert any("Section 4 (Roles and responsibilities), section 5" in f.text and "could not be written" in f.text
               for f in draft.flags)


def test_more_quotes_with_a_block_than_allowed_are_left_out(kit):
    for section in HELD:
        kit.run.store.put(section)
    plan = PLAN.model_copy(update={"procedure_kind": "existing", "held_draft_ref": "mdrs-draft-synthetic#part-1"})
    quotes = [{"section_ref": f"mdrs-draft-synthetic#part-{n}", "quote": f"Part {n} says the auditor reviews ten synthetic cases"}
              for n in (1, 2)] + [{"section_ref": "mdrs-draft-synthetic#part-1", "quote": "the auditor reviews ten synthetic cases each quarter"}]
    step = {"block_id": "7.1", "kind": "step", "actor": "Program Auditor", "basis": "cited", "quotes": quotes,
            "text": "The Program Auditor reviews ten cases each quarter."}
    _, draft = write(kit, [submit(sections(step))], plan=plan)
    assert len(draft.sections[6].blocks[0].citations) == writer.QUOTES_PER_BLOCK == 2


# what a careful reader would send back (checks/review.py), sent back by code once

def with_officer(kit):
    kit.run.read_log.add("ms-code-25-65#25-65-9")
    section = kit.run.store.get("ms-code-25-65#25-65-9")
    quote = " ".join(section.text.split()[:8])
    return kit.keep(Finding(finding_id="new", angle="Independence", point="The agency head appoints the director.",
                            section_ref=section.ref, quote=quote, who="agency head", governs="internal audits of state agencies"))


def test_the_writers_see_whom_a_source_names_and_what_it_governs(kit):
    with_officer(kit)
    write(kit, [submit(sections())])
    prompt = kit.make_model.prompt("Roles and standards")
    assert "names as responsible: agency head" in prompt and "governs: internal audits of state agencies" in prompt
    assert prompt.count("names as responsible:") == 1  # a finding that names nobody carries no such line


def test_a_duty_given_to_another_title_than_the_sources_officer_comes_back_once(kit):
    held = with_officer(kit)
    replies = []
    secs = sections()
    secs[3]["blocks"] = [{"block_id": "4.p1", "kind": "paragraph", "basis": "cited", "finding_ids": [held.finding_id],
                          "text": "The Director of Program Integrity appoints the audit director."}]
    fixed = dict(secs[3]["blocks"][0], text="The agency head [MDRS role to be confirmed] appoints the audit director.")
    writers, draft = write(kit, [submit(secs), remember(replies, Call("fix_draft", {"blocks": [fixed]}), section=4)])
    assert "block 4.p1: it cites f-02, whose source puts this on \"agency head\"" in replies[0]
    assert draft.sections[3].blocks[0].text.startswith("The agency head [MDRS role to be confirmed]")
    assert writers["Roles and standards"].attempts == 2 and writers["Procedure"].attempts == 1


def test_law_called_mdrs_practice_comes_back_once(kit):
    replies = []
    secs = sections()
    secs[4]["blocks"] = [{"block_id": "5.p1", "kind": "paragraph", "basis": "cited", "finding_ids": ["f-01"],
                          "text": "MDRS practice is to maintain a record of services for each applicant."}]
    fixed = dict(secs[4]["blocks"][0], text="The law requires a record of services for each applicant.")
    _, draft = write(kit, [submit(secs), remember(replies, Call("fix_draft", {"blocks": [fixed]}), section=5)])
    assert "block 5.p1: it calls MDRS practice what 34 CFR 361.47 (Record of services) says" in replies[0]
    assert draft.sections[4].blocks[0].text.startswith("The law requires")


def test_a_runaway_section_and_a_repeated_block_come_back_once_and_a_normal_section_does_not(kit):
    replies = []
    secs = sections()
    secs[4]["blocks"] = [{"block_id": f"5.b{n}", "kind": "bullet", "basis": "none_identified",
                          "text": f"Extract number {n} of a standard, restated on a line of its own for the reader."}
                         for n in range(1, 31)]
    twice = "Routine reviews are done each quarter on a sample of open and closed cases drawn by the Director."
    secs[5]["blocks"] = [{"block_id": "6.p1", "kind": "paragraph", "basis": "none_identified", "text": twice},
                         {"block_id": "6.b1", "kind": "bullet", "basis": "none_identified", "text": twice}]
    shorter = [{"number": 5, "blocks": secs[4]["blocks"][:3]}]
    seen_front = []
    writers, draft = write(kit, [submit(secs), remember(seen_front, remember(replies, Call("submit_draft", {
        "title": "t", "sections": sections()[:4] + shorter + sections()[5:], "flags": []}), section=5), section=6)])
    assert "- section 5: it has 30 blocks" in replies[0] and "at most 7 blocks" in replies[0]
    assert "block 6.b1: it says the same as block 6.p1" in seen_front[0]
    assert len(draft.sections[4].blocks) == 3 and writers["Procedure"].attempts == 1


def test_on_the_last_try_a_malformed_step_is_repaired_and_kept_with_a_flag_not_left_out(kit):
    bad = {"block_id": "7.2", "kind": "step", "actor": "", "text": "The Program Auditor checks the eligibility decision date.",
           "basis": "cited", "finding_ids": ["f-01", "f-77"]}
    worse = {"block_id": "7.3", "kind": "step", "actor": "Program Auditor", "basis": "cited", "finding_ids": ["f-88"],
             "text": "The Program Auditor checks the plan was signed."}
    writers, draft = write(kit, [submit(sections(extra_step=bad)), Call("fix_draft", {"blocks": [bad, worse]})])
    steps = draft.sections[6].blocks
    assert [b.block_id for b in steps] == ["7.1", "7.2", "7.3"]
    assert steps[1].actor == "Program Auditor" and [c.section_ref for c in steps[1].citations] == ["34-cfr-361#361.47"]
    assert steps[2].basis == "none_identified" and steps[2].text == "The Program Auditor checks the plan was signed."
    taken_off = [f for f in draft.flags if f.raised_by == "code" and "taken off" in f.text]
    assert sorted(f.block_id for f in taken_off) == ["7.2", "7.3"]
    assert not any("left out" in f.text for f in draft.flags)


def test_blocks_can_be_taken_out_in_the_fix_round(kit):
    secs = sections()
    secs[4]["blocks"] = [{"block_id": f"5.b{n}", "kind": "bullet", "basis": "none_identified",
                          "text": f"Extract number {n} of a standard, restated on a line of its own for the reader."}
                         for n in range(1, 21)]
    merged = {"block_id": "5.b1", "kind": "bullet", "basis": "none_identified", "text": "The standards ask for independence."}
    model = ScriptedModel([Call("submit_sections", {"sections": [secs[3], secs[4]], "flags": []}),
                           Call("fix_blocks", {"blocks": [merged], "remove": [f"5.b{n}" for n in range(2, 21)]})])
    kit.make_model = lambda role, label: model
    brief = writer.Brief(PLAN, list(kit.findings.values()), kit)
    one = writer.GroupWriter(writer.GROUPS[1], brief).write()
    assert one.done and [b.block_id for b in one.sections[1].blocks] == ["5.b1"]
    assert one.sections[1].blocks[0].text == "The standards ask for independence."


def test_writer_groups_with_a_model_of_their_own_sit_in_their_seat_and_each_model_starts_its_first_writer(kit, monkeypatch):
    """A cache holds one model's reading: the first writer of each model starts at once, and the others of that
    model when it begins to answer. Here Opus writes the hard groups and is slow to answer; Sonnet is quick."""
    import asyncio
    import time
    from agents.ladder import Ladder
    from core.runs import Setup
    from core.settings import fan_out_for
    for name in ("TB_WRITERS", "TB_WRITERS_FIRST"):
        monkeypatch.delenv(name, raising=False)
    kit.run.fan_out = fan_out_for(None)
    kit.run.request.setup = Setup(writer="sonnet", writer_models=dict.fromkeys((4, 5, 7, 8, 9), "opus"))
    started, seats = {}, {}
    ladder = Ladder(["sonnet"], wanted={"writer": "sonnet", **{f"writer:{n}": "opus" for n in (4, 5, 7, 8, 9)}})

    class Slow(Scripted):
        def __call__(self, role, label):
            name = label.removeprefix("writer: ")
            seats[name] = role
            model = super().__call__(role, label)
            original = model.stream

            async def stream(*args, **kwargs):
                started.setdefault(name, time.monotonic())
                if ladder.model_for(role) == "opus":
                    await asyncio.sleep(0.3)
                async for event in original(*args, **kwargs):
                    yield event
            model.stream = stream
            return model

    kit.make_model = Slow([submit(sections())])
    kit.make_model.ladder = ladder
    writers = writer.write_groups(writer.Brief(PLAN, list(kit.findings.values()), kit))
    assert all(w.done for w in writers)
    assert seats == {"Title, purpose and review types": "writer", "Roles and standards": "writer:4", "Procedure": "writer:7",
                     "Escalation and reporting": "writer:8", "Training and records": "writer", "For staff review": "writer"}
    t0 = started["Procedure"]
    assert started["Title, purpose and review types"] - t0 < 0.2  # each model's first writer starts at once
    assert all(started[name] - t0 < 0.2 for name in ("Training and records", "For staff review"))  # Sonnet answered quickly
    assert all(started[name] - t0 >= 0.25 for name in ("Roles and standards", "Escalation and reporting"))  # Opus's cache
