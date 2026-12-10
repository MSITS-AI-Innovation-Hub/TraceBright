"""Live runs against Bedrock with Haiku. Run with: pytest -m live tests/test_agents_live.py"""
import pytest

from agents.models import bedrock_factory
from agents.lead import make_plan
from agents.researcher import run_researcher
from agents.runner import Kit
from core.runs import Angle
from core.search import KeywordSearcher
from tests.fakeweb import load_fixture_sections, make_run

pytestmark = pytest.mark.live
HAIKU = "us.anthropic.claude-haiku-4-5-20251001-v1:0"
REQUEST = ("Please draft a procedure for our routine case reviews of OVR and OVRB cases. "
           "It should cover how auditors select cases, review them and report findings.")


@pytest.fixture
def kit(tmp_path):
    run = make_run(tmp_path, load_fixture_sections())
    run.request = run.request.model_copy(update={"request": REQUEST})
    return Kit(run, bedrock_factory(HAIKU), KeywordSearcher.from_store(run.store))


def test_haiku_plans_the_case_review_request_as_new_without_practice_documents(kit):
    plan = make_plan(kit.run.request, kit)
    assert plan.procedure_kind == "new"
    assert 2 <= len(plan.angles) <= 4
    assert kit.usage.totals()["total"] > 0


def test_haiku_researcher_hands_in_checked_findings_from_the_stored_manual(kit):
    angle = Angle(name="Case review checklist", toolsets=["library"],
                  question="What does the Program Evaluation OVR/OVRB Case Review Manual ask a reviewer to check "
                           "for Eligible and Service cases, and what CFR sections does it rest on?")
    result = run_researcher(angle, kit)
    assert result.state == "done"
    assert len(result.findings) >= 3
    assert any(f.section_ref.startswith("crm-synthetic#") for f in result.findings)
