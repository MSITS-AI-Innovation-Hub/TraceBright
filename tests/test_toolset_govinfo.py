import json

import pytest

from tests.fakeweb import FakeWeb, make_run
from toolsets import tools_module
from toolsets._shared import aws, capture

PKG = "USCODE-2024-title29"
GRAN = "USCODE-2024-title29-chap16-subchapV-sec794"
BASE = f"https://api.govinfo.gov/packages/{PKG}/granules/{GRAN}"


class FakeSsm:
    def __init__(self, values):
        self.values, self.asked = values, []

    def get_parameter(self, Name, WithDecryption):
        self.asked.append(Name)
        if Name not in self.values:
            raise RuntimeError("ParameterNotFound")
        return {"Parameter": {"Value": self.values[Name]}}


@pytest.fixture
def web(monkeypatch):
    fake = FakeWeb()
    monkeypatch.setattr(capture, "_transport", fake)
    monkeypatch.setattr(capture, "today", lambda: "2026-11-27")
    return fake


@pytest.fixture(autouse=True)
def no_aws():
    yield
    aws.use_clients()


@pytest.fixture
def tools(tmp_path):
    run = make_run(tmp_path)
    search, document = tools_module("govinfo").make_tools(run)
    return run, search, document


def test_without_a_key_both_tools_say_govinfo_is_not_set_up(web, tools):
    aws.use_clients(ssm=FakeSsm({}))
    _, search, document = tools
    assert "govinfo is not set up" in search("rehabilitation")
    assert "govinfo is not set up" in document(PKG, GRAN)
    assert web.calls == []


def test_the_key_comes_from_parameter_store_and_is_sent_as_a_header_only(web, tools):
    ssm = FakeSsm({"/tracebright/govinfo-key": "secret-key"})
    aws.use_clients(ssm=ssm)
    web.add("https://api.govinfo.gov/search", {"results": [
        {"title": "Nondiscrimination under Federal grants", "packageId": PKG, "granuleId": GRAN,
         "collectionCode": "USCODE", "dateIssued": "2024-12-31"}]})
    _, search, _ = tools
    answer = search("nondiscrimination", collection="uscode")
    assert ssm.asked == ["/tracebright/govinfo-key"]
    call = web.calls[0]
    assert call["headers"]["X-Api-Key"] == "secret-key" and "secret-key" not in call["url"]
    assert "collection:(USCODE)" in json.loads(call["data"])["query"]
    assert f"package_id: {PKG}" in answer and f"granule_id: {GRAN}" in answer
    assert "secret-key" not in answer


def test_document_is_saved_as_a_us_code_section(web, tools):
    aws.use_clients(ssm=FakeSsm({"/tracebright/govinfo-key": "k"}))
    web.add(f"{BASE}/summary", {"title": "Nondiscrimination under Federal grants and programs", "dateIssued": "2024-12-31",
                                "collectionName": "United States Code",
                                "detailsLink": "https://www.govinfo.gov/app/details/x"})
    web.add(f"{BASE}/htm", "<html><body><h3>§794. Nondiscrimination</h3><p>No otherwise qualified individual.</p></body></html>")
    run, _, document = tools
    answer = document(PKG, GRAN)
    assert "Citation: 29 U.S.C. 794" in answer and "No otherwise qualified individual." in answer
    assert "Status: in_force" in answer
    ref = next(line for line in answer.splitlines() if line.startswith("Section ref:")).split(": ")[1]
    assert run.store.get(ref).origin == "web_found" and ref in run.read_log


def test_missing_document_and_bad_ids(web, tools):
    aws.use_clients(ssm=FakeSsm({"/tracebright/govinfo-key": "k"}))
    _, _, document = tools
    assert "no readable text" in document("USCODE-1900-title1", None)
    assert "letters, digits" in document("../x", None)


def test_key_is_read_once_per_run(web, tools):
    ssm = FakeSsm({"/tracebright/govinfo-key": "k"})
    aws.use_clients(ssm=ssm)
    web.add("https://api.govinfo.gov/search", {"results": []})
    _, search, _ = tools
    search("a")
    search("b")
    assert len(ssm.asked) == 1
