import io
import sys
import zipfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "infra"))
import web_hosting  # noqa: E402


@pytest.fixture
def dist(tmp_path):
    (tmp_path / "assets").mkdir()
    (tmp_path / "index.html").write_text("<html></html>")
    (tmp_path / "assets" / "app.js").write_text("console.log(1)")
    return tmp_path


def test_the_page_zip_holds_the_files_at_its_root_and_is_the_same_every_time(dist):
    first, first_hash = web_hosting.zip_folder(dist)
    second, second_hash = web_hosting.zip_folder(dist)
    assert first == second and first_hash == second_hash
    assert sorted(zipfile.ZipFile(io.BytesIO(first)).namelist()) == ["assets/app.js", "index.html"]


class FakeAmplify:
    class exceptions:
        class NotFoundException(Exception):
            pass

    def __init__(self, page_hash=None):
        self.apps, self.branches, self.started, self.tags = [], set(), [], {}
        self.page_hash = page_hash

    def list_apps(self, **kwargs):
        return {"apps": self.apps}

    def create_app(self, **kwargs):
        app = {"appId": "a1", "name": kwargs["name"], "defaultDomain": "a1.amplifyapp.com", "appArn": "arn:a1"}
        self.apps.append(app)
        return {"app": app}

    def update_app(self, appId, customHeaders):
        for app in self.apps:
            if app["appId"] == appId:
                app["customHeaders"] = customHeaders

    def get_branch(self, appId, branchName):
        if branchName not in self.branches:
            raise self.exceptions.NotFoundException()

    def create_branch(self, appId, branchName, stage):
        self.branches.add(branchName)

    def list_jobs(self, **kwargs):
        return {"jobSummaries": [{"jobId": "1", "status": "SUCCEED"}] if self.page_hash else []}

    def list_tags_for_resource(self, resourceArn):
        return {"tags": {"PageHash": self.page_hash} if self.page_hash else {}}

    def create_deployment(self, appId, branchName):
        return {"jobId": "2", "zipUploadUrl": "https://upload"}

    def start_deployment(self, appId, branchName, jobId):
        self.started.append(jobId)

    def get_job(self, appId, branchName, jobId):
        return {"job": {"summary": {"status": "SUCCEED"}}}

    def tag_resource(self, resourceArn, tags):
        self.tags.update(tags)


class Session:
    def __init__(self, amplify):
        self.amplify = amplify

    def client(self, name):
        return self.amplify


def test_publish_creates_the_app_uploads_the_zip_and_skips_an_unchanged_page(dist, monkeypatch):
    monkeypatch.setattr(web_hosting, "build_page", lambda url: dist)
    uploads = []
    monkeypatch.setattr(web_hosting, "upload", lambda url, data: uploads.append(url))
    amplify = FakeAmplify()
    said = []
    address = web_hosting.publish(Session(amplify), "tb-web", {}, "https://api/", lambda what, state: said.append(state))
    assert address == "https://main.a1.amplifyapp.com"
    assert uploads == ["https://upload"] and amplify.started == ["2"] and "PageHash" in amplify.tags
    amplify.page_hash = amplify.tags["PageHash"]
    web_hosting.publish(Session(amplify), "tb-web", {}, "https://api/", lambda what, state: said.append(state))
    assert len(uploads) == 1 and said[-1] == "unchanged"
    # The hashed files are kept by the browser for a year; the page itself is always asked for. Set once.
    headers = amplify.apps[0]["customHeaders"]
    assert "/assets/*" in headers and "max-age=31536000, immutable" in headers and "no-cache" in headers
    assert said.count("set") == 1
