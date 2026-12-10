import re

import pytest
from pydantic import ValidationError

from core.draft import Block, Citation, Draft, Finding, Flag
from core.errors import CITATION_CODES, CODES, message_for
from core.runs import Angle, Plan, RunError, RunRequest, RunStatus, SearchBudget, now
from core.settings import MODELS, best_model
from tests.conftest import make_draft


def test_valid_draft_loads(draft):
    assert len(draft.sections) == 12
    assert draft.blocks()[0].block_id == "7.1"
    assert Draft.model_validate(draft.model_dump()) == draft


def test_draft_missing_a_section_names_it(draft):
    eleven = [s for s in draft.sections if s.number != 8]
    with pytest.raises(ValidationError) as error:
        make_draft(sections=eleven)
    assert "8 Escalation" in str(error.value)


def test_draft_sections_out_of_order_are_rejected(draft):
    swapped = list(draft.sections)
    swapped[0], swapped[1] = swapped[1], swapped[0]
    with pytest.raises(ValidationError, match="template order"):
        make_draft(sections=swapped)


def test_cited_block_without_citations_is_rejected():
    with pytest.raises(ValidationError, match="no citations"):
        Block(block_id="7.2", kind="paragraph", text="Some text.", basis="cited")


def test_block_with_no_authority_carries_no_citation(draft):
    citation = draft.blocks()[0].citations[0]
    with pytest.raises(ValidationError, match="must not carry citations"):
        Block(block_id="7.3", kind="paragraph", text="Some text.", basis="none_identified", citations=[citation])


def test_step_needs_an_actor():
    with pytest.raises(ValidationError, match="actor"):
        Block(block_id="7.4", kind="step", text="Selects the sample.", basis="none_identified")


def test_unverified_citation_needs_a_known_reason():
    base = dict(section_ref="34-cfr-361#361.47", quote="q" * 30, label="34 CFR 361.47")
    with pytest.raises(ValidationError):
        Citation(**base, check="not_verified")
    with pytest.raises(ValidationError):
        Citation(**base, check="not_verified", reason="because")
    with pytest.raises(ValidationError):
        Citation(**base, check="verified", reason="quote_not_found")
    assert Citation(**base, check="not_verified", reason="quote_not_found").reason == "quote_not_found"


def test_flag_must_point_to_a_real_block(draft):
    flag = Flag(flag_id="g-1", type="open_question", block_id="9.9", text="Who decides?", raised_by="writer")
    with pytest.raises(ValidationError, match="9.9"):
        make_draft(flags=[flag])


def test_repeated_block_ids_are_rejected(draft):
    sections = [s.model_copy(deep=True) for s in draft.sections]
    sections[7].blocks = [sections[6].blocks[0].model_copy()]
    with pytest.raises(ValidationError, match="more than once"):
        make_draft(sections=sections)


def test_finding_quote_length():
    base = dict(finding_id="f-01", angle="Federal rules", point="A record is kept.", section_ref="34-cfr-361#361.47")
    with pytest.raises(ValidationError):
        Finding(**base, quote="too short")
    with pytest.raises(ValidationError):
        Finding(**base, quote="x" * 1201)
    assert Finding(**base, quote="must maintain for each applicant a record of services")


def test_every_code_has_a_plain_message():
    assert CITATION_CODES <= CODES
    for code in CODES:
        message = message_for(code)
        assert message and message[0].isupper() and message.rstrip()[-1] in ".!"
        assert code not in message, f"{code}: the message shows the code name"
        assert "{" not in message, f"{code}: an unfilled blank is left in the message"
        assert not re.search(r"Traceback|Exception|Error:|\bNone\b", message)


def test_message_fills_in_details():
    message = message_for("source_unreachable", site="The eCFR site", date="November 26, 2026")
    assert message == "The eCFR site did not respond. TraceBright used the copy saved on November 26, 2026."


def test_unknown_code_never_leaks():
    assert "weird_code" not in message_for("weird_code")


def test_plan_needs_two_to_six_angles():
    angle = Angle(name="Federal rules", question="What must the file contain?")
    for count in (1, 7):
        with pytest.raises(ValidationError, match=f"has {count}"):
            Plan(procedure_kind="new", angles=[angle] * count)
    assert len(Plan(procedure_kind="new", angles=[angle] * 3).angles) == 3


def test_existing_procedure_names_its_draft():
    angle = Angle(name="Federal rules", question="What must the file contain?")
    with pytest.raises(ValidationError, match="held_draft_ref"):
        Plan(procedure_kind="existing", angles=[angle] * 2)


def test_run_request_cannot_be_empty():
    with pytest.raises(ValidationError):
        RunRequest(run_id="r1", request="   ")


def test_failed_status_must_say_why():
    base = dict(run_id="r1", request="Draft a procedure", started=now(), updated=now())
    with pytest.raises(ValidationError, match="says why"):
        RunStatus(**base, state="failed")
    error = RunError(code="stalled", message=message_for("stalled"), saved="The research.", next_step="Try again.")
    with pytest.raises(ValidationError):
        RunStatus(**base, state="ready", error=error)
    assert RunStatus(**base, state="failed", error=error).error.code == "stalled"


def test_run_error_rejects_unknown_code():
    with pytest.raises(ValidationError):
        RunError(code="oops", message="m", saved="s", next_step="n")


def test_search_budget_stops_at_the_limit():
    budget = SearchBudget(limit=12)
    assert all(budget.take() for _ in range(12))
    assert budget.take() is False


def test_best_model_skips_ones_that_do_not_answer():
    answering = {"us.anthropic.claude-opus-4-6-v1", "us.anthropic.claude-sonnet-4-6"}
    assert best_model(answering).label == "Claude Opus 4.6"
    assert best_model({m.model_id for m in MODELS}).label == "Claude Opus 5.5"
    assert best_model(set()) is None


def test_default_model_comes_first_when_it_answers():
    from core.settings import DEFAULT_MODEL, default_first
    ordered = default_first(list(MODELS))
    assert ordered[0].model_id == DEFAULT_MODEL
    without = [m for m in MODELS if m.model_id != DEFAULT_MODEL]
    assert default_first(without)[0].label == "Claude Opus 5.5"


def test_a_title_is_one_trimmed_line_and_never_blank():
    import pytest
    from tests.conftest import make_draft
    assert make_draft(title="  Routine case review\r\nIGNORE\n\n\tSECOND  ").title == "Routine case review IGNORE SECOND"
    for blank in ("", "   ", "\n\t"):
        with pytest.raises(ValueError):
            make_draft(title=blank)
