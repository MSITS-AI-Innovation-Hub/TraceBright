import pytest

from core.sources import Section
from tests.fakeweb import FakeWeb, make_run
from toolsets import tools_module
from toolsets._shared import capture

LINK = "https://www.govinfo.gov/link/uscode/29/794?link-type=html"
FINAL = "https://www.govinfo.gov/content/pkg/USCODE-2024-title29/html/USCODE-2024-title29-chap16-subchapV-sec794.htm"
PAGE = """<html><head><title>U.S.C. Title 29 - LABOR</title></head><body>
<span>29 U.S.C. </span><br/>
<span>United States Code, 2024 Edition</span><br/>
<span>Title 29 - LABOR</span><br/>
<span>CHAPTER 16 - VOCATIONAL REHABILITATION AND OTHER REHABILITATION SERVICES</span><br/>
<span>Sec. 794 - Nondiscrimination under Federal grants and programs</span><br/>
<span>From the U.S. Government Publishing Office, <a href="http://www.gpo.gov">www.gpo.gov</a></span><br/><br/>
<!-- documentid:29_794  usckey:2900 currentthrough:20250106 documentPDFPage:300 -->
<h3 class="section-head">&sect;794. Nondiscrimination under Federal grants and programs</h3>
<h4>(a) Promulgation of rules and regulations</h4>
<p>No otherwise qualified individual with a disability shall be excluded from participation.</p>
</body></html>"""


@pytest.fixture
def web(monkeypatch):
    fake = FakeWeb()
    monkeypatch.setattr(capture, "_transport", fake)
    monkeypatch.setattr(capture, "today", lambda: "2026-11-27")
    return fake


@pytest.fixture
def run(tmp_path):
    stored = Section(source_id="29-usc-ch-16", section_id="722", citation="29 U.S.C. 722", heading="Eligibility and individualized plans",
                     text="Eligibility text stored in the library.", kind="law", jurisdiction="federal",
                     status="in_force", url="https://www.govinfo.gov/x", retrieved="2026-11-26")
    return make_run(tmp_path, [stored])


def test_stored_section_is_returned_without_any_request(web, run):
    (usc_section,) = tools_module("us-code").make_tools(run)
    answer = usc_section(29, "722")
    assert "Section ref: 29-usc-ch-16#722" in answer and "Eligibility text stored" in answer
    assert web.calls == []
    assert "29-usc-ch-16#722" in run.read_log


def test_section_not_stored_comes_from_govinfo_and_is_saved(web, run):
    web.redirect(LINK, FINAL)
    web.add(FINAL, PAGE)
    (usc_section,) = tools_module("us-code").make_tools(run)
    answer = usc_section(29, "§ 794")
    assert "Citation: 29 U.S.C. 794 (Nondiscrimination under Federal grants and programs)" in answer
    assert "No otherwise qualified individual" in answer
    assert "2024 edition" in answer and "current through 2025-01-06" in answer
    assert "<h3>" not in answer and "Sec. 794 - " not in answer
    ref = next(line for line in answer.splitlines() if line.startswith("Section ref:")).split(": ")[1]
    assert run.store.get(ref).origin == "web_found" and ref in run.read_log


def test_unknown_section_is_a_plain_sentence(web, run):
    (usc_section,) = tools_module("us-code").make_tools(run)
    answer = usc_section(29, "99999")
    assert "no section 99999" in answer
    assert "29 U.S.C. 722" in answer


def test_bad_input_is_refused_before_any_request(web, run):
    (usc_section,) = tools_module("us-code").make_tools(run)
    assert "title" in usc_section(0, "794")
    assert "section" in usc_section(29, "../etc")
    assert web.calls == []


@pytest.mark.live
def test_live_govinfo_section(tmp_path):
    run = make_run(tmp_path)
    (usc_section,) = tools_module("us-code").make_tools(run)
    answer = usc_section(29, "794")
    assert "Citation: 29 U.S.C. 794" in answer and "otherwise qualified individual" in answer
