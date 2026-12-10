"""Split: the whole library becomes a source store and Knowledge Base files, the same way every time."""
import hashlib
import json
import shutil
from pathlib import Path

import pytest

from core.sources import Section, SourceRecord, open_store
from library_build import split
from library_build.kb_files import MAX_WORDS, pieces, write_section

PROJECT = Path(__file__).resolve().parents[1]
LIBRARY = PROJECT / "library"  # the public library, built as docs/data-notes.md says; not in this copy
SAMPLES = PROJECT / "data" / "synthetic"
needs_library = pytest.mark.skipif(not LIBRARY.is_dir(), reason="needs the public library, which this copy "
                                   "does not include (docs/data-notes.md)")


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    root = tmp_path_factory.mktemp("build")
    lines = split.run(LIBRARY, root / "library", root / "kb", SAMPLES)
    return root, "\n".join(lines)


@needs_library
def test_the_summary_lists_each_source_and_a_total(built):
    _, output = built
    assert "34-cfr-361" in output and "133 sections" in output
    assert "Total: 232 sources" in output
    assert "Files below 98% coverage: none" in output


@pytest.mark.parametrize("citation, ref", [
    ("34 CFR 361.47", "34-cfr-361#361.47"),
    ("34 C.F.R. § 361.47", "34-cfr-361#361.47"),
    ("29 U.S.C. 722", "29-usc-ch16-subch-i#722"),
    ("Miss. Admin. Code, Title 32, Part 21, Rule 1.1.4", "ms-admin-code-32-21#1.1.4"),
    ("Mississippi Code § 25-65-9", "ms-code-25-65#25-65-9"),
    ("POMS DI 30001.001", "poms-di-30001#30001.001"),
    ("GAO Government Auditing Standards, ¶ 3.18", "gao-yellow-book-2024-02#3.18"),
    ("GAO Standards for Internal Control, ¶ 8.01", "gao-green-book-2025-02#8.01"),
    ("MSPB Policy Manual, § 5.1", "mspb-policy-and-procedures-manual#5.1"),
    ("MSPB State Employee Handbook, § 3.2", "mspb-state-employee-handbook#3.2"),
    ("89 FR 40865, § 441.302", "fr-2024-08363#441.302"),
    ("RSA TAC-23-03, p. 4", "rsa-tac-23-03#p4"),
    ("CMS 1915(c) Technical Guide v3.7, Appendix G-1", "cms-1915c-technical-guide-v3-7#G-1"),
    ("Program Evaluation OVR/OVRB Case Review Manual, CRM-2.1", "crm-synthetic#CRM-2.1"),
])
@needs_library
def test_find_by_citation_on_the_built_store(built, citation, ref):
    root, _ = built
    found = open_store(str(root / "library")).find_by_citation(citation)
    assert found is not None and found.ref == ref


@needs_library
def test_every_section_has_its_own_file_and_citation(built):
    root, _ = built
    store = open_store(str(root / "library"))
    section_files = list(store.files.keys("sections"))
    index = store.files.read(store.INDEX)
    assert len(index) == len(section_files) > 6000
    assert len(set(index.values())) == len(index)


def test_two_sources_never_give_the_same_reference():
    record = SourceRecord(source_id="a", title="A", url="u", retrieved="2026-11-26", status="in_force",
                          kind="law", jurisdiction="federal")
    one = _section("a", "1", "A 1", "text")
    other = _section("a", "1", "A one", "other text")
    results = [split.Result(Path("x"), record, [one], 1, 1.0), split.Result(Path("y"), record, [other], 1, 1.0)]
    with pytest.raises(ValueError):
        split.check_unique(results)


@needs_library
def test_knowledge_base_files_are_small_and_carry_the_citation(built):
    root, _ = built
    kb = root / "kb"
    texts = sorted(kb.rglob("*.txt"))
    assert len(texts) > 6000
    for path in texts[::50]:
        text = path.read_text(encoding="utf-8")
        meta = json.loads(Path(f"{path}.metadata.json").read_text(encoding="utf-8"))["metadataAttributes"]
        assert len(text.split()) <= MAX_WORDS
        assert text.startswith(meta["citation"])
        assert set(meta) >= {"citation", "source_id", "section_id", "jurisdiction", "kind", "status"}


def test_a_3000_word_section_gives_three_pieces_and_one_exact_text_file(tmp_path):
    paragraphs = [" ".join(f"word{p}x{w}" for w in range(100)) for p in range(30)]
    section = _section("test-source", "1.1", "Test Source, § 1.1", "\n\n".join(paragraphs))
    assert len(section.text.split()) == 3000
    texts = pieces(section)
    assert len(texts) == 3
    assert all(t.startswith("Test Source, § 1.1 (Heading) [part") for t in texts)
    assert all(len(t.split()) <= MAX_WORDS for t in texts)
    assert write_section(tmp_path / "kb", section) == 3
    store = open_store(str(tmp_path / "library"))
    store.put(section)
    assert len(list(store.files.keys("sections"))) == 1
    assert store.get(section.ref).text == section.text


@needs_library
def test_running_twice_gives_identical_output(tmp_path):
    library = tmp_path / "library"
    for relative in ("federal/regulations/34-CFR/part-363-supported-employment.txt",
                     "federal/rsa-guidance/TAC-23-03-maximizing-services-and-funds-for-quality-employment.txt",
                     "mississippi/code/title-25-ch-65-internal-audit-act.txt"):
        target = library / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(LIBRARY / relative, target)
    run = ["--library", str(library), "--out", str(tmp_path / "build" / "library"), "--samples", str(SAMPLES)]
    assert split.main(run) == 0
    first = _hashes(tmp_path / "build")
    assert split.main(run) == 0
    assert _hashes(tmp_path / "build") == first


def _hashes(folder: Path) -> dict[str, str]:
    return {str(p.relative_to(folder)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(folder.rglob("*")) if p.is_file()}


def _section(source_id: str, section_id: str, citation: str, text: str) -> Section:
    return Section(source_id=source_id, section_id=section_id, citation=citation, heading="Heading", text=text,
                   kind="law", jurisdiction="federal", status="in_force", url="https://example.gov",
                   retrieved="2026-11-26")


def test_the_build_writes_one_bundle_of_every_section_for_search(built):
    root, _ = built
    store = open_store(str(root / "library"))
    bundle = store.read_bundle()
    assert len(bundle) == len(list(store.files.keys("sections")))
    assert {s.ref for s in bundle} == set(store.files.read(store.INDEX).values())
