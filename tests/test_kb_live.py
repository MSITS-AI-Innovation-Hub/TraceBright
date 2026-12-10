"""Calls AWS. Run with `AWS_PROFILE=tracebright pytest -m live tests/test_kb_live.py` after `kb build` and `kb sync`."""
import pytest

from core.search import SearchHit
from library_build import kb

pytestmark = pytest.mark.live


@pytest.fixture(scope="module")
def searcher():
    return kb.KnowledgeBaseSearcher.from_name()


def test_the_knowledge_base_exists_and_is_active():
    clients = kb.Clients()
    assert kb.status(clients, out=lambda line: None)


def test_a_full_sentence_question_finds_the_section_first(searcher):
    hits = searcher.search("When must the individualized plan for employment be developed, and how often is it reviewed?",
                           max_results=5)
    assert all(isinstance(hit, SearchHit) for hit in hits)
    top = hits[0]
    assert top.section_ref == "34-cfr-361#361.45"
    assert top.citation == "34 CFR 361.45" and top.heading and top.status == "in_force" and top.snippet


def test_filters_narrow_the_results(searcher):
    hits = searcher.search("record of services", jurisdiction="mississippi", kind="rule", max_results=5)
    assert hits
    assert all(hit.section_ref.startswith("ms-") for hit in hits)


def test_mdrs_practice_documents_are_found_with_a_filter(searcher):
    hits = searcher.search("routine case review sampling", jurisdiction="mdrs", kind="practice", max_results=5)
    assert hits and all(hit.section_ref.startswith("mdrs-") for hit in hits)
