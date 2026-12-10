"""Run the two sample requests through the deployed API, save each run, and score saved runs.

    AWS_PROFILE=tracebright .venv/bin/python -m eval.run_samples start run1 run2 --times 3 [--model ID] [--parallel 2]
    AWS_PROFILE=tracebright .venv/bin/python -m eval.run_samples score [FOLDER ...] [--write eval/RESULTS.md]
    ... start run1 --setup lead=opus-4-5,researcher=haiku-4-5,writer=opus-4-5,sections=8 --label quality-a
        (one draft with its own models by role and fan-out; score then prints a row a draft and a line a label)

`start` reads the API address from infra/.build/deployed.json and the key from infra/.build/access-key.txt,
starts each run with POST /runs (Run 1 hides the case-review MDRS draft), waits until it is ready or failed,
and copies its files from the data bucket to eval/runs-cloud/<sample>-<run id>/ (git-ignored: drafts can hold
MDRS text). `score` checks each saved run against eval/answer_keys.json: authorities included, main flags
raised, every verified citation checked again by code against the library, time, tokens and estimated cost.
"""
import argparse
import json
import re
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
KEYS = Path(__file__).with_name("answer_keys.json")
RUNS = Path(__file__).with_name("runs-cloud")
BUILD = ROOT / "infra" / ".build"
LIBRARIES = [ROOT / "build" / "library", ROOT / "build" / "private"]
POLL_SECONDS = 1  # as the page polls
GIVE_UP_SECONDS = 30 * 60

def load_keys() -> dict:
    return json.loads(KEYS.read_text(encoding="utf-8"))


# ---- Starting runs ----------------------------------------------------------------------------
def _api() -> tuple[str, str]:
    deployed = json.loads((BUILD / "deployed.json").read_text())
    return deployed["function_url"].rstrip("/"), (BUILD / "access-key.txt").read_text().strip()


def call(method: str, path: str, body: dict | None = None) -> dict:
    url, key = _api()
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(url + path, data=data, method=method,
                                     headers={"x-access-key": key, "content-type": "application/json"})
    with urllib.request.urlopen(request, timeout=90) as answer:
        return json.loads(answer.read() or b"null")


def download(run_id: str, folder: Path) -> None:
    import boto3
    bucket = json.loads((BUILD / "deployed.json").read_text())["bucket"]
    s3 = boto3.Session().client("s3")
    prefix = f"runs/{run_id}/"
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=prefix):
        for item in page.get("Contents", []):
            target = folder / item["Key"][len(prefix):]
            target.parent.mkdir(parents=True, exist_ok=True)
            s3.download_file(bucket, item["Key"], str(target))


SHORT_SETUP = {"sections": "researcher_sections", "parts": "researcher_parts"}  # short names on the command line


def model_id(name: str) -> str:
    """A model id from a short name: "opus-4-5", "sonnet-4-5", "haiku-4-5". A full id is left as it is."""
    from core.settings import MODELS
    if any(m.model_id == name for m in MODELS):
        return name
    found = [m.model_id for m in MODELS if f"claude-{name}" in m.model_id]
    if len(found) != 1:
        raise SystemExit(f"'{name}' is not one model. Use a short name such as opus-4-5, sonnet-4-5 or haiku-4-5, or a full id.")
    return found[0]


def parse_setup(text: str | None) -> dict | None:
    """A draft's setup from the command line: "lead=opus-4-5,researcher=haiku-4-5,writer=opus-4-5,sections=8".
    Parts: lead, researcher, writer (models, short names allowed), sections (researcher_sections), parts
    (researcher_parts), writers."""
    if not text:
        return None
    setup = {}
    for item in text.split(","):
        name, _, value = item.strip().partition("=")
        name = SHORT_SETUP.get(name, name)
        if name in ("lead", "researcher", "writer", "editor_model"):
            setup[name] = model_id(value)
        elif name in ("researcher_sections", "researcher_parts", "writers", "writers_first") and value.isdigit():
            setup[name] = int(value)
        elif name in ("lead_effort", "researcher_effort", "writer_effort", "editor_effort") and value in ("low", "medium", "high"):
            setup[name] = value
        elif name in ("editor", "scope_check", "one_home", "said_once", "budgets", "outline", "claim_check") \
                and value in ("on", "off", "true", "false"):
            setup[name] = value in ("on", "true")
        else:
            raise SystemExit(f"'{item}' is not a part of a setup. Use lead=, researcher=, writer=, sections=, parts=, "
                             "writers=, writers_first=, editor_model=, lead_effort=, researcher_effort=, writer_effort=, "
                             "editor_effort= (low, medium or high), or a step (editor, scope_check, one_home, said_once, "
                             "budgets, outline, claim_check) = on or off.")
    return setup


def run_once(sample: str, model: str | None, notes: str | None = None, setup: dict | None = None,
             label: str | None = None, mode: str | None = None) -> Path:
    """Start one run and watch it as the page does: the status once a second, the draft when a section is
    ready. Times are seconds from sending the request, on this computer's clock. `setup` is the draft's own
    models by role and fan-out; `label` names the combination being tried, and both are saved with the run."""
    if sample in load_keys()["runs"]:
        key = load_keys()["runs"][sample]
        body = {"request": key["request"], "hide": key["hide"]}
    else:  # a procedure from the board, by its id: its own request, nothing hidden, no answer key to grade against
        listed = [p for division in call("GET", "/procedures")["divisions"] for p in division["procedures"]]
        chosen = next((p for p in listed if p["procedure_id"] == sample), None)
        if chosen is None:
            raise SystemExit(f"'{sample}' is not run1, run2 or a procedure on the board: " + ", ".join(p["procedure_id"] for p in listed))
        body = {"request": chosen["request"], "procedure_id": sample}
    if model:
        body["model"] = model_id(model)
    if setup:
        body["setup"] = setup
    if mode:  # professional or expert: the app picks the models, through OpenRouter unless AWS models are switched on
        body["mode"] = mode
    if notes:
        body["notes"] = notes
    began = time.time()
    run_id = call("POST", "/runs", body)["run_id"]
    seen = {"post_answered": round(time.time() - began, 2), "first_status": None, "first_activity": None,
            "first_work": None, "first_section": None, "first_section_shown": None, "sections": {}, "states": {}}
    print(f"{time.strftime('%H:%M:%S')} {sample} started {run_id} (answered in {seen['post_answered']} s)", flush=True)
    state = "queued"
    while time.time() - began < GIVE_UP_SECONDS:
        try:
            status = call("GET", f"/runs/{run_id}?part=status")["status"]
        except (urllib.error.URLError, TimeoutError) as error:
            print(f"  {run_id}: poll failed ({error}); trying again", flush=True)
            time.sleep(POLL_SECONDS)
            continue
        at = round(time.time() - began, 2)
        state = status["state"]
        seen["states"].setdefault(state, at)
        if state != "queued" and seen["first_status"] is None:
            seen["first_status"] = at
        activity = status.get("activity") or []
        if activity and seen["first_activity"] is None:
            seen["first_activity"] = at
        if seen["first_work"] is None and any(a["kind"] in ("search", "read", "finding") for a in activity):
            seen["first_work"] = at
        for number in status.get("sections_ready") or []:
            seen["sections"].setdefault(str(number), at)
        if seen["sections"] and seen["first_section"] is None:
            seen["first_section"] = at
            try:  # what the page would now fetch: the draft so far
                draft = call("GET", f"/runs/{run_id}")["draft"]
                if draft and draft.get("sections"):
                    seen["first_section_shown"] = round(time.time() - began, 2)
            except (urllib.error.URLError, TimeoutError):
                pass
        if state in ("ready", "failed"):
            break
        time.sleep(POLL_SECONDS)
    wall = round(time.time() - began, 1)
    folder = RUNS / f"{sample}-{run_id}"
    download(run_id, folder)
    (folder / "wall.json").write_text(json.dumps({"seconds_from_request_to_done": wall, "state": state, "label": label,
                                                  "setup": setup, **seen}))
    print(f"{time.strftime('%H:%M:%S')} {sample} {run_id} {state} after {wall:.0f} s; first activity "
          f"{seen['first_activity']} s, first work {seen['first_work']} s, first section {seen['first_section']} s",
          flush=True)
    return folder


# ---- Scoring ----------------------------------------------------------------------------------
def _read(folder: Path, name: str):
    path = folder / f"{name}.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def draft_text(draft: dict) -> tuple[str, str]:
    """(all text of the draft, the text of its flags and section 12)."""
    parts, flag_parts = [draft.get("title", "")], []
    for section in draft["sections"]:
        for block in section["blocks"]:
            parts.append(block["text"])
            parts += [c["label"] for c in block.get("citations", [])]
            if section["number"] == 12:
                flag_parts.append(block["text"])
    flag_parts += [flag["text"] for flag in draft.get("flags", [])]
    return "\n".join(parts + flag_parts), "\n".join(flag_parts)


def verified_refs(draft: dict) -> set[str]:
    return {c["section_ref"] for s in draft["sections"] for b in s["blocks"] for c in b.get("citations", [])
            if c["check"] == "verified"}


def coverage(draft: dict, authorities: list[dict]) -> dict:
    text, _ = draft_text(draft)
    refs = verified_refs(draft)
    rows = []
    for authority in authorities:
        cited = any(ref == wanted or (wanted.endswith("#") and ref.startswith(wanted))
                    for ref in refs for wanted in authority["refs"])
        named = bool(re.search(authority["pattern"], text))
        rows.append({"name": authority["name"], "cited": cited, "included": cited or named})
    included = sum(r["included"] for r in rows)
    return {"included": included, "cited": sum(r["cited"] for r in rows), "total": len(rows),
            "share": included / len(rows), "missed": [r["name"] for r in rows if not r["included"]],
            "named_only": [r["name"] for r in rows if r["included"] and not r["cited"]]}


def flags_raised(draft: dict, flags: dict) -> dict[str, bool]:
    _, text = draft_text(draft)
    return {name: all(re.search(p, text, re.I) for p in rule["all"]) and any(re.search(p, text, re.I) for p in rule["any"])
            for name, rule in flags.items()}


def recheck(folder: Path, draft: dict) -> dict:
    """Check every citation again by code against the library and the run's own web captures.
    The read log is not saved, so every cited section counts as read; the other rules are applied in full."""
    sys.path.insert(0, str(ROOT))
    from checks.citation_check import check_draft
    from core.draft import Draft
    from core.files import LocalFiles
    from core.layers import LayeredFiles
    from core.runs import ReadLog
    from core.sources import SourceStore
    store = SourceStore(LayeredFiles(LocalFiles(folder / "store"), [LocalFiles(p) for p in LIBRARIES]))
    model = Draft.model_validate(draft)
    log = ReadLog()
    for block in model.blocks():
        for citation in block.citations:
            log.add(citation.section_ref)
    again, _ = check_draft(model, store, log)
    before = {(b.block_id, c.section_ref, c.quote): c.check for b in model.blocks() for c in b.citations}
    after = {(b.block_id, c.section_ref, c.quote): c.check for b in again.blocks() for c in b.citations}
    shown_verified = [k for k, v in before.items() if v == "verified"]
    broken = [k for k in shown_verified if after.get(k) != "verified"]
    missing = sorted({ref for (_, ref, _) in before if store.get(ref) is None})
    return {"verified_shown": len(shown_verified), "fail_on_recheck": len(broken), "not_in_library": missing}


def cost(usage: dict) -> float:
    """The run's estimated cost. Runs since 2026-11-27 save it themselves (core/prices.py, the same table);
    older runs are priced here from their token counts, each role at its own model's rate when they differed."""
    from core import prices
    if usage.get("cost_usd") is not None:
        return usage["cost_usd"]

    def priced(tokens: dict, model: str | None) -> float:
        return prices.cost(tokens, model if model in prices.PRICES else "us.anthropic.claude-opus-4-6-v1") or 0.0

    models, by_role = usage.get("models") or {}, usage.get("by_role") or {}
    wrote = usage.get("wrote") or []
    if len(wrote) == 1 and wrote[0] != usage.get("model"):  # the run moved to another model before any call answered
        return priced(usage.get("tokens", {}), wrote[0])
    if isinstance(models, dict) and models and by_role:
        return sum(priced(tokens, models.get(role, usage.get("model"))) for role, tokens in by_role.items())
    return priced(usage.get("tokens", {}), usage.get("model"))


def limit_tokens(usage: dict) -> int:
    """Tokens counted against the account's limits, by the formula AWS publishes for these models: input and
    cache writes, plus five times the output; reads from the cache are free. The refusal itself names no
    number, so this is an estimate of what the daily limit counts."""
    tokens = usage.get("tokens", {})
    return tokens.get("input", 0) + tokens.get("cache_write", 0) + 5 * tokens.get("output", 0)


def score(folder: Path, keys: dict | None = None) -> dict:
    keys = keys or load_keys()
    sample = folder.name.split("-run-", 1)[0]
    status = _read(folder, "status") or {}
    usage = _read(folder, "usage") or {}
    wall = _read(folder, "wall") or {}
    draft = _read(folder, "final") or _read(folder, "draft")
    result = {"folder": folder.name, "sample": sample, "state": status.get("state"), "model": status.get("model"),
              "kind": status.get("procedure_kind"), "seconds": usage.get("seconds"),
              "wall_seconds": wall.get("seconds_from_request_to_done"), "first_work": wall.get("first_work"),
              "first_section": wall.get("first_section"), "tokens": usage.get("tokens", {}),
              "cost": round(cost(usage), 2) if usage else None,
              "limit_tokens": limit_tokens(usage) if usage else None,
              "wrote": usage.get("wrote") or [],
              "label": wall.get("label"), "setup": usage.get("setup") or wall.get("setup"),
              "asked": usage.get("asked") or {}, "by_role": usage.get("by_role") or {},
              "counted": usage.get("counted") or {}, "output": (usage.get("tokens") or {}).get("output"),
              "mode": usage.get("mode") or status.get("mode"),
              "provider_cost": usage.get("provider_cost_usd"),  # what OpenRouter itself said its calls cost
              "notices": [n["message"] for n in status.get("notices", [])],
              "error": (status.get("error") or {}).get("message")}
    if draft:
        blocks = [b for section in draft["sections"] for b in section["blocks"]]
        citations = [c for b in blocks for c in b.get("citations", [])]
        result["parts"] = len(blocks)
        result["no_source"] = sum(b.get("basis") == "none_identified" for b in blocks)
        result["citations"] = len(citations)
        result["citations_failed"] = sum(c.get("check") != "verified" for c in citations)
        result["open_items"] = sum(not f.get("resolved") for f in draft.get("flags", []))
    if draft and sample in keys["runs"]:
        result["coverage"] = coverage(draft, keys["runs"][sample]["authorities"])
        result["flags"] = flags_raised(draft, keys["flags"])
        result["check"] = recheck(folder, draft)
        result["kind_expected"] = keys["runs"][sample]["procedure_kind"]
    return result


def _median(values: list) -> float | None:
    values = sorted(v for v in values if v is not None)
    if not values:
        return None
    middle = len(values) // 2
    return values[middle] if len(values) % 2 else round((values[middle - 1] + values[middle]) / 2, 1)


def table(results: list[dict], keys: dict) -> str:
    """One row a run. Times are seconds from sending the request, as the page would see them, when the run
    was watched (first sign of work: a search, a reading or a finding on the status; first section: the first
    written and checked section on the status); "-" for runs saved before that was recorded."""
    main = keys["main_flags"]
    lines = ["| Run | Model | State | Kind | Request to ready (s) | First work (s) | First section (s) | "
             "Tokens in / out / cache read / cache write | Against the limit (est.) | Cost (USD) | "
             "Authorities included (cited) | Main flags | Verified citations, failing recheck |",
             "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in results:
        t = r["tokens"]
        tokens = f"{t.get('input', 0):,} / {t.get('output', 0):,} / {t.get('cache_read', 0):,} / {t.get('cache_write', 0):,}" if t else "-"
        cov = r.get("coverage")
        cov_text = f"{cov['included']}/{cov['total']} = {cov['share']:.0%} ({cov['cited']})" if cov else "-"
        flags = r.get("flags")
        flag_text = f"{sum(flags[f] for f in main)}/{len(main)}" if flags else "-"
        check = r.get("check")
        check_text = f"{check['verified_shown']}, {check['fail_on_recheck']}" if check else "-"
        def short_name(model_id: str) -> str:
            return (model_id or "").replace("us.anthropic.claude-", "").split("-v1")[0].split("-2025")[0]

        model = " then ".join(short_name(m) for m in r.get("wrote") or []) or short_name(r["model"])
        ready = r.get("wall_seconds") or r["seconds"] or "-"
        lines.append(f"| {r['folder']} | {model} | {r['state']} | {r.get('kind')} | {ready} | {r.get('first_work') or '-'} | "
                     f"{r.get('first_section') or '-'} | {tokens} | {(r.get('limit_tokens') or 0):,} | "
                     f"{r['cost'] if r['cost'] is not None else '-'} | {cov_text} | {flag_text} | {check_text} |")
    lines.append("")
    watched = [r for r in results if r.get("first_section")]
    if len(watched) > 1:
        ready = [r["wall_seconds"] for r in watched]
        shares = [r["coverage"]["share"] for r in watched if r.get("coverage")]
        lines.append(f"{len(watched)} runs watched: request to ready median {_median(ready)} s (from {min(ready)} to {max(ready)}); "
                     f"first sign of work median {_median([r['first_work'] for r in watched])} s; "
                     f"first section median {_median([r['first_section'] for r in watched])} s; "
                     f"cost median {_median([r['cost'] for r in watched])} USD; "
                     f"against the limit median {_median([r.get('limit_tokens') for r in watched]):,} tokens; "
                     f"{sum(r['state'] == 'ready' for r in watched)} of {len(watched)} ready"
                     + (f"; authorities included from {min(shares):.0%} to {max(shares):.0%}." if shares else "."))
        lines.append("")
    for r in results:
        cov = r.get("coverage")
        if cov:
            missed = ", ".join(cov["missed"]) or "none"
            off = [f for f in keys["main_flags"] if not r["flags"][f]]
            lines.append(f"- {r['folder']}: missed {missed}; main flags not raised: {', '.join(off) or 'none'}")
        elif r.get("error"):
            lines.append(f"- {r['folder']}: {r['error']}")
    return "\n".join(lines)


def short_model(model: str | None) -> str:
    """"opus-4-5" for an AWS model; "haiku-5.5" (with the dot) for one called through OpenRouter."""
    return (model or "").replace("us.anthropic.claude-", "").replace("anthropic/claude-", "").split("-v1")[0].split("-2025")[0] or "-"


ROLE_ORDER = ("lead", "researcher", "writer")


def roles_text(r: dict) -> tuple[str, bool]:
    """Which model really answered for each role ("lead haiku-4-5; researcher haiku-4-5; writer opus-4-5"), and
    whether every role ran only on the model asked for it. A role that did not is marked with "!"."""
    parts, as_asked = [], True
    for role in ROLE_ORDER:
        row = r["by_role"].get(role) or {}
        answered = list((row.get("models") or {}))
        asked = r["asked"].get(role)
        off = bool(asked) and answered != [asked]
        as_asked = as_asked and not off
        parts.append(f"{role} {' + '.join(short_model(m) for m in answered) or '-'}" + (f" ! asked {short_model(asked)}" if off else ""))
    return "; ".join(parts), as_asked


def _money(value) -> str:
    return "-" if value is None else f"{value + 1e-9:.2f}"


def _cost_text(r: dict) -> str:
    """The cost at list prices, and beside it what OpenRouter said its own calls cost, when any went through it."""
    said = r.get("provider_cost")
    return _money(r["cost"]) + (f" (OpenRouter said {said:.3f})" if isinstance(said, (int, float)) and said else "")


def _mid(values: list) -> float | None:
    """The median, not rounded."""
    values = sorted(v for v in values if v is not None)
    if not values:
        return None
    middle = len(values) // 2
    return values[middle] if len(values) % 2 else (values[middle - 1] + values[middle]) / 2


def _count(value) -> str:
    """A median of counts: a whole number where it is one, else one decimal."""
    if value is None:
        return "-"
    return f"{int(value):,}" if float(value).is_integer() else f"{value:,.1f}"


def setup_table(results: list[dict], keys: dict) -> str:
    """One row a draft, for comparing setups: what really wrote it by role, cost in all and by role, time,
    coverage, graded flags, citations and how many failed, open items, parts with no source, output tokens and
    each model's tokens as AWS counts them. Then one line a label. A draft where a role did not run on the
    model asked for is marked "!" and named under the table."""
    main = keys["main_flags"]
    lines = ["| Label | Run | State | Wrote it, by role | Cost (USD) | lead / researchers / writers | Seconds | "
             "Authorities included (cited) | Graded flags | Citations (failed) | Open items | Parts with no source / parts | "
             "Output tokens | Counted tokens by model |",
             "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    off = []
    for r in results:
        roles, as_asked = roles_text(r)
        if not as_asked:
            off.append(r["folder"])
        cov, flags = r.get("coverage"), r.get("flags")
        by_role = " / ".join(_money((r["by_role"].get(role) or {}).get("cost_usd")) for role in ROLE_ORDER)
        counted = "; ".join(f"{short_model(m)} {n:,}" for m, n in r["counted"].items()) or "-"
        lines.append(
            f"| {r.get('label') or '-'} | {r['folder']} | {r['state']}{'' if as_asked else ' !'} | {roles} | {_cost_text(r)} | "
            f"{by_role} | {r.get('wall_seconds') or r['seconds'] or '-'} | "
            + (f"{cov['included']}/{cov['total']} = {cov['share']:.0%} ({cov['cited']})" if cov else "-")
            + " | " + (f"{sum(flags[f] for f in main)}/{len(main)}" if flags else "-")
            + f" | {r.get('citations', '-')} ({r.get('citations_failed', '-')}) | {r.get('open_items', '-')} | "
            f"{r.get('no_source', '-')} / {r.get('parts', '-')} | {(r.get('output') or 0):,} | {counted} |")
    lines.append("")
    groups: dict[str, list[dict]] = {}
    for r in results:
        groups.setdefault(r.get("label") or "-", []).append(r)
    lines += ["| Label | Drafts | Ready | As asked | Cost median (least to most) | lead / researchers / writers, median | "
              "Seconds median | Authorities, least and median | Cited median | Graded flags, least | Citations failed | "
              "Open items median | No source median | Output tokens median | Counted tokens by model, median |",
              "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for label, rows in groups.items():
        costs = [r["cost"] for r in rows if r["cost"] is not None]
        covs = [r["coverage"] for r in rows if r.get("coverage")]
        flag_counts = [sum(r["flags"][f] for f in main) for r in rows if r.get("flags")]
        models = list(dict.fromkeys(m for r in rows for m in r["counted"]))
        role_medians = " / ".join(_money(_mid([(r["by_role"].get(role) or {}).get("cost_usd") for r in rows]))
                                  for role in ROLE_ORDER)
        lines.append(
            f"| {label} | {len(rows)} | {sum(r['state'] == 'ready' for r in rows)} | {sum(roles_text(r)[1] for r in rows)} | "
            + (f"{_money(_mid(costs))} ({min(costs):.2f} to {max(costs):.2f})" if costs else "-") + f" | {role_medians} | "
            f"{_count(_mid([r.get('wall_seconds') or r['seconds'] for r in rows]))} | "
            + (f"{min(c['share'] for c in covs):.0%}, {_mid([c['share'] for c in covs]):.0%}" if covs else "-")
            + f" | {_count(_mid([c['cited'] for c in covs]))} | "
            + (f"{min(flag_counts)}/{len(main)}" if flag_counts else "-")
            + f" | {sum(r.get('citations_failed') or 0 for r in rows)} | {_count(_mid([r.get('open_items') for r in rows]))} | "
            f"{_count(_mid([r.get('no_source') for r in rows]))} | {_count(_mid([r.get('output') for r in rows]))} | "
            + ("; ".join(f"{short_model(m)} {_count(_mid([r['counted'].get(m) for r in rows]))}" for m in models) or "-") + " |")
    if off:
        lines += ["", "A role did not run only on the model asked for it (marked !): " + ", ".join(off) + "."]
    lines.append("")
    for r in results:
        cov = r.get("coverage")
        if cov:
            notr = [f for f in main if not r["flags"][f]]
            lines.append(f"- {r['folder']}: missed {', '.join(cov['missed']) or 'none'}; graded flags not raised: "
                         f"{', '.join(notr) or 'none'}")
        elif r.get("error"):
            lines.append(f"- {r['folder']}: {r['error']}")
    return "\n".join(lines)


def write_scores(path: Path, text: str) -> None:
    start, end = "<!-- scores:start -->", "<!-- scores:end -->"
    old = path.read_text(encoding="utf-8") if path.exists() else f"{start}\n{end}\n"
    before, _, rest = old.partition(start)
    _, _, after = rest.partition(end)
    path.write_text(f"{before}{start}\n{text}\n{end}{after}", encoding="utf-8")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    start = sub.add_parser("start")
    start.add_argument("samples", nargs="+", help="run1, run2 (the two graded requests) or the id of a procedure on the board")
    start.add_argument("--times", type=int, default=1)
    start.add_argument("--model", default=None)
    start.add_argument("--notes", default=None)
    start.add_argument("--parallel", type=int, default=2)
    start.add_argument("--setup", default=None, help="this draft's own setup, for example "
                                                     "lead=opus-4-5,researcher=haiku-4-5,writer=opus-4-5,sections=8")
    start.add_argument("--label", default=None, help="a name for the combination being tried, saved with each run")
    start.add_argument("--mode", default=None, choices=["professional", "expert", "quality", "balanced", "low_cost"],
                       help="the mode to draft in, as the page asks for it")
    scoring = sub.add_parser("score")
    scoring.add_argument("folders", nargs="*", type=Path)
    scoring.add_argument("--write", type=Path, default=None)
    scoring.add_argument("--plain", action="store_true", help="the older table, without setups and labels")
    args = parser.parse_args(argv)
    keys = load_keys()
    if args.command == "start":
        setup = parse_setup(args.setup)
        jobs = [sample for _ in range(args.times) for sample in args.samples]
        with ThreadPoolExecutor(max_workers=args.parallel) as pool:
            folders = list(pool.map(lambda s: run_once(s, args.model, args.notes, setup, args.label, args.mode), jobs))
    else:
        folders = args.folders or sorted(p for p in RUNS.iterdir() if p.is_dir())
    results = [score(folder, keys) for folder in folders]
    compare = any(r.get("label") or r.get("setup") for r in results) and not getattr(args, "plain", False)
    text = setup_table(results, keys) if compare else table(results, keys)
    print(text)
    if getattr(args, "write", None):
        write_scores(args.write, text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
