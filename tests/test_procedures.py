"""The procedures board and the procedure kept on a run. The board here is a made-up list; only the last tests
read the packaged list, and only its shape. All data is synthetic."""
import json
import threading
import time

import pytest

from api import procedure_routes
from core.runs import RunFiles, RunRequest, RunStatus, now
from tests.conftest import make_draft
from tests.test_api import OPUS, Env

MADE_UP = {"divisions": [
    {"name": "Case reviews", "procedures": [
        {"procedure_id": "case-review", "name": "Routine case review", "described_in": "division draft",
         "request": "Draft a procedure for routine case reviews"},
        {"procedure_id": "closed-case-calls", "name": "Calls after a case closes", "described_in": "division draft",
         "request": "Draft a procedure for calls to people whose cases have closed"}]},
    {"name": "Office-wide", "procedures": [
        {"procedure_id": "follow-up", "name": "Follow-up reviews", "described_in": "director's outline",
         "request": "Draft a procedure for follow-up reviews"}]},
]}


@pytest.fixture
def env(tmp_path, monkeypatch):
    path = tmp_path / "procedures.json"
    path.write_text(json.dumps(MADE_UP))
    monkeypatch.setattr(procedure_routes, "LIST_FILE", path)
    return Env(tmp_path)


def add_run(env, run_id, procedure_id=None, state="ready", flags=0, title="Routine case review"):
    runs = RunFiles(env.files, run_id)
    stamp = now()
    runs.write("request", RunRequest(run_id=run_id, request="Draft a procedure", model=OPUS, procedure_id=procedure_id))
    if state in ("ready", "finalized"):
        from core.draft import Flag
        draft = make_draft(run_id=run_id, title=title,
                           flags=[Flag(flag_id=f"flag-{n}", type="open_question", text="Who signs?", raised_by="writer")
                                  for n in range(flags)])
        runs.write("draft", draft)
        if state == "finalized":
            runs.write("final", draft.model_copy(update={"state": "finalized"}))
    error = {"code": "model_error", "message": "x", "saved": "Nothing was saved.", "next_step": "Try again."}
    runs.save_status(RunStatus(run_id=run_id, request="Draft a procedure", state=state, model=OPUS, started=stamp,
                               updated=stamp, error=error if state == "failed" else None))
    return runs


def board(env):
    answer = env.call("GET", "/procedures")
    assert answer.status == 200
    return {p["procedure_id"]: p for d in answer.body["divisions"] for p in d["procedures"]}, answer.body


def test_the_board_lists_every_procedure_by_division_with_no_run_yet(env):
    procedures, body = board(env)
    assert [d["name"] for d in body["divisions"]] == ["Case reviews", "Office-wide"]
    assert body["divisions"][1]["procedures"] == [{
        "procedure_id": "follow-up", "name": "Follow-up reviews", "request": "Draft a procedure for follow-up reviews",
        "described_in": "director's outline", "run": None, "current": None, "draft": None}]
    assert all(p["run"] is None for p in procedures.values())


def test_a_run_started_for_a_procedure_keeps_its_id(env):
    answer = env.call("POST", "/runs", {"request": "Draft a procedure for routine case reviews",
                                        "procedure_id": "case-review"})
    assert answer.status == 200
    run_id = answer.body["run_id"]
    assert env.started[0].procedure_id == "case-review"
    assert RunFiles(env.files, run_id).read("request")["procedure_id"] == "case-review"
    assert board(env)[0]["case-review"]["run"]["run_id"] == run_id
    assert board(env)[0]["case-review"]["run"]["state"] == "queued"


def test_a_run_without_a_procedure_keeps_none(env):
    answer = env.call("POST", "/runs", {"request": "Draft a procedure for something else"})
    assert answer.status == 200 and env.started[0].procedure_id is None
    assert all(p["run"] is None for p in board(env)[0].values())


@pytest.mark.parametrize("bad", ["not-on-the-list", "../case-review", "Case-Review", 7, ["case-review"]])
def test_an_unknown_procedure_is_refused_in_plain_words_and_nothing_starts(env, bad):
    answer = env.call("POST", "/runs", {"request": "Draft a procedure", "procedure_id": bad})
    assert answer.status == 400 and answer.body["message"] == procedure_routes.UNKNOWN
    assert env.started == [] and not list(env.files.keys("runs"))


def test_the_board_shows_each_procedures_latest_run(env):
    add_run(env, "run-20261127-090000-aaaaaa", "case-review", flags=2, title="Old case review")
    add_run(env, "run-20261127-100000-bbbbbb", "case-review", flags=3, title="Routine case review")
    add_run(env, "run-20261127-110000-cccccc", None)  # a run for no procedure is never shown
    add_run(env, "run-20261127-120000-dddddd", "follow-up", state="finalized", flags=1)
    procedures, _ = board(env)
    assert procedures["case-review"]["run"] == {
        "run_id": "run-20261127-100000-bbbbbb", "state": "ready", "title": "Routine case review", "open_flags": 3,
        "updated": procedures["case-review"]["run"]["updated"], "finalized": None}
    follow = procedures["follow-up"]["run"]
    assert follow["state"] == "finalized" and follow["finalized"] == follow["updated"][:10]
    assert procedures["closed-case-calls"]["run"] is None


def test_a_failed_run_never_hides_an_earlier_draft_but_a_run_in_progress_does(env):
    add_run(env, "run-20261127-090000-aaaaaa", "case-review")
    add_run(env, "run-20261127-100000-bbbbbb", "case-review", state="failed")
    assert board(env)[0]["case-review"]["run"]["run_id"] == "run-20261127-090000-aaaaaa"
    add_run(env, "run-20261127-110000-cccccc", "case-review", state="writing")
    assert board(env)[0]["case-review"]["run"]["state"] == "writing"
    add_run(env, "run-20261127-080000-eeeeee", "follow-up", state="failed")
    assert board(env)[0]["follow-up"]["run"]["state"] == "failed"  # every run of it failed: the newest is shown


def test_a_warm_board_reads_no_finished_run_again(env, monkeypatch):
    add_run(env, "run-20261127-090000-aaaaaa", "case-review")
    add_run(env, "run-20261127-100000-bbbbbb", None)
    add_run(env, "run-20261127-110000-cccccc", "follow-up", state="writing")
    made = []
    real = procedure_routes._row
    monkeypatch.setattr(procedure_routes, "_row", lambda services, run_id: made.append(run_id) or real(services, run_id))
    first = board(env)[1]
    assert sorted(made) == ["run-20261127-090000-aaaaaa", "run-20261127-100000-bbbbbb", "run-20261127-110000-cccccc"]
    made.clear()
    assert board(env)[1] == first
    assert made == ["run-20261127-110000-cccccc"]  # only the run in progress: it can stall with time alone


def test_a_finished_run_is_read_again_when_staff_change_it(env):
    runs = add_run(env, "run-20261127-090000-aaaaaa", "case-review", flags=2)
    assert board(env)[0]["case-review"]["run"]["open_flags"] == 2
    time.sleep(0.01)
    draft = make_draft(run_id="run-20261127-090000-aaaaaa", title="Routine case review")
    runs.write("edited", draft)
    assert board(env)[0]["case-review"]["run"]["open_flags"] == 0


def test_a_procedure_whose_run_left_the_newest_runs_still_shows_it(env, monkeypatch):
    add_run(env, "run-20261127-090000-aaaaaa", "case-review", flags=1)
    assert board(env)[0]["case-review"]["run"]["run_id"] == "run-20261127-090000-aaaaaa"
    monkeypatch.setattr(procedure_routes, "KEPT", 2)
    procedure_routes._memory.by_files.clear()  # a new instance: it finds the run in cache/procedures.json
    add_run(env, "run-20261127-100000-bbbbbb", None)
    add_run(env, "run-20261127-110000-cccccc", None)
    shown = board(env)[0]["case-review"]["run"]
    assert shown["run_id"] == "run-20261127-090000-aaaaaa" and shown["open_flags"] == 1


def test_two_instances_remember_different_procedures_without_losing_either(env):
    add_run(env, "run-20261127-090000-aaaaaa", "case-review")
    procedure_routes._remember(env.services, {"case-review": "run-20261127-090000-aaaaaa"})
    procedure_routes._remember(env.services, {"follow-up": "run-20261127-100000-bbbbbb"})
    assert env.files.read(procedure_routes.REMEMBERED_KEY)["latest"] == {
        "case-review": "run-20261127-090000-aaaaaa", "follow-up": "run-20261127-100000-bbbbbb"}


def test_a_warm_board_answers_quickly(env):
    for n in range(30):
        add_run(env, f"run-20261127-1000{n:02d}-aaaaaa", ["case-review", "follow-up", None][n % 3])
    board(env)
    began = time.perf_counter()
    for _ in range(5):
        board(env)
    assert (time.perf_counter() - began) / 5 < 0.15


def test_the_board_is_safe_to_ask_for_at_the_same_time(env):
    add_run(env, "run-20261127-090000-aaaaaa", "case-review")
    answers, errors = [], []

    def ask():
        try:
            answers.append(board(env)[0]["case-review"]["run"]["run_id"])
        except Exception as error:  # pragma: no cover - reported below
            errors.append(error)

    threads = [threading.Thread(target=ask) for _ in range(6)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert not errors and answers == ["run-20261127-090000-aaaaaa"] * 6


# The packaged list: its shape only.

def test_the_packaged_list_names_procedures_each_with_a_one_line_request():
    # The public copy ships a short sample list (the agency's own list of procedures stays private).
    data = json.loads(procedure_routes.Path(procedure_routes.__file__).with_name("procedures.json").read_text())
    items = [item for division in data["divisions"] for item in division["procedures"]]
    assert items and len({item["procedure_id"] for item in items}) == len(items)
    assert {item["described_in"] for item in items} <= {"division draft", "director's outline"}
    for item in items:
        assert set(item) == {"procedure_id", "name", "described_in", "request"}
        assert procedure_routes.PROCEDURE_ID.match(item["procedure_id"])
        assert item["request"].startswith("Draft a procedure for ") and len(item["request"]) <= 140
        assert "." not in item["request"].rstrip(".") and "\n" not in item["request"]


def test_the_entrypoint_passes_the_procedure_on_to_the_run(tmp_path):
    from agents import entrypoint
    seen = []
    env = {"TB_DATA": str(tmp_path / "data")}
    payload = {"run_id": "run-proc-1", "request": "Draft a procedure for routine case reviews", "model": "m",
               "procedure_id": "case-review"}
    entrypoint._started.discard("run-proc-1")
    assert entrypoint.start(payload, env=env, target=lambda request, settings: seen.append(request))["started"]
    for _ in range(50):
        if seen:
            break
        time.sleep(0.02)
    assert seen[0].procedure_id == "case-review"
