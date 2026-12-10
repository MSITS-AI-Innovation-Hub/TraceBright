import time

import pytest

from agents import researcher, runner
from agents.runner import Kit, Limits
from agents.scripted_model import Call, ScriptedModel, Wait, last_tool_results
from core.runs import Angle
from tests.fakeweb import load_fixture_sections, make_run

TRUE_QUOTE = "must maintain for each applicant and eligible individual a record of services"
PARAPHRASE = "the agency has to keep a services record for every applicant"
ANGLE = Angle(name="Case records", question="What must a case file hold?", toolsets=["library"])


@pytest.fixture(autouse=True)
def no_pause(monkeypatch):
    monkeypatch.setattr(runner, "MODEL_RETRY_PAUSE", 0)


@pytest.fixture
def run(tmp_path):
    return make_run(tmp_path, load_fixture_sections())


def kit_for(run, turns):
    model = ScriptedModel(turns)
    return Kit(run, lambda role, label: model), model


def finding(ref, quote, point="The unit keeps a record of services for each applicant."):
    return {"point": point, "section_ref": ref, "quote": quote}


def good_findings():
    return [
        finding("34-cfr-361#361.47", TRUE_QUOTE),
        finding("34-cfr-361#361.41", "Processing referrals and applications",
                point="The unit processes referrals and applications."),
        finding("crm-synthetic#CRM-2.1", "Was eligibility decided within 60 days of the application?",
                point="MDRS manual item CRM-2.1 asks whether eligibility was decided within 60 days."),
    ]


def test_a_paraphrased_quote_is_rejected_with_quote_not_found(run):
    replies = []

    def resubmit(messages):
        replies.extend(last_tool_results(messages))
        return Call("submit_findings", {"findings": good_findings()[1:]})

    kit, _ = kit_for(run, [
        [Call("read_section", {"citation_or_ref": "34 CFR 361.47"}),
         Call("read_section", {"citation_or_ref": "34 CFR 361.41"}),
         Call("read_section", {"citation_or_ref": "crm-synthetic#CRM-2.1"})],
        Call("submit_findings", {"findings": [finding("34-cfr-361#361.47", PARAPHRASE),
                                              finding("34-cfr-361#361.47", TRUE_QUOTE)]}),
        resubmit,
        "should not be reached",
    ])
    result = researcher.run_researcher(ANGLE, kit)

    assert [r.reason for r in result.rejected] == ["quote_not_found"]
    assert "quote_not_found" in replies[0] and "Finding 1" in replies[0]
    assert "Accepted 1 finding(s): f-01" in replies[0]
    assert result.state == "done" and not result.thin
    assert [f.finding_id for f in result.findings] == ["f-01", "f-02", "f-03"]
    assert set(kit.findings) == {"f-01", "f-02", "f-03"}
    assert result.dropped == 0


def test_a_section_not_read_this_run_is_rejected(run):
    kit, _ = kit_for(run, [Call("submit_findings", {"findings": [finding("34-cfr-361#361.47", TRUE_QUOTE)]}),
                           Call("submit_findings", {"findings": []})])
    result = researcher.run_researcher(ANGLE, kit)
    assert [r.reason for r in result.rejected] == ["not_read_this_run"]
    assert result.state == "failed" and result.findings == []


def test_a_point_with_a_number_not_in_its_quote_is_rejected(run):
    kit, _ = kit_for(run, [Call("read_section", {"citation_or_ref": "34 CFR 361.47"}),
                           Call("submit_findings", {"findings": [
                               finding("34-cfr-361#361.47", TRUE_QUOTE, point="Keep the record for 5 years.")]}),
                           "I have nothing more."])
    result = researcher.run_researcher(ANGLE, kit)
    assert [r.reason for r in result.rejected] == ["number_not_in_quote"]
    assert result.dropped == 1


def test_a_malformed_submission_lists_every_bad_field(run):
    seen = []

    def look(messages):
        seen.extend(last_tool_results(messages))
        return "stop"

    kit, _ = kit_for(run, [Call("submit_findings", {"findings": [{"point": "x"}, {"quote": "y"}]}), look, "stop"])
    researcher.run_researcher(ANGLE, kit)
    reply = seen[0]
    assert "findings.0.section_ref" in reply and "findings.0.quote" in reply
    assert "findings.1.point" in reply and "findings.1.section_ref" in reply
    assert "pydantic" not in reply


def test_after_a_timeout_the_findings_submitted_so_far_are_kept(run, monkeypatch):
    monkeypatch.setattr(researcher, "LIMITS", Limits(seconds=1, tool_calls=25))
    kit, _ = kit_for(run, [
        [Call("read_section", {"citation_or_ref": "34 CFR 361.47"})],
        Call("submit_findings", {"findings": [finding("34-cfr-361#361.47", TRUE_QUOTE)]}),
        Wait(5),
        "never reached",
    ])
    started = time.monotonic()
    result = researcher.run_researcher(ANGLE, kit)
    assert time.monotonic() - started < 4
    assert result.timed_out
    assert [f.quote for f in result.findings] == [TRUE_QUOTE]
    assert result.state == "done" and result.thin
    assert any("ran out of time" in n.message for n in result.notices)


def test_tool_calls_past_the_limit_are_refused_but_submit_still_works(run, monkeypatch):
    monkeypatch.setattr(researcher, "LIMITS", Limits(seconds=60, tool_calls=2))
    seen = []

    def submit(messages):
        seen.extend(last_tool_results(messages))
        return Call("submit_findings", {"findings": [finding("34-cfr-361#361.47", TRUE_QUOTE)]})

    kit, _ = kit_for(run, [
        Call("read_section", {"citation_or_ref": "34 CFR 361.47"}),
        Call("read_section", {"citation_or_ref": "34 CFR 361.41"}),
        Call("read_section", {"citation_or_ref": "34 CFR 361.42"}),
        submit, "nothing more",
    ])
    result = researcher.run_researcher(ANGLE, kit)
    assert "used all 2 tool calls" in seen[0] and "Call submit_findings now" in seen[0]
    assert "34-cfr-361#361.42" not in run.read_log
    assert len(result.findings) == 1


def test_a_researcher_that_never_submits_is_asked_once_then_fails(run):
    kit, model = kit_for(run, ["I think the answer is in 34 CFR 361.47.", "Still no."])
    result = researcher.run_researcher(ANGLE, kit)
    assert model.calls == 2
    assert result.state == "failed"
    assert "without handing in findings" in result.note


def test_a_model_that_keeps_failing_fails_the_researcher_after_two_retries(run):
    kit, model = kit_for(run, [RuntimeError("service down")] * 5)
    result = researcher.run_researcher(ANGLE, kit)
    assert model.calls == 3
    assert result.state == "failed"
    assert "did not answer" in result.note


def test_status_reports_sections_read_and_findings(run):
    updates = []
    kit, _ = kit_for(run, [
        [Call("read_section", {"citation_or_ref": "34 CFR 361.47"}),
         Call("read_section", {"citation_or_ref": "34 CFR 361.41"}),
         Call("read_section", {"citation_or_ref": "crm-synthetic#CRM-2.1"})],
        Call("submit_findings", {"findings": good_findings()}),
    ])
    researcher.run_researcher(ANGLE, kit, on_status=updates.append)
    assert updates[0].state == "working"
    assert max(u.sections_read for u in updates) == 3
    assert updates[-1].state == "done" and updates[-1].findings == 3


def test_toolsets_are_library_plus_known_suggestions():
    angle = Angle(name="x", question="y", toolsets=["ecfr", "nope", "library"])
    assert researcher.toolset_names(angle) == ["library", "ecfr"]


def test_gaps_are_kept_with_the_result(run):
    kit, _ = kit_for(run, [Call("read_section", {"citation_or_ref": "34 CFR 361.47"}),
                           Call("submit_findings", {"findings": [finding("34-cfr-361#361.47", TRUE_QUOTE)],
                                                    "gaps": ["IIA Standard 1110: only an index entry is held."]}),
                           "done"])
    result = researcher.run_researcher(ANGLE, kit)
    assert result.gaps == ["IIA Standard 1110: only an index entry is held."]


def test_near_the_time_limit_only_submit_runs(run, monkeypatch):
    monkeypatch.setattr(researcher, "LIMITS", Limits(seconds=2, tool_calls=25))
    monkeypatch.setattr(researcher, "WRAP_UP", 0.25)
    seen = []

    def submit(messages):
        seen.extend(last_tool_results(messages))
        return Call("submit_findings", {"findings": [finding("34-cfr-361#361.47", TRUE_QUOTE)]})

    kit, _ = kit_for(run, [Call("read_section", {"citation_or_ref": "34 CFR 361.47"}), Wait(0.6),
                           Call("read_section", {"citation_or_ref": "34 CFR 361.41"}), submit, "done"])
    result = researcher.run_researcher(ANGLE, kit)
    assert "time is nearly up" in seen[0]
    assert "34-cfr-361#361.41" not in run.read_log
    assert len(result.findings) == 1 and not result.timed_out


def test_a_site_that_did_not_respond_is_named_once_in_the_run_notices(run, monkeypatch):
    from toolsets._shared import capture

    def down(url, **kwargs):
        raise OSError("down")

    monkeypatch.setattr(capture, "_transport", down)
    shown = []
    run.on_notice = shown.append
    angle = Angle(name="Federal rules", question="What do the rules say?", toolsets=["ecfr"])
    kit, _ = kit_for(run, [
        [Call("ecfr_search", {"query": "record of services"}), Call("ecfr_search", {"query": "eligibility"})],
        Call("read_section", {"citation_or_ref": "34 CFR 361.47"}),
        Call("submit_findings", {"findings": [finding("34-cfr-361#361.47", TRUE_QUOTE)]}),
        "done",
    ])
    researcher.run_researcher(angle, kit)
    assert len(shown) == 1 and "www.ecfr.gov did not respond" in shown[0]


def test_a_quote_from_past_the_part_of_a_section_shown_is_rejected_with_where_to_read_on(run, monkeypatch):
    from toolsets._shared import capture
    monkeypatch.setattr(capture, "RESULT_CHARS", 40)
    replies = []

    def resubmit(messages):
        replies.extend(last_tool_results(messages))
        return "Done."

    kit, _ = kit_for(run, [
        Call("read_section", {"citation_or_ref": "34 CFR 361.47"}),
        Call("submit_findings", {"findings": [finding("34-cfr-361#361.47", TRUE_QUOTE)]}),
        resubmit,
    ])
    result = researcher.run_researcher(ANGLE, kit, minimum=1)
    assert result.findings == []
    assert "start=40" in replies[0]


def test_status_counts_each_quote_code_refused_and_names_the_sections_read_and_found(run):
    updates = []
    kit, _ = kit_for(run, [
        [Call("read_section", {"citation_or_ref": "34 CFR 361.47"}),
         Call("read_section", {"citation_or_ref": "34 CFR 361.41"}),
         Call("read_section", {"citation_or_ref": "crm-synthetic#CRM-2.1"})],
        Call("submit_findings", {"findings": [finding("34-cfr-361#361.47", PARAPHRASE),
                                              finding("34-cfr-361#361.47", TRUE_QUOTE)]}),
        Call("submit_findings", {"findings": good_findings()[1:] + [finding("34-cfr-361#361.41", PARAPHRASE)]}),
    ])
    result = researcher.run_researcher(ANGLE, kit, on_status=updates.append)
    first = next(u for u in updates if u.findings == 1)
    assert (first.refused, first.found_refs) == (1, ["34-cfr-361#361.47"])  # told with the hand-in, not later
    last = updates[-1]
    assert last.state == "done" and last.findings == 3 and last.refused == 2 == len(result.rejected)
    # the three sections were read by calls of one turn, so in the order the calls came back
    assert sorted(last.read_refs) == ["34-cfr-361#361.41", "34-cfr-361#361.47", "crm-synthetic#CRM-2.1"]
    assert last.sections_read == len(last.read_refs)
    assert last.found_refs == ["34-cfr-361#361.47", "34-cfr-361#361.41", "crm-synthetic#CRM-2.1"]
    assert all(u.refused is not None and u.read_refs is not None and u.found_refs is not None for u in updates)
    assert [u.refused for u in updates] == sorted(u.refused for u in updates)  # only ever goes up


def test_a_second_try_at_an_angle_keeps_counting_what_code_refused_on_the_first(run):
    updates = []
    kit, _ = kit_for(run, [Call("read_section", {"citation_or_ref": "34 CFR 361.47"}),
                           Call("submit_findings", {"findings": [finding("34-cfr-361#361.47", TRUE_QUOTE)]})])
    researcher.run_researcher(ANGLE, kit, on_status=updates.append, refused_before=2)
    assert updates[0].refused == 2 and updates[-1].refused == 2 and updates[-1].findings == 1
