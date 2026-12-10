"""Check before a demo. Every service is a fake; the library is the public fixture sections. All data synthetic."""
import time
import urllib.error
from datetime import timedelta

import pytest

from api import catalogue, limits, preflight_routes
from api.limits import remember_limit
from core import modes
from core.runs import RunFiles, RunRequest, RunStatus, now
from core.settings import AWS_MODELS, MODELS
from tests.test_api import HAIKU, OPUS, SONNET, Env

O45, S45, H45 = modes.OPUS_45, modes.SONNET_45, modes.HAIKU_45


class Runtime:
    """The agent runtime: starts runs and answers check_access."""

    def __init__(self, access=None, error=None, delay=0.0):
        self.access = access or {"knowledge_base": "ok", "web_search": "denied", "memory": "denied"}
        self.error, self.delay = error, delay
        self.asked = 0

    def __call__(self, request):
        pass

    def ask(self, payload, seconds):
        self.asked += 1
        assert payload == {"action": "check_access"} and seconds <= preflight_routes.DEADLINES["runtime"]
        time.sleep(self.delay)
        if self.error:
            raise self.error
        return {"access": self.access}


@pytest.fixture
def env(tmp_path):
    env = Env(tmp_path, answering=(O45, S45, H45, OPUS, SONNET, HAIKU))  # AWS models in force: the deployment allows no other
    env.services.start_run = Runtime()
    return env


def check(env):
    answer = env.call("GET", "/preflight?fresh=1")
    assert answer.status == 200
    return answer.body, {line["name"]: line for line in answer.body["checks"]}


def add_run(env, run_id, state, error=None, seconds=None):
    runs = RunFiles(env.files, run_id)
    stamp = now()
    runs.write("request", RunRequest(run_id=run_id, request="Draft a procedure", model=SONNET))
    if seconds:
        runs.write("usage", {"seconds": seconds - 2, "seconds_from_request": seconds})
    failure = {"code": "model_error", "message": error or "The model service did not answer.",
               "saved": "Nothing was saved.", "next_step": "Try again."}
    runs.save_status(RunStatus(run_id=run_id, request="Draft a procedure", state=state, model=SONNET, started=stamp,
                               updated=stamp, error=failure if state == "failed" else None))


def test_everything_working_is_ready_with_one_plain_line_each(env):
    add_run(env, f"run-{env.clock:%Y%m%d}-090000-aaaaaa", "ready", seconds=88)
    body, lines = check(env)
    assert body["ready"] is True and body["runs_today"] == 1 and body["runs_limit"] == 100
    assert body["checks"][0] == {"name": "AWS models", "state": "ok", "text": "In use. Opus 4.5, Haiku 4.5 and Sonnet 4.5 answer."}
    assert not any(name.startswith("Claude") for name in lines)  # only the models the modes use, in one line
    assert lines["The runtime"]["state"] == "ok" and lines["The runtime"]["text"].startswith("Reachable")
    assert lines["Search by meaning"] == {"name": "Search by meaning", "state": "ok", "text": "Working."}
    assert lines["The library"]["state"] == "ok" and "sections from" in lines["The library"]["text"]
    assert lines["Drafts today"] == {"name": "Drafts today", "state": "ok", "text": "1 of 100 started today."}
    assert lines["The last run"]["state"] == "ok" and "1 min 28 s after it was asked for" in lines["The last run"]["text"]
    for line in body["checks"]:
        assert line["state"] in ("ok", "warning", "failed") and line["text"].endswith(".")


def test_a_model_of_the_modes_at_its_daily_limit_means_not_ready_since_no_other_takes_over(env):
    remember_limit(env.files, S45, env.clock - timedelta(minutes=10))
    body, lines = check(env)
    assert lines["AWS models"] == {"name": "AWS models", "state": "failed", "text": (
        f"In use. Sonnet 4.5 reached its daily limit at {env.clock - timedelta(minutes=10):%H:%M} UTC.")}
    assert body["ready"] is False


def test_a_model_past_its_hold_that_answers_again_says_when_it_was_refused(env, monkeypatch):
    monkeypatch.setattr(limits, "recheck", lambda model_id: True)
    refused = env.clock - timedelta(hours=2)
    remember_limit(env.files, O45, refused)
    body, lines = check(env)
    assert lines["AWS models"]["state"] == "ok" and body["ready"] is True
    # two hours back is yesterday when the clock is before 02:00 UTC, and then the page names the day too
    when = f"{refused:%H:%M} UTC" if refused.date() == env.clock.date() else f"{refused:%H:%M} UTC on {refused.day} {refused:%B}"
    assert lines["AWS models"]["text"] == (f"In use. Opus 4.5, Haiku 4.5 and Sonnet 4.5 answer; Opus 4.5 was refused for "
                                           f"its daily limit at {when}.")


def test_a_model_of_the_modes_not_answering_means_not_ready(env):
    env.answering.discard(H45)
    body, lines = check(env)
    assert body["ready"] is False and lines["AWS models"] == {"name": "AWS models", "state": "failed",
                                                              "text": "In use. Haiku 4.5 is not answering."}
    env.answering.clear()
    preflight_routes._kept.clear()
    env.services.models.check_again()
    body, lines = check(env)
    assert body["ready"] is False and lines["AWS models"]["text"].count("is not answering") == 3


def test_models_the_modes_do_not_use_are_not_named(env):
    for model in (OPUS, SONNET):  # the 4.6 models: no mode uses them
        remember_limit(env.files, model)
    body, lines = check(env)
    assert body["ready"] is True and lines["AWS models"]["state"] == "ok" and "4.6" not in lines["AWS models"]["text"]


def test_models_are_tested_at_most_once_a_minute(env):
    check(env)
    tested = len(env.calls)
    check(env)
    assert tested == len(AWS_MODELS) and len(env.calls) == tested  # one tiny call per model, then none for a minute


def test_a_runtime_that_refuses_means_not_ready(env):
    env.services.start_run = Runtime(error=urllib.error.HTTPError("https://x", 403, "Forbidden", {}, None))
    body, lines = check(env)
    assert body["ready"] is False and lines["The runtime"]["state"] == "failed"
    assert lines["Search by meaning"]["state"] == "warning"


def test_a_slow_runtime_is_a_warning_and_the_answer_still_comes_quickly(env, monkeypatch):
    monkeypatch.setitem(preflight_routes.DEADLINES, "runtime", 0.3)
    env.services.start_run = Runtime(delay=2)
    began = time.monotonic()
    body, lines = check(env)
    assert time.monotonic() - began < 1.5
    assert lines["The runtime"]["state"] == "warning" and "did not answer within 0.3 seconds" in lines["The runtime"]["text"]
    assert body["ready"] is True


def test_a_runtime_that_timed_out_is_a_warning(env):
    env.services.start_run = Runtime(error=urllib.error.URLError("timed out"))
    body, lines = check(env)
    assert lines["The runtime"]["state"] == "warning" and body["ready"] is True


def test_search_by_meaning_not_working_is_a_warning(env):
    env.services.start_run = Runtime(access={"knowledge_base": "denied"})
    body, lines = check(env)
    assert lines["Search by meaning"]["state"] == "warning" and "by its words" in lines["Search by meaning"]["text"]
    assert body["ready"] is True


def test_the_runtime_is_asked_at_most_once_a_minute(env):
    check(env)
    check(env)
    assert env.services.start_run.asked == 1


def test_a_local_api_says_drafts_run_on_this_computer(env):
    env.services.start_run = lambda request: None
    body, lines = check(env)
    assert lines["The runtime"] == {"name": "The runtime", "state": "ok", "text": "Drafts run on this computer."}


def test_an_empty_library_means_not_ready(env, monkeypatch):
    monkeypatch.setattr(catalogue.Catalogue, "rows", lambda self, store, data: [])
    body, lines = check(env)
    assert body["ready"] is False and lines["The library"]["state"] == "failed"


def test_the_days_limit_reached_means_not_ready(env):
    env.services.runs_per_day = 2
    for n in range(2):
        add_run(env, f"run-{env.clock:%Y%m%d}-09000{n}-aaaaaa", "ready")
    add_run(env, "run-20200101-090000-aaaaaa", "ready")  # another day: not counted
    body, lines = check(env)
    assert body["runs_today"] == 2 and body["runs_limit"] == 2
    assert body["ready"] is False and lines["Drafts today"]["state"] == "failed"


def test_the_last_run_that_failed_is_a_warning_with_its_reason(env):
    add_run(env, "run-20261127-080000-aaaaaa", "ready")
    add_run(env, "run-20261127-090000-bbbbbb", "failed", error="Claude Sonnet 4.6 has reached this account's daily limit.")
    body, lines = check(env)
    assert lines["The last run"]["state"] == "warning"
    assert lines["The last run"]["text"].endswith("Claude Sonnet 4.6 has reached this account's daily limit.")
    assert body["ready"] is True


def test_drafts_being_written_are_counted(env):
    env.services.runs_at_once = 2
    add_run(env, "run-20261127-080000-aaaaaa", "writing")
    add_run(env, "run-20261127-090000-bbbbbb", "researching")
    body, lines = check(env)
    assert lines["Drafts being written"]["state"] == "warning"
    assert lines["The last run"]["text"] == "No draft has finished yet."


def test_a_check_that_breaks_is_a_line_not_an_error(env, monkeypatch):
    def broken(services):
        raise RuntimeError("the listing failed")

    monkeypatch.setattr(preflight_routes, "last_run_check", broken)
    body, lines = check(env)
    assert lines["The last run"] == {"name": "The last run", "state": "warning", "text": "The check could not be made."}
