import importlib

import pytest

from core.sources import Section
from tests.fakeweb import FakeWeb, make_run
from toolsets import tools_module
from toolsets._shared import capture

URL = "https://secure.ssa.gov/poms.nsf/lnx/0430001001"
PAGE = """<html><head><title>SSA - POMS: DI 30001.001 - Disability Determination Services (DDS) Quality Assurance System - 10/23/2009</title></head>
<body><div id="menu">Site menu</div><div id="divBody"><div class="poms">
<h1 class="sectitle"><a class="poms">DI 30001.001 </a>Disability Determination Services (DDS) Quality Assurance System</h1>
<div class="poms-subsection1"><h2>A. Introduction</h2><p class="poms-para">Each state is responsible for providing an in-depth
review of adjudicated claims.</p></div></div><div class="gov-sites">Follow us</div></div></body></html>"""


@pytest.fixture
def web(monkeypatch):
    fake = FakeWeb()
    monkeypatch.setattr(capture, "_transport", fake)
    monkeypatch.setattr(capture, "today", lambda: "2026-11-27")
    return fake


@pytest.fixture
def run(tmp_path):
    stored = Section(source_id="poms-di-30001", section_id="DI-30001.002", citation="POMS DI 30001.002",
                     heading="Stored one", text="Stored POMS text.", kind="guidance", jurisdiction="federal",
                     status="in_force", url="https://secure.ssa.gov/poms.nsf/lnx/0430001002", retrieved="2026-11-26")
    return make_run(tmp_path, [stored])


def poms_section(run):
    return tools_module("ssa-poms").make_tools(run)[0]


def test_stored_page_is_read_without_a_request(web, run):
    answer = poms_section(run)("DI 30001.002")
    assert "Section ref: poms-di-30001#DI-30001.002" in answer and "Stored POMS text." in answer
    assert web.calls == []
    assert "poms-di-30001#DI-30001.002" in run.read_log


def test_references_map_to_page_addresses():
    address = importlib.import_module("toolsets.ssa-poms.tools").poms_address
    assert address("DI 30001.001") == ("POMS DI 30001.001", URL)
    assert address("POMS gn 00203.013")[1].endswith("/0200203013")
    assert address("RS 00205.001")[1].endswith("/0300205001")
    assert address("SI 00501.001")[1].endswith("/0500501001")
    assert address("DI 30001")[1].endswith("/0430001000")
    assert address("XX 1") is None and address("DI 30001.1") is None


def test_page_not_in_library_is_fetched_cleaned_and_saved(web, run):
    web.add(URL, PAGE)
    answer = poms_section(run)("DI 30001.001")
    assert "Citation: POMS DI 30001.001 (Disability Determination Services (DDS) Quality Assurance System)" in answer
    assert "Each state is responsible" in answer
    assert "Site menu" not in answer and "Follow us" not in answer and "<p" not in answer
    assert "10/23/2009" in answer and "Status: in_force" in answer
    ref = next(line for line in answer.splitlines() if line.startswith("Section ref:")).split(": ")[1]
    assert run.store.get(ref).origin == "web_found" and ref in run.read_log


def test_refresh_fetches_even_when_stored(web, run):
    web.add(URL.replace("1001", "1002"), PAGE)
    answer = poms_section(run)("DI 30001.002", refresh=True)
    assert "replaced" in answer and "Each state is responsible" in answer


def test_refresh_falls_back_to_the_stored_copy_when_the_site_is_down(web, run, monkeypatch):
    def down(url, **kwargs):
        raise OSError("down")

    monkeypatch.setattr(capture, "_transport", down)
    answer = poms_section(run)("DI 30001.002", refresh=True)
    assert "did not respond" in answer and "Stored POMS text." in answer


def test_missing_page_suggests_stored_citations(web, run):
    answer = poms_section(run)("DI 30001.999")
    assert "no POMS page for POMS DI 30001.999" in answer and "POMS DI 30001.002" in answer


def test_bad_reference_is_refused_before_any_request(web, run):
    assert "must look like DI 30001.001" in poms_section(run)("hello")
    assert web.calls == []


@pytest.mark.live
def test_live_poms_page(tmp_path):
    answer = poms_section(make_run(tmp_path))("DI 30001.001")
    assert "Citation: POMS DI 30001.001" in answer and "Quality Assurance" in answer
