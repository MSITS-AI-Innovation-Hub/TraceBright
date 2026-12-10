"""MDRS practice documents. The tests use a short synthetic Word file in the same heading style as the MDRS
drafts; no MDRS text is used here."""
from pathlib import Path

import docx
import pytest

from core.sources import open_store
from library_build import load_private
from library_build.coverage import coverage
from library_build.parsers import mdrs_draft

PROJECT = Path(__file__).resolve().parents[1]


def _bold(document, text, style=None):
    paragraph = document.add_paragraph(style=style)
    paragraph.add_run(text).bold = True
    return paragraph


@pytest.fixture
def draft(tmp_path) -> Path:
    """A made-up review procedure: bold title and "Prepared by", "Section I:" over "Introduction", a Heading 2,
    bold labels inside bullet lists (not headings), and plain text."""
    document = docx.Document()
    _bold(document, "Sample Review Procedure")
    _bold(document, "Prepared by: Director of Sample Reviews")
    _bold(document, "Section I:")
    _bold(document, "Introduction")
    document.add_paragraph("This synthetic procedure explains how a sample review is planned and reported.")
    _bold(document, "Routine Sample Review")
    _bold(document, "Sampling process:", style="List Bullet")
    document.add_paragraph("Pick ten closed files at random each quarter.", style="List Bullet")
    _bold(document, "Submission process:", style="List Bullet")
    document.add_paragraph("Send the results to the director within five days.", style="List Bullet")
    document.add_paragraph("Escalation Steps", style="Heading 2")
    document.add_paragraph("Report any urgent concern to the director the same day.")
    path = tmp_path / "Sample Review Procedure - Draft 1.docx"
    document.save(str(path))
    return path


def test_a_draft_is_split_by_its_headings(draft):
    record, sections = mdrs_draft.parse(draft, retrieved="2026-10-13")
    assert record.source_id == "mdrs-draft-sample-review-procedure-draft-1"
    assert (record.kind, record.jurisdiction, record.retrieved) == ("practice", "mdrs", "2026-10-13")
    headings = [s.heading for s in sections]
    assert headings == ["Sample Review Procedure — Prepared by: Director of Sample Reviews",
                        "Section I — Introduction", "Routine Sample Review", "Escalation Steps"]
    routine = sections[2]
    assert "Sampling process" in routine.text and "Pick ten closed files" in routine.text
    assert routine.citation == "Sample Review Procedure - Draft 1, Routine Sample Review"
    assert all(s.kind == "practice" and s.jurisdiction == "mdrs" for s in sections)


def test_no_text_is_dropped(draft):
    _, sections = mdrs_draft.parse(draft)
    assert coverage("\n".join(mdrs_draft.text_lines(draft)), sections) == 1.0


def test_known_mdrs_files_get_short_ids(monkeypatch):
    monkeypatch.setitem(mdrs_draft.KNOWN_IDS, "Sample Review Procedure - Draft 1", "mdrs-draft-sample-review")
    assert mdrs_draft.source_id(Path("Sample Review Procedure - Draft 1.docx")) == "mdrs-draft-sample-review"
    assert mdrs_draft.source_id(Path("Another Sample Paper.docx")) == "mdrs-draft-another-sample-paper"


def test_load_private_writes_a_separate_store(draft, tmp_path):
    out = tmp_path / "build" / "private"
    assert load_private.main(["--out", str(out), "--source", str(draft.parent)]) == 0
    store = open_store(str(out))
    assert [r.source_id for r in store.list_sources()] == ["mdrs-draft-sample-review-procedure-draft-1"]
    found = store.find_by_citation("Sample Review Procedure - Draft 1, Routine Sample Review")
    assert found is not None and found.kind == "practice"
    assert any((tmp_path / "build" / "private-kb").rglob("*.txt.metadata.json"))
    assert [s.ref for s in store.read_bundle()] == [found.ref.partition("#")[0] + "#" + sid
                                                    for sid, _ in store.list_source(found.source_id)]


def test_load_private_refuses_a_folder_git_would_commit(draft):
    out = PROJECT / "library_build" / "not-ignored-private"
    assert load_private.main(["--out", str(out), "--source", str(draft.parent)]) == 1
    assert not out.exists()
