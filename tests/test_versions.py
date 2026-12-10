"""A procedure's current version, its history, and archiving drafts. The board here is a made-up list and every
draft is synthetic."""
import json
import time

import pytest

from api import archive, changes, procedure_routes, run_index
from api.router import Request
from core.draft import Flag
from core.runs import RunFiles, RunRequest, RunStatus
from tests.conftest import make_draft
from tests.test_api import KEY, OPUS, Env
from tests.test_procedures import MADE_UP

ERROR = {"code": "model_error", "message": "x", "saved": "Nothing was saved.", "next_step": "Try again."}


@pytest.fixture
def env(tmp_path, monkeypatch):
    path = tmp_path / "procedures.json"
    path.write_text(json.dumps(MADE_UP))
    monkeypatch.setattr(procedure_routes, "LIST_FILE", path)
    return Env(tmp_path)


def stamp(day: int, hour: int = 9) -> str:
    return f"2026-11-{day:02d}T{hour:02d}:00:00+00:00"


def add(env, run_id, procedure_id=None, state="ready", day=20, finalized_day=None, flags=0, mode=None,
        title="Routine case review"):
    """A run started on `day` of November; a finalized one was finalized on `finalized_day` (else the same day)."""
    runs = RunFiles(env.files, run_id)
    runs.write("request", RunRequest(run_id=run_id, request="Draft a procedure", model=OPUS, procedure_id=procedure_id,
                                     mode=mode))
    if state in ("ready", "finalized"):
        draft = make_draft(run_id=run_id, title=title, flags=[
            Flag(flag_id=f"flag-{n}", type="open_question", text="Who signs?", raised_by="writer") for n in range(flags)])
        runs.write("draft", draft)
        if state == "finalized":
            runs.write("final", draft.model_copy(update={"state": "finalized"}))
    updated = stamp(finalized_day or day, 17) if state == "finalized" else stamp(day, 10)
    runs.write("status", RunStatus(run_id=run_id, request="Draft a procedure", state=state, model=OPUS, mode=mode,
                                   started=stamp(day), updated=updated, error=ERROR if state == "failed" else None))
    return runs


def get(env, path, **query):
    answer = env.api.handle(Request(method="GET", path=path, headers={"x-access-key": KEY}, query=query))
    assert answer.status == 200, answer.body
    return answer.body


def row(env, procedure_id):
    body = get(env, "/procedures")
    return next(p for d in body["divisions"] for p in d["procedures"] if p["procedure_id"] == procedure_id)


def ids(value):
    return value and value["run_id"]


def put_archive(env, run_id, archived=True):
    return env.call("PUT", f"/runs/{run_id}/archive", {"archived": archived})


# the choosing rule

def test_a_newer_draft_does_not_push_the_finalized_version_off_its_row(env):
    add(env, "run-a-final", "case-review", "finalized", day=20, finalized_day=21)
    add(env, "run-b-newer", "case-review", "ready", day=25, flags=3)
    shown = row(env, "case-review")
    assert ids(shown["current"]) == ids(shown["run"]) == "run-a-final"
    assert shown["current"]["finalized"] == "2026-11-21" and shown["current"]["state"] == "finalized"
    assert shown["draft"] == {"run_id": "run-b-newer", "state": "ready", "title": "Routine case review",
                              "open_flags": 3, "updated": stamp(25, 10), "finalized": None}


def test_a_draft_still_being_written_shows_beside_the_current_version(env):
    add(env, "run-a-final", "case-review", "finalized", day=20)
    add(env, "run-b-writing", "case-review", "writing", day=25)
    shown = row(env, "case-review")
    assert ids(shown["current"]) == "run-a-final" and shown["draft"]["state"] == "writing"


def test_the_newer_draft_takes_its_place_once_finalized(env):
    add(env, "run-a-final", "case-review", "finalized", day=20)
    add(env, "run-b-final", "case-review", "finalized", day=25, finalized_day=26)
    shown = row(env, "case-review")
    assert ids(shown["current"]) == "run-b-final" and shown["draft"] is None


def test_the_draft_finalized_last_is_current_even_when_it_was_started_first(env):
    add(env, "run-a-older", "case-review", "finalized", day=20, finalized_day=27)
    add(env, "run-b-newer", "case-review", "finalized", day=25, finalized_day=26)
    assert ids(row(env, "case-review")["current"]) == "run-a-older"


def test_a_failed_or_older_draft_is_not_shown_beside_the_current_version(env):
    add(env, "run-a-older", "case-review", "ready", day=18)
    add(env, "run-b-final", "case-review", "finalized", day=20)
    add(env, "run-c-failed", "case-review", "failed", day=25)
    shown = row(env, "case-review")
    assert ids(shown["current"]) == "run-b-final" and shown["draft"] is None


def test_with_no_finalized_draft_the_row_shows_the_newest_that_did_not_fail_as_before(env):
    add(env, "run-a-ready", "case-review", "ready", day=20)
    add(env, "run-b-failed", "case-review", "failed", day=25)
    shown = row(env, "case-review")
    assert shown["current"] is None and shown["draft"] is None and ids(shown["run"]) == "run-a-ready"
    add(env, "run-c-failed", "follow-up", "failed", day=25)
    assert row(env, "follow-up")["run"]["state"] == "failed"


def test_archived_drafts_are_left_out_of_the_board(env):
    add(env, "run-a-final", "case-review", "finalized", day=20)
    add(env, "run-b-test", "case-review", "ready", day=25)
    assert put_archive(env, "run-b-test").status == 200
    shown = row(env, "case-review")
    assert ids(shown["current"]) == "run-a-final" and shown["draft"] is None
    add(env, "run-c-only", "follow-up", "ready", day=25)
    put_archive(env, "run-c-only")
    alone = row(env, "follow-up")
    assert alone["run"] is None and alone["current"] is None and alone["draft"] is None


def test_the_choice_by_itself():
    def r(run_id, state, started, updated=None, archived=False):
        return {"run_id": run_id, "state": state, "started": started, "updated": updated or started, "archived": archived}
    assert procedure_routes.choose([]) == (None, None, None)
    final, newer = r("a", "finalized", "1", "2"), r("b", "researching", "3")
    assert procedure_routes.choose([newer, final]) == (final, newer, final)
    assert procedure_routes.choose([r("c", "queued", "0"), final]) == (final, None, final)  # started before it
    hidden = r("d", "finalized", "4", "5", archived=True)
    assert procedure_routes.choose([final, hidden]) == (final, None, final)
    assert procedure_routes.choose([r("e", "failed", "6"), r("f", "failed", "7")])[2]["run_id"] == "f"


def test_a_current_version_older_than_the_newest_runs_is_still_shown(env, monkeypatch):
    add(env, "run-20261120-090000-aaaaaa", "case-review", "finalized", day=20)
    assert ids(row(env, "case-review")["current"]) == "run-20261120-090000-aaaaaa"
    monkeypatch.setattr(procedure_routes, "KEPT", 2)
    procedure_routes._memory.by_files.clear()  # a new instance: it finds the run in cache/procedures.json
    add(env, "run-20261125-090000-bbbbbb", "case-review", "ready", day=25)
    add(env, "run-20261126-090000-cccccc", None, day=26)
    shown = row(env, "case-review")
    assert ids(shown["current"]) == "run-20261120-090000-aaaaaa"
    assert ids(shown["draft"]) == "run-20261125-090000-bbbbbb"
    assert env.files.read(procedure_routes.REMEMBERED_KEY)["current"] == {"case-review": "run-20261120-090000-aaaaaa"}


def test_an_older_draft_archived_and_brought_back_shows_again_and_one_that_is_gone_is_forgotten(env, monkeypatch):
    add(env, "run-20261120-090000-aaaaaa", "case-review", "ready", day=20)
    add(env, "run-20261121-090000-bbbbbb", "follow-up", "ready", day=21)
    row(env, "case-review")
    monkeypatch.setattr(procedure_routes, "KEPT", 2)
    add(env, "run-20261125-090000-cccccc", None, day=25)
    add(env, "run-20261126-090000-dddddd", None, day=26)
    put_archive(env, "run-20261120-090000-aaaaaa")
    assert row(env, "case-review")["run"] is None
    put_archive(env, "run-20261120-090000-aaaaaa", False)
    assert ids(row(env, "case-review")["run"]) == "run-20261120-090000-aaaaaa"
    for path in (env.files.root / "runs" / "run-20261121-090000-bbbbbb").iterdir():
        path.unlink()
    assert row(env, "follow-up")["run"] is None
    assert "follow-up" not in env.files.read(procedure_routes.REMEMBERED_KEY)["latest"]


# history

def test_history_lists_every_draft_of_a_procedure_newest_first_with_what_staff_need(env, monkeypatch):
    add(env, "run-20261118-090000-aaaaaa", "case-review", "ready", day=18, mode="balanced")
    add(env, "run-20261119-090000-bbbbbb", "case-review", "failed", day=19, mode="professional")
    add(env, "run-20261120-090000-cccccc", "case-review", "finalized", day=20, finalized_day=21, mode="expert")
    add(env, "run-20261121-090000-dddddd", None, "ready", day=21)  # an own request
    add(env, "run-20261122-090000-eeeeee", "follow-up", "ready", day=22)
    add(env, "run-20261125-090000-ffffff", "case-review", "ready", day=25, flags=2, mode="professional")
    put_archive(env, "run-20261118-090000-aaaaaa")
    monkeypatch.setattr(procedure_routes, "KEPT", 2)  # the older drafts have left the newest runs
    body = get(env, "/procedures/case-review/history")
    assert body["procedure_id"] == "case-review" and body["name"] == "Routine case review"
    drafts = body["drafts"]
    assert [d["run_id"] for d in drafts] == ["run-20261125-090000-ffffff", "run-20261120-090000-cccccc",
                                             "run-20261119-090000-bbbbbb", "run-20261118-090000-aaaaaa"]
    assert drafts[0] == {"run_id": "run-20261125-090000-ffffff", "title": "Routine case review", "state": "ready",
                         "open_flags": 2, "mode": "professional", "started": stamp(25), "updated": stamp(25, 10),
                         "finalized": None, "archived": False, "current": False}
    assert drafts[1]["current"] and drafts[1]["finalized"] == "2026-11-21" and drafts[1]["mode"] == "expert"
    assert drafts[2]["state"] == "failed" and drafts[2]["title"] is None
    assert drafts[3]["archived"] and drafts[3]["mode"] == "balanced" and not drafts[3]["current"]


def test_history_reads_each_runs_request_once_and_remembers_it_for_new_instances(env, monkeypatch):
    for day in range(10, 20):
        add(env, f"run-202611{day}-090000-aaaaaa", "case-review" if day % 2 else None, day=day)
    monkeypatch.setattr(procedure_routes, "KEPT", 3)
    read = []

    class Counted(RunFiles):
        def read(self, name):
            if name == "request":
                read.append(self.run_id)
            return super().read(name)

    monkeypatch.setattr(procedure_routes, "RunFiles", Counted)
    assert len(get(env, "/procedures/case-review/history")["drafts"]) == 5
    assert sorted(read) == [f"run-202611{day}-090000-aaaaaa" for day in range(10, 17)]  # the 7 older runs
    read.clear()
    procedure_routes._owners_memory.by_files.clear()  # a new instance
    assert len(get(env, "/procedures/case-review/history")["drafts"]) == 5
    assert read == []


def test_history_of_a_procedure_not_on_the_list_is_refused(env):
    for name in ("not-on-the-list", "..", "Case-Review"):
        answer = env.call("GET", f"/procedures/{name}/history")
        assert answer.status == 404 and answer.body["message"] == procedure_routes.UNKNOWN


def test_history_of_a_procedure_never_drafted_is_empty(env):
    assert get(env, "/procedures/follow-up/history")["drafts"] == []


# archiving

def test_archiving_hides_a_draft_from_the_lists_keeps_every_file_and_can_be_undone(env):
    runs = add(env, "run-a-test", "case-review", "ready", day=25)
    add(env, "run-b-own", None, "ready", day=26)
    before = sorted(runs.files.keys())
    get(env, "/runs")  # warm: the row is kept until the run's files change
    answer = put_archive(env, "run-a-test")
    assert answer.status == 200 and answer.body == {"run_id": "run-a-test", "archived": True}
    assert [r["run_id"] for r in get(env, "/runs")] == ["run-b-own"]
    everything = get(env, "/runs", archived="1")
    assert [(r["run_id"], r["archived"]) for r in everything] == [("run-b-own", False), ("run-a-test", True)]
    assert sorted(runs.files.keys()) == sorted([*before, "archived.json"])  # nothing deleted
    assert env.call("GET", "/runs/run-a-test").status == 200
    assert put_archive(env, "run-a-test", False).body == {"run_id": "run-a-test", "archived": False}
    assert [r["run_id"] for r in get(env, "/runs")] == ["run-b-own", "run-a-test"]
    saved = runs.read("archived")
    assert saved["archived"] is False and [c["archived"] for c in saved["changes"]] == [True, False]


def test_asking_for_what_already_is_changes_nothing(env):
    runs = add(env, "run-a", None, "ready")
    assert put_archive(env, "run-a", False).body == {"run_id": "run-a", "archived": False}
    assert runs.read("archived") is None
    put_archive(env, "run-a")
    put_archive(env, "run-a")
    assert len(runs.read("archived")["changes"]) == 1


def test_a_draft_still_being_written_cannot_be_archived(env):
    runs = add(env, "run-a", "case-review", "writing")
    answer = put_archive(env, "run-a")
    assert answer.status == 409 and answer.body["message"] == archive.STILL_WRITING
    assert runs.read("archived") is None


def test_a_current_version_cannot_be_archived_until_a_newer_one_is_finalized(env):
    add(env, "run-a-final", "case-review", "finalized", day=20)
    answer = put_archive(env, "run-a-final")
    assert answer.status == 409
    assert answer.body["message"] == archive.CURRENT.format(name="Routine case review")
    assert "current version of Routine case review" in answer.body["message"]
    add(env, "run-b-final", "case-review", "finalized", day=25)
    assert put_archive(env, "run-b-final").status == 409
    assert put_archive(env, "run-a-final").status == 200
    shown = row(env, "case-review")
    assert ids(shown["current"]) == "run-b-final"


def test_a_current_version_finalized_by_mistake_can_be_withdrawn_when_the_request_says_so(env):
    add(env, "run-a-final", "case-review", "finalized", day=20)
    add(env, "run-b-final", "case-review", "finalized", day=25)
    plain = env.call("PUT", "/runs/run-b-final/archive", {"archived": True, "withdraw_current": "yes"})
    assert plain.status == 409  # only the plain word true withdraws it
    assert env.call("PUT", "/runs/run-b-final/archive", {"archived": True, "withdraw_current": True}).status == 200
    assert ids(row(env, "case-review")["current"]) == "run-a-final"  # the version before it is current again


def test_a_failed_draft_and_a_finalized_own_request_can_be_archived(env):
    add(env, "run-a-failed", "case-review", "failed")
    add(env, "run-b-own", None, "finalized")
    assert put_archive(env, "run-a-failed").status == 200
    assert put_archive(env, "run-b-own").status == 200


def test_a_draft_finalized_after_it_was_archived_counts_as_not_archived(env):
    runs = add(env, "run-a", "case-review", "ready", day=20)
    put_archive(env, "run-a")
    assert get(env, "/runs") == []
    status = runs.status()
    runs.write("status", status.model_copy(update={"state": "finalized", "updated": "2099-01-01T00:00:00+00:00"}))
    changes.mark(env.files)  # as the finalize route does once it has answered
    assert [r["archived"] for r in get(env, "/runs")] == [False]
    assert ids(row(env, "case-review")["current"]) == "run-a"


@pytest.mark.parametrize("body", [{}, {"archived": "yes"}, {"archived": 1}, {"archived": None}])
def test_archive_asks_for_true_or_false(env, body):
    add(env, "run-a", None, "ready")
    answer = env.call("PUT", "/runs/run-a/archive", body)
    assert answer.status == 400 and answer.body["message"] == archive.BAD_BODY


def test_archiving_an_unknown_draft_is_not_found(env):
    assert put_archive(env, "run-nothing").status == 404
    assert put_archive(env, "..").status == 404


def test_each_row_of_the_run_list_names_its_mode_procedure_and_whether_archived(env):
    add(env, "run-a", "case-review", "ready", day=20, mode="expert")
    add(env, "run-b", None, "ready", day=21)
    rows = {r["run_id"]: r for r in get(env, "/runs")}
    assert (rows["run-a"]["mode"], rows["run-a"]["procedure_id"], rows["run-a"]["archived"]) == ("expert", "case-review", False)
    assert (rows["run-b"]["mode"], rows["run-b"]["procedure_id"], rows["run-b"]["archived"]) == (None, None, False)


def test_a_run_list_holds_the_newest_runs_the_index_keeps(env, monkeypatch):
    for day in range(10, 16):
        add(env, f"run-202611{day}-090000-aaaaaa", None, day=day)
    monkeypatch.setattr(run_index, "KEPT", 4)
    assert [r["run_id"][10:12] for r in get(env, "/runs")] == ["15", "14", "13", "12"]


def test_a_broken_archive_file_archives_nothing(env):
    runs = add(env, "run-a", None, "ready")
    (env.files.root / "runs" / "run-a" / "archived.json").write_text("{not json")
    assert [r["archived"] for r in get(env, "/runs")] == [False]
    runs.write("archived", {"archived": "maybe"})
    assert [r["archived"] for r in get(env, "/runs")] == [False]


# speed

def test_a_warm_board_list_and_history_answer_quickly_with_many_runs(env):
    for n in range(120):
        procedure = ["case-review", "follow-up", None][n % 3]
        state = "finalized" if n % 10 == 0 else "ready"
        add(env, f"run-202611{10 + n // 10:02d}-{n:06d}-aaaaaa", procedure, state, day=10 + n // 10)
    get(env, "/procedures"), get(env, "/runs"), get(env, "/procedures/case-review/history")
    for path in ("/procedures", "/runs", "/procedures/case-review/history"):
        began = time.perf_counter()
        for _ in range(3):
            get(env, path)
        assert (time.perf_counter() - began) / 3 < 0.3, path
