"""How a model refused for the daily token limit is remembered: from the time of its latest refusal, held for an
hour, then asked again with one cheap call. Every model call here is a fake."""
import threading
from datetime import datetime, timedelta, timezone

import pytest

from api import limits
from core import limits as shared
from core.runs import RunFiles, RunStatus
from tests.test_api import HAIKU, OPUS, SONNET, Env

EVENING = datetime(2026, 11, 27, 23, 50, tzinfo=timezone.utc)


class Asked:
    def __init__(self, answer):
        self.answer, self.models = answer, []
        self.lock = threading.Lock()

    def __call__(self, model_id):
        with self.lock:
            self.models.append(model_id)
        return self.answer(model_id) if callable(self.answer) else self.answer


@pytest.fixture
def env(tmp_path, monkeypatch):
    env = Env(tmp_path)
    monkeypatch.setattr(limits, "recheck", Asked(None))
    monkeypatch.setattr(limits, "_unsure", {})
    return env


def offered(env):
    return [m["model_id"] for m in env.call("GET", "/models").body]


def test_a_refusal_holds_the_model_for_an_hour_across_midnight_not_until_it(env):
    shared.remember_limit(env.files, SONNET, EVENING)
    for minutes, held in ((0, True), (20, True), (59, True), (61, False)):
        assert (SONNET in shared.limited_now(env.files, EVENING + timedelta(minutes=minutes))) is held, minutes
    env.clock = EVENING + timedelta(minutes=20)  # 00:10 the next day: a new UTC day changes nothing
    assert SONNET not in offered(env) and offered(env)


def test_the_latest_refusal_counts_and_an_older_one_never_replaces_it(env):
    shared.remember_limit(env.files, SONNET, EVENING)
    shared.remember_limit(env.files, SONNET, EVENING - timedelta(hours=3))
    assert shared.record(env.files, SONNET)["refused"] == EVENING.isoformat()
    shared.remember_limit(env.files, SONNET, (EVENING + timedelta(minutes=5)).isoformat())
    assert shared.record(env.files, SONNET)["refused"] == (EVENING + timedelta(minutes=5)).isoformat()


def test_after_the_hold_one_cheap_call_decides_and_what_it_found_is_kept(env, monkeypatch):
    shared.remember_limit(env.files, SONNET, EVENING)
    shared.remember_limit(env.files, OPUS, EVENING)
    later = EVENING + timedelta(minutes=70)
    asked = Asked(lambda model_id: model_id == SONNET)  # Sonnet answers; Opus is refused for the day again
    monkeypatch.setattr(limits, "recheck", asked)
    found = limits.limited_now(env.files, later, limits.recheck)
    assert found == {OPUS: later} and sorted(asked.models) == sorted([SONNET, OPUS])
    assert shared.record(env.files, SONNET)["answered"] == later.isoformat()
    assert shared.record(env.files, OPUS)["refused"] == later.isoformat()  # the hold starts over
    assert limits.limited_now(env.files, later + timedelta(minutes=5), limits.recheck) == {OPUS: later}
    assert sorted(asked.models) == sorted([SONNET, OPUS])  # nothing asked again: another instance reads the same


def test_a_cheap_call_that_cannot_tell_offers_the_model_and_is_not_made_again_at_once(env, monkeypatch):
    shared.remember_limit(env.files, SONNET, EVENING)
    asked = Asked(None)
    monkeypatch.setattr(limits, "recheck", asked)
    env.clock = EVENING + timedelta(hours=2)
    assert SONNET in offered(env) and SONNET in offered(env)
    assert asked.models == [SONNET]


def test_the_cheap_call_asks_for_as_much_room_as_a_run_and_reads_the_refusal():
    sent = []

    class Client:
        def __init__(self, error=None):
            self.error = error

        def converse(self, **kwargs):
            sent.append(kwargs)
            if self.error:
                raise self.error
            return {"output": {"message": {"content": [{"text": "ready"}]}}}

    assert limits.bedrock_recheck(Client())(SONNET) is True
    assert sent[0]["modelId"] == SONNET and sent[0]["inferenceConfig"] == {"maxTokens": 32000}
    daily = RuntimeError("ThrottlingException: Too many tokens per day, please wait before trying again.")
    assert limits.bedrock_recheck(Client(daily))(SONNET) is False
    assert limits.bedrock_recheck(Client(TimeoutError("read timed out")))(SONNET) is None


def test_a_slow_cheap_call_does_not_hold_up_the_answer(env, monkeypatch):
    import time
    shared.remember_limit(env.files, SONNET, EVENING)
    monkeypatch.setattr(limits, "CHECK_SECONDS", 0.2)
    monkeypatch.setattr(limits, "recheck", lambda model_id: time.sleep(1) or False)
    began = time.monotonic()
    assert limits.limited_now(env.files, EVENING + timedelta(hours=2), limits.recheck) == {}
    assert time.monotonic() - began < 0.6


def test_a_run_refused_for_the_day_is_remembered_at_the_time_it_was_refused(env):
    runs = RunFiles(env.files, "run-limit-1")
    stamp = (EVENING - timedelta(minutes=3)).isoformat(timespec="seconds")
    status = RunStatus(run_id="run-limit-1", request="Draft it", state="failed", model=SONNET, started=stamp,
                       updated=stamp, error={"code": "model_limit", "message": "x", "saved": "Nothing was saved.",
                                             "next_step": "Try again."})
    runs.write("status", status)  # as the agent left it, without a new update time
    env.clock = EVENING
    for _ in range(3):  # the page polls the failed run
        env.call("GET", "/runs/run-limit-1")
    assert shared.record(env.files, SONNET)["refused"] == stamp


def test_the_runtime_starts_past_a_held_model_only(env):
    shared.remember_limit(env.files, SONNET, EVENING)
    shared.remember_limit(env.files, OPUS, EVENING - timedelta(hours=2))
    assert shared.limited_now(env.files, EVENING + timedelta(minutes=10)) == {SONNET}


def test_records_from_before_carry_no_time_and_are_not_read(env):
    env.files.write("model-limits/2026-11-28/us.anthropic.claude-sonnet-4-6.json",
                    {"model_id": SONNET, "day": "2026-11-28"})
    assert shared.records(env.files) == {} and SONNET in offered(env)


def test_when_every_model_is_held_all_are_offered_so_a_run_can_still_try(env):
    for model in (OPUS, SONNET, HAIKU):
        shared.remember_limit(env.files, model)
    assert set(offered(env)) == {OPUS, SONNET, HAIKU}
