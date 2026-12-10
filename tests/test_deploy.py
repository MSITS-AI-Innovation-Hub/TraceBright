"""Review findings M5 and M6: deploy's dry logic, without AWS."""
import base64
import hashlib
import importlib
import sys
from fnmatch import fnmatchcase
from pathlib import Path

import boto3
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "infra"))

ACCOUNT = "000000000000"


class FakeSession:
    def __init__(self, *args, **kwargs):
        pass

    def client(self, name, **kwargs):
        assert name == "sts", f"deploy called {name} while loading"
        return type("Sts", (), {"get_caller_identity": lambda self: {"Account": ACCOUNT}})()


@pytest.fixture
def deploy(monkeypatch):
    monkeypatch.setattr(boto3, "Session", FakeSession)
    sys.modules.pop("deploy", None)
    module = importlib.import_module("deploy")
    yield module
    sys.modules.pop("deploy", None)


def allowed(policy: dict, action: str, key: str, bucket: str) -> bool:
    arn = f"arn:aws:s3:::{bucket}/{key}"
    for statement in policy["Statement"]:
        actions = statement["Action"] if isinstance(statement["Action"], list) else [statement["Action"]]
        resources = statement["Resource"] if isinstance(statement["Resource"], list) else [statement["Resource"]]
        if statement["Effect"] == "Allow" and action in actions and any(fnmatchcase(arn, r) for r in resources):
            return True
    return False


LIBRARIES = ["library/sections/a/1.json", "private/library/sections/mdrs/1.json"]
CODE = ["agent-code/agent-abc.zip", "api-code/api-abc.zip"]


def test_the_agent_reads_the_libraries_and_writes_only_runs_and_lessons(deploy):
    policy = deploy.agent_policy("kb123")
    can = lambda action, key: allowed(policy, action, key, deploy.BUCKET)
    for key in LIBRARIES:
        assert can("s3:GetObject", key) and not can("s3:PutObject", key) and not can("s3:DeleteObject", key)
    for key in CODE:
        assert not can("s3:PutObject", key) and not can("s3:DeleteObject", key)
    assert not can("s3:GetObject", "api-code/api-abc.zip")
    for key in ("runs/run-1/status.json", "runs/run-1/store/sections/web/a.json", "lessons/l1.json"):
        assert can("s3:GetObject", key) and can("s3:PutObject", key)
    assert can("s3:GetObject", "model-limits/2026-11-27/m.json") and can("s3:PutObject", "model-limits/2026-11-27/m.json")
    assert not can("s3:PutObject", "cache/runs.json") and not can("s3:DeleteObject", "model-limits/2026-11-27/m.json")
    [kb] = [s for s in policy["Statement"] if s["Action"] == "bedrock:Retrieve"]
    assert kb["Resource"].endswith(":knowledge-base/kb123")
    assert not [s for s in deploy.agent_policy("")["Statement"] if s["Action"] == "bedrock:Retrieve"]


def test_the_api_reads_the_libraries_and_keeps_runs_lessons_and_model_limits(deploy):
    policy = deploy.api_policy(None)
    can = lambda action, key: allowed(policy, action, key, deploy.BUCKET)
    for key in LIBRARIES:
        assert can("s3:GetObject", key) and not can("s3:PutObject", key) and not can("s3:DeleteObject", key)
    for key in CODE:
        assert not any(can(a, key) for a in ("s3:GetObject", "s3:PutObject", "s3:DeleteObject"))
    for key in ("runs/run-1/edited.json", "runs/run-1/word.docx", "lessons/l1.json", "model-limits/2026-11-27/m.json"):
        assert can("s3:GetObject", key) and can("s3:PutObject", key)
    assert can("s3:DeleteObject", "lessons/l1.json") and not can("s3:DeleteObject", "runs/run-1/status.json")


class FakeS3:
    def __init__(self, stored: dict[str, str | None]):
        self.stored = stored  # key -> ChecksumSHA256 (None: stored without one)
        self.puts = []

    def head_object(self, Bucket, Key, ChecksumMode=None):
        from botocore.exceptions import ClientError
        if Key not in self.stored:
            raise ClientError({"Error": {"Code": "404", "Message": "Not Found"}}, "HeadObject")
        found = {"ContentLength": 1}
        if self.stored[Key] is not None and ChecksumMode == "ENABLED":
            found["ChecksumSHA256"] = self.stored[Key]
        return found

    def put_object(self, Bucket, Key, Body, ChecksumSHA256=None, **kwargs):
        assert ChecksumSHA256 == base64.b64encode(hashlib.sha256(Body).digest()).decode()
        self.puts.append(Key)
        self.stored[Key] = ChecksumSHA256


@pytest.fixture
def code_zip(tmp_path):
    path = tmp_path / "agent-abc.zip"
    path.write_bytes(b"the code")
    return path, base64.b64encode(hashlib.sha256(b"the code").digest()).decode()


@pytest.mark.parametrize("stored", ["missing", "tampered", "no checksum"])
def test_code_is_uploaded_again_unless_the_stored_zip_has_the_same_hash(deploy, code_zip, stored):
    path, digest = code_zip
    key = "agent-code/agent-abc.zip"
    s3 = FakeS3({} if stored == "missing" else {key: "AAAA" if stored == "tampered" else None})
    assert deploy.upload_code(path, "agent-code/", s3) == key
    assert s3.puts == [key] and s3.stored[key] == digest


def test_code_with_the_same_hash_is_reused(deploy, code_zip):
    path, digest = code_zip
    s3 = FakeS3({"agent-code/agent-abc.zip": digest})
    deploy.upload_code(path, "agent-code/", s3)
    assert s3.puts == []


class FakeLambda:
    def __init__(self, reserved=None):
        self.reserved = reserved
        self.calls = []

    def get_function_concurrency(self, FunctionName):
        return {} if self.reserved is None else {"ReservedConcurrentExecutions": self.reserved}

    def put_function_concurrency(self, FunctionName, ReservedConcurrentExecutions):
        self.calls.append(ReservedConcurrentExecutions)
        self.reserved = ReservedConcurrentExecutions


@pytest.mark.parametrize("reserved, calls", [(None, [10]), (50, [10]), (10, [])])
def test_the_function_has_reserved_concurrency(deploy, reserved, calls):
    lam = FakeLambda(reserved)
    deploy.ensure_concurrency(lam)
    assert deploy.LAMBDA_CONCURRENCY == 10 and lam.calls == calls


def test_only_a_deployment_that_allows_outside_models_gets_their_switch_and_only_the_agent_may_read_the_key(deploy, monkeypatch):
    monkeypatch.setenv("TB_KB_ID", "kb123")
    monkeypatch.delenv("TB_OUTSIDE_MDRS_DOCS", raising=False)

    def reads_key(policy):
        return [s for s in policy["Statement"] if "secretsmanager" in str(s["Action"])]

    assert not reads_key(deploy.agent_policy("")) and not reads_key(deploy.api_policy(None))
    assert not [name for name in deploy.shared_environment() if name.startswith("TB_OUTSIDE")]
    assert not [name for name in deploy.wanted_runtime("key", "role", None)["environmentVariables"] if name.startswith("TB_OUTSIDE")]

    monkeypatch.setitem(deploy.outside, "allowed", True)
    [statement] = reads_key(deploy.agent_policy(""))
    assert statement["Action"] == "secretsmanager:GetSecretValue"  # read only: the agent cannot change or list it
    assert statement["Resource"].endswith(f":secret:{deploy.OUTSIDE_SECRET}-*") and "*" not in statement["Resource"][:-1]
    assert not reads_key(deploy.api_policy(None))  # the API never holds the key; the runtime checks it for preflight
    assert deploy.shared_environment()["TB_OUTSIDE_MODELS"] == "allowed"
    assert "TB_OUTSIDE_MDRS_DOCS" not in deploy.shared_environment()  # working papers are left out unless told to send
    runtime = deploy.wanted_runtime("key", "role", None)["environmentVariables"]
    assert runtime["TB_OUTSIDE_KEY_SECRET"] == deploy.OUTSIDE_SECRET
    function = deploy.lambda_environment("arn:runtime", None)
    assert function["TB_OUTSIDE_MODELS"] == "allowed" and "TB_OUTSIDE_KEY_SECRET" not in function
    monkeypatch.setenv("TB_OUTSIDE_MDRS_DOCS", "send")
    assert deploy.shared_environment()["TB_OUTSIDE_MDRS_DOCS"] == "send"
    monkeypatch.setenv("TB_OUTSIDE_MDRS_DOCS", "maybe")
    assert "TB_OUTSIDE_MDRS_DOCS" not in deploy.shared_environment()


def test_the_api_keeps_the_staff_setting_and_the_agent_cannot_change_it(deploy):
    api, agent = deploy.api_policy(None), deploy.agent_policy("")
    assert allowed(api, "s3:GetObject", "settings/app.json", deploy.BUCKET) and allowed(api, "s3:PutObject", "settings/app.json", deploy.BUCKET)
    assert not allowed(agent, "s3:PutObject", "settings/app.json", deploy.BUCKET)


class FakeSecrets:
    class exceptions:
        class ResourceNotFoundException(Exception):
            pass

    def __init__(self, value=None):
        self.value, self.calls = value, []

    def get_secret_value(self, SecretId):
        if self.value is None:
            raise self.exceptions.ResourceNotFoundException()
        return {"SecretString": self.value}

    def create_secret(self, Name, SecretString, **more):
        self.calls.append(("create", Name))
        self.value = SecretString

    def put_secret_value(self, SecretId, SecretString):
        self.calls.append(("put", SecretId))
        self.value = SecretString


def test_the_key_goes_to_the_secret_store_only_with_the_switch_and_is_never_printed(deploy, monkeypatch, tmp_path, capsys):
    made_up = "sk-or-test-made-up-0123456789"
    key_file = tmp_path / "openrouter-key.txt"
    monkeypatch.setattr(deploy, "OUTSIDE_KEY_FILE", key_file)
    store = FakeSecrets()
    monkeypatch.setattr(deploy.session, "client", lambda name, **more: store, raising=False)
    monkeypatch.delenv("TB_OUTSIDE_MODELS", raising=False)
    key_file.write_text(made_up + "\n")
    assert deploy.ensure_outside_key() is False and store.calls == []  # a key alone switches nothing on
    monkeypatch.setenv("TB_OUTSIDE_MODELS", "allowed")
    assert deploy.ensure_outside_key() is True and store.calls == [("create", deploy.OUTSIDE_SECRET)] and store.value == made_up
    assert deploy.ensure_outside_key() is True and len(store.calls) == 1  # unchanged: not written again
    key_file.write_text(made_up + "-new\n")
    assert deploy.ensure_outside_key() is True and store.calls[-1] == ("put", deploy.OUTSIDE_SECRET)
    key_file.unlink()
    assert deploy.ensure_outside_key() is True  # the key already stored is enough
    store.value = None
    assert deploy.ensure_outside_key() is False  # the switch without any key: outside models stay off
    assert made_up not in capsys.readouterr().out


def test_documents_staff_add_are_written_by_the_api_and_only_read_by_the_agent(deploy, monkeypatch):
    api, agent = deploy.api_policy(None), deploy.agent_policy("")
    kept, removed = "added/added-guide-abc123.json", "added-removed/added-guide-abc123.json"
    assert allowed(api, "s3:GetObject", kept, deploy.BUCKET) and allowed(api, "s3:PutObject", kept, deploy.BUCKET)
    assert allowed(api, "s3:DeleteObject", kept, deploy.BUCKET)
    assert allowed(api, "s3:GetObject", removed, deploy.BUCKET) and allowed(api, "s3:PutObject", removed, deploy.BUCKET)
    assert not allowed(api, "s3:DeleteObject", removed, deploy.BUCKET)  # kept for the drafts that quoted it
    assert allowed(agent, "s3:GetObject", kept, deploy.BUCKET)
    assert not any(allowed(agent, action, kept, deploy.BUCKET) for action in ("s3:PutObject", "s3:DeleteObject"))
    assert not allowed(agent, "s3:GetObject", removed, deploy.BUCKET)
    # The built library stays read-only for both.
    assert not allowed(api, "s3:PutObject", "library/sections/a/1.json", deploy.BUCKET)
    monkeypatch.setenv("TB_KB_ID", "kb123")
    monkeypatch.delenv("TB_LIBRARY_UPLOAD", raising=False)
    assert "TB_LIBRARY_UPLOAD" not in deploy.lambda_environment("arn:runtime", None)  # on unless told
    monkeypatch.setenv("TB_LIBRARY_UPLOAD", "off")
    assert deploy.lambda_environment("arn:runtime", None)["TB_LIBRARY_UPLOAD"] == "off"
