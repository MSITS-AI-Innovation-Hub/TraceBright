"""Compare one recipe with saved drafts, in one command.

    AWS_PROFILE=tracebright .venv/bin/python -m eval.bench --recipe haiku-quick --label hq1 \\
        --against h-hhh55 q2=run1-run-...,run2-run-... [--times 2] [--requests run1,run2] [--readers 2]

It starts the drafts for the recipe in the deployed app (eval/run_samples.py) and scores them. Then, for the
new drafts and the baseline drafts alike: code counts the defects it can see (eval/defects.py), and independent
readers score an unlabelled plain-text copy of each draft on its own (eval/reader_prompt.md). It prints one row
an arm: the defects code counted first, then the readers' scores and fault counts with the rank that follows
from them, then coverage, open items, parts, seconds, first section and cost. Then what the bench itself cost.

Code counts come first because they cost nothing and do not prefer a longer draft. Readers score one draft at a
time because a reader shown several side by side is swayed by length; ranks are worked out from the scores.
`--requests` may name procedures on the board as well as the graded requests: those have no answer key, so
they have no coverage figure, and everything else is counted the same way.

- `--recipe` is a JSON file, an inline recipe as run_samples takes it ("lead=haiku-5.5,writer_effort=low"), the
  name of a recipe the app knows (core/modes.py RECIPES), or "mode:professional" for a mode (made by the provider
  in force; --aws switches AWS models on for the drafts and back after). With --reuse and no
  --recipe, the drafts already saved under --label are used and nothing is started.
- `--against` names the arms to compare with: a label saved with earlier drafts, or NAME=folder,folder to pick
  the folders yourself. Baselines are read from eval/runs-cloud/ and never run again.
- Readers are model calls on AWS (Bedrock). A reader sees one draft with no label, model or run id, and the
  drafts are read in a shuffled order. A reader whose answer is not valid is asked once more, then reported,
  never dropped quietly.
- The copies and the readers' answers hold MDRS text, so they stay under eval/runs-cloud/ (not in git).
"""
import argparse
import json
import random
import re
import statistics
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core import prices  # noqa: E402
from eval import run_samples  # noqa: E402

PROMPT = Path(__file__).with_name("reader_prompt.md")
OUT = run_samples.RUNS / "bench"
SCORES = ("complete", "grounded", "usable", "open_items")
FAULTS = ("wrong_officer", "wrong_scope", "law_as_practice", "padding", "noisy_open_items")
# The reader. On twelve drafts that human-directed readers had already ranked (four made before the reader's
# checks, four after, four by another model), Claude Opus 4.5 put the "before" drafts behind the "after" ones as
# they had, for about 40 cents a reading of six drafts. Claude Sonnet 4.5 did not tell those two apart and cost
# as much. Model readers count fewer faults than those readers did, so compare arms within one bench only.
READER_MODEL = "us.anthropic.claude-opus-4-5-20251101-v1:0"


# ---- the recipe ---------------------------------------------------------------------------------

def read_recipe(text: str | None):
    """(recipe for POST /runs, mode): a dict, a recipe's name, or a mode. Refuses what it cannot read."""
    if not text:
        return None, None
    if text.startswith("mode:"):
        from core import modes
        mode = text.partition(":")[2]
        if not modes.known(mode):
            raise SystemExit(f"'{mode}' is not a mode. Use mode:professional or mode:expert.")
        return None, mode
    path = Path(text)
    if path.suffix == ".json" or path.is_file():
        if not path.is_file():
            raise SystemExit(f"There is no recipe file at {text}.")
        recipe = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(recipe, dict):
            raise SystemExit(f"{text} does not hold a recipe: it must be one JSON object of named parts.")
        return recipe, None
    if "=" in text:
        return run_samples.parse_setup(text), None
    from core import modes
    if text not in modes.RECIPES:
        raise SystemExit(f"'{text}' is not a recipe file, an inline recipe, a mode or a named recipe ({', '.join(modes.RECIPES)}).")
    return text, None


def uses_outside(recipe) -> bool:
    from core import modes
    from core.settings import is_outside
    parts = modes.RECIPES.get(recipe, {}) if isinstance(recipe, str) else (recipe or {})
    return any(is_outside(parts.get(role)) for role in ("lead", "researcher", "writer"))


# ---- the arms -----------------------------------------------------------------------------------

def folders_of(label: str, requests: list[str], root: Path | None = None) -> list[Path]:
    """The saved drafts of one arm: "NAME=folder,folder", or every draft saved with that label for these requests."""
    root = root or run_samples.RUNS
    if "=" in label:
        return [root / name.strip() for name in label.partition("=")[2].split(",") if name.strip()]
    found = []
    for wall in sorted(root.glob("*/wall.json")):
        try:
            saved = json.loads(wall.read_text())
        except ValueError:
            continue
        if saved.get("label") == label and wall.parent.name.split("-run-", 1)[0] in requests:
            found.append(wall.parent)
    return found


def arm_name(label: str) -> str:
    return label.partition("=")[0]


# ---- unlabelled copies ----------------------------------------------------------------------------

def render(folder: Path) -> str:
    """A draft as plain text for a reader: no model, no label, no run id."""
    draft = json.loads((folder / "draft.json").read_text(encoding="utf-8"))
    on_block: dict = {}
    whole = []
    for flag in draft.get("flags", []):
        (on_block.setdefault(flag["block_id"], []) if flag.get("block_id") else whole).append(flag)
    lines = [f"TITLE: {draft['title']}", ""]
    for section in draft["sections"]:
        lines.append(f"## {section['number']}. {section['title']}")
        for block in section["blocks"]:
            text = (f"{block['heading']}: " if block.get("heading") else "") + (f"({block['actor']}) " if block.get("actor") else "") + block["text"]
            cites = block.get("citations") or []
            if section["number"] == 3:  # the list of sources: its text is the list, so the labels are not printed twice
                bad = [c["label"] for c in cites if c["check"] != "verified"]
                text += f"  [NOT VERIFIED: {'; '.join(dict.fromkeys(bad))}]" if bad else ""
            elif cites:
                labels = "; ".join(dict.fromkeys(c["label"] + ("" if c["check"] == "verified" else " [NOT VERIFIED]") for c in cites))
                text += f"  <<cites: {labels}>>"
            elif block.get("basis") == "practice_lesson":
                text += " {MDRS practice, from a staff edit}"
            else:
                text += " {no source identified}"
            lines.append(f"[{block['kind']}] {text}")
            lines += [f"    ! open item ({flag['type']}): {flag['text']}" for flag in on_block.get(block["block_id"], [])]
        lines.append("")
    lines.append("## Open items on the whole draft")
    lines += [f"! ({flag['type']}): {flag['text']}" for flag in whole]
    return "\n".join(lines)


def reader_text(request: str, folder: Path) -> str:
    """What one reader is given: the rubric, the request and one unlabelled draft."""
    return "\n\n".join([PROMPT.read_text(encoding="utf-8"), f"=== REQUEST ===\n{request}", f"=== THE DRAFT ===\n{render(folder)}"])


def request_of(folder: Path, keys: dict) -> str:
    """The request a saved draft answers: from the answer key, else as saved with the run."""
    sample = folder.name.split("-run-", 1)[0]
    if sample in keys["runs"]:
        return keys["runs"][sample]["request"]
    saved = folder / "request.json"
    return json.loads(saved.read_text(encoding="utf-8"))["request"] if saved.is_file() else ""


# ---- the readers ----------------------------------------------------------------------------------

def parse_reading(text: str) -> dict:
    """A reader's answer for one draft, or ValueError saying what is wrong with it."""
    found = re.search(r"\{.*\}", text, re.S)
    if not found:
        raise ValueError("no JSON object in the answer")
    try:
        row = json.loads(found.group())
    except ValueError as error:
        raise ValueError(f"the JSON does not parse ({error})") from None
    if not isinstance(row, dict):
        raise ValueError("the answer must be one JSON object")
    for name in SCORES:
        if not isinstance(row.get(name), (int, float)) or isinstance(row.get(name), bool) or not 1 <= row[name] <= 10:
            raise ValueError(f"{name} must be a number from 1 to 10")
    for name in FAULTS:
        if not isinstance(row.get(name), (int, float)) or isinstance(row.get(name), bool) or row[name] < 0:
            raise ValueError(f"{name} must be a count of 0 or more")
    return {**{name: row[name] for name in (*SCORES, *FAULTS)}, "why": str(row.get("why") or ""),
            "faults": [str(item) for item in row.get("faults") or []][:40]}


def bedrock_reader(model: str):
    """A reader that is one model call on AWS. Returns (answer text, usage)."""
    import boto3
    from botocore.config import Config
    client = boto3.Session().client("bedrock-runtime", region_name="us-east-1", config=Config(read_timeout=600, retries={"max_attempts": 2}))

    def ask(prompt: str, again: str | None = None) -> tuple[str, dict]:
        if again:
            prompt += f"\n\nYour last answer could not be used: {again}. Answer again with the JSON object only."
        answer = client.converse(modelId=model, messages=[{"role": "user", "content": [{"text": prompt}]}],
                                 inferenceConfig={"maxTokens": 8000})
        text = "".join(part.get("text", "") for part in answer["output"]["message"]["content"])
        return text, answer.get("usage", {})

    return ask


def read_blind(request: str, folder: Path, ask) -> dict:
    """One reading of one draft: asked once, and once more when the answer is not valid."""
    prompt = reader_text(request, folder)
    used = {"inputTokens": 0, "outputTokens": 0}
    problem = None
    for _attempt in range(2):
        text, usage = ask(prompt, problem)
        for name in used:
            used[name] += int(usage.get(name) or 0)
        try:
            return {"scores": parse_reading(text), "usage": used, "failed": None}
        except ValueError as error:
            problem = str(error)
    return {"scores": None, "usage": used, "failed": problem}


# ---- totals -----------------------------------------------------------------------------------------

def _mean(values: list) -> float | None:
    values = [value for value in values if isinstance(value, (int, float))]
    return round(statistics.mean(values), 1) if values else None


def totals(readings: list[tuple[str, Path, dict]]) -> dict[str, dict]:
    """Arm -> the mean of every score and fault count over the readings of its drafts, and the mean rank of its
    drafts. `readings` holds (arm, draft folder, reading). A draft's score is the mean over its readings of
    the four scores added up; within each request the drafts are ranked by it, best first, ties sharing a
    rank. So a rank is worked out from scores each given to one draft alone, never asked of a reader."""
    by_arm: dict[str, list[dict]] = {}
    by_draft: dict[Path, list[float]] = {}
    arm_of: dict[Path, str] = {}
    for arm, folder, reading in readings:
        row = reading.get("scores")
        if not row:
            continue
        by_arm.setdefault(arm, []).append(row)
        by_draft.setdefault(folder, []).append(sum(row[name] for name in SCORES))
        arm_of[folder] = arm
    score = {folder: statistics.mean(values) for folder, values in by_draft.items()}
    ranks: dict[str, list[float]] = {}
    for request in {folder.name.split("-run-", 1)[0] for folder in score}:
        group = [folder for folder in score if folder.name.split("-run-", 1)[0] == request]
        for folder in group:
            better = sum(score[other] > score[folder] for other in group)
            level = sum(score[other] == score[folder] for other in group)
            ranks.setdefault(arm_of[folder], []).append(better + (level + 1) / 2)
    return {arm: {"readings": len(rows), **{name: _mean([row.get(name) for row in rows]) for name in (*SCORES, *FAULTS)},
                  "rank": _mean(ranks.get(arm, []))} for arm, rows in by_arm.items()}


def counted_defects(folders: list[Path], store) -> dict:
    """The mean of each defect code counts (eval/defects.py) over an arm's drafts, and of their sum."""
    from eval import defects
    rows = [defects.count(folder, store) for folder in folders]
    means = {name: _mean([row.get(name) for row in rows]) for name in defects.COUNTS}
    means["defects"] = _mean([defects.total(row) for row in rows])
    return means


def measured(folders: list[Path], keys: dict) -> dict:
    """What code can count for one arm: coverage, open items, parts, seconds, first section, cost."""
    scored = [run_samples.score(folder, keys) for folder in folders]  # a request with no answer key has no coverage
    walls = [json.loads((folder / "wall.json").read_text()) if (folder / "wall.json").is_file() else {} for folder in folders]
    shares = [row["coverage"]["share"] for row in scored if row.get("coverage")]
    middle = lambda values: (statistics.median([v for v in values if isinstance(v, (int, float))])  # noqa: E731
                             if any(isinstance(v, (int, float)) for v in values) else None)
    return {"drafts": len(folders), "ready": sum(row["state"] == "ready" for row in scored),
            "coverage": f"{min(shares):.0%} to {max(shares):.0%}" if shares else "-",
            "citations_failed": sum(row.get("citations_failed") or 0 for row in scored),
            "open_items": middle([row.get("open_items") for row in scored]), "parts": middle([row.get("parts") for row in scored]),
            "seconds": middle([row.get("wall_seconds") or row.get("seconds") for row in scored]),
            "first_section": middle([wall.get("first_section") for wall in walls]),
            "cost": middle([row.get("cost") for row in scored]),
            "cost_exact": sum(float(json.loads((folder / "usage.json").read_text()).get("cost_usd") or 0) for folder in folders
                              if (folder / "usage.json").is_file())}


CODE_COLUMNS = ("defects", "told_twice", "duplicate_items", "one_source_runs", "over_budget", "out_of_order", "nothing_exists",
                "wrong_officer", "exception_dropped", "failed_quotes", "words")


def table(arms: dict[str, dict], counted: dict[str, dict], by_code: dict[str, dict] | None = None) -> str:
    def show(value) -> str:
        return "-" if value is None else f"{value:g}" if isinstance(value, float) else str(value)

    by_code = by_code or {}
    head = ["Arm", "Drafts", *(f"code: {name.replace('_', ' ')}" for name in CODE_COLUMNS), "Readings", *SCORES, *FAULTS,
            "mean rank", "coverage", "open items", "parts", "seconds", "first section", "cost (USD)"]
    lines = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    for arm, measures in counted.items():
        read, code = arms.get(arm, {}), by_code.get(arm, {})
        lines.append("| " + " | ".join([arm, show(measures["drafts"]), *(show(code.get(name)) for name in CODE_COLUMNS),
                                         show(read.get("readings", 0)), *(show(read.get(name)) for name in (*SCORES, *FAULTS, "rank")),
                                         measures["coverage"], show(measures["open_items"]), show(measures["parts"]),
                                         show(measures["seconds"]), show(measures["first_section"]), show(measures["cost"])]) + " |")
    return "\n".join(lines)


def reader_cost(readings: list[dict], model: str) -> float:
    tokens = {"input": sum(r[2]["usage"]["inputTokens"] for r in readings), "output": sum(r[2]["usage"]["outputTokens"] for r in readings)}
    return round(prices.cost(tokens, model) or 0.0, 2)


# ---- the command ------------------------------------------------------------------------------------

def start_drafts(recipe, mode, label: str, requests: list[str], times: int, outside: bool = False,
                 aws: bool = False) -> list[Path]:
    """Start the drafts in the deployed app. `outside` (or a recipe with an outside model) needs the newer models
    on; `aws` needs the AWS models on. The setting is put as needed and put back afterwards."""
    if aws and (outside or uses_outside(recipe)):
        raise SystemExit("--aws makes the drafts on AWS; this recipe or --outside asks for models outside AWS.")
    outside = outside or uses_outside(recipe)
    was_on = run_samples.call("GET", "/settings")["outside_models"] if (outside or aws) else None
    wanted = None
    if outside:
        if not was_on["allowed"]:
            raise SystemExit("This recipe uses models outside AWS, and the deployed app does not allow them.")
        wanted = True
    elif aws and was_on["on"]:
        wanted = False
    if wanted is not None and was_on["on"] != wanted:
        run_samples.call("PUT", "/settings", {"outside_models": wanted})
        print(f"{'The newer models' if wanted else 'AWS models'} switched on for these drafts; the setting is put "
              "back afterwards.", flush=True)
    try:
        jobs = [request for request in requests for _ in range(times)]
        with ThreadPoolExecutor(max_workers=min(3, len(jobs))) as pool:
            return list(pool.map(lambda sample: run_samples.run_once(sample, None, None, recipe, label, mode), jobs))
    finally:
        if wanted is not None and was_on["on"] != wanted:
            run_samples.call("PUT", "/settings", {"outside_models": was_on["on"]})


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--recipe", default=None, help="a JSON file, an inline recipe, a named recipe, or mode:NAME")
    parser.add_argument("--label", required=True, help="the name of the new arm; saved with each of its drafts")
    parser.add_argument("--against", nargs="*", default=[], help="arms to compare with: a saved label, or NAME=folder,folder")
    parser.add_argument("--times", type=int, default=1, help="drafts of each request")
    parser.add_argument("--requests", default="run1,run2")
    parser.add_argument("--readers", type=int, default=1, help="independent readings of each draft; 0 counts by code only")
    parser.add_argument("--reader-model", default=READER_MODEL)
    parser.add_argument("--reuse", action="store_true", help="use the drafts already saved under --label; start none")
    parser.add_argument("--outside", action="store_true", help="switch the newer models on for the drafts started (for a mode, "
                                                               "which is then made through OpenRouter), and back after")
    parser.add_argument("--aws", action="store_true", help="switch AWS models on for the drafts started (for a mode, which "
                                                           "is then made on AWS), and back after")
    args = parser.parse_args(argv)
    requests = [name.strip() for name in args.requests.split(",") if name.strip()]
    keys = run_samples.load_keys()
    recipe, mode = read_recipe(args.recipe)
    if not args.reuse and recipe is None and mode is None:
        raise SystemExit("Give --recipe to start drafts, or --reuse to compare drafts already saved under --label.")

    arms: dict[str, list[Path]] = {}
    arms[args.label] = (folders_of(args.label, requests) if args.reuse
                        else start_drafts(recipe, mode, args.label, requests, args.times, args.outside, args.aws))
    for label in args.against:
        arms[arm_name(label)] = folders_of(label, requests)
    for arm, folders in arms.items():
        missing = [str(folder) for folder in folders if not (folder / "draft.json").is_file()]
        if not folders or missing:
            raise SystemExit(f"Arm '{arm}' has no finished drafts to compare" + (f" (no draft in {', '.join(missing)})" if missing else "") + ".")
    counted = {arm: measured(folders, keys) for arm, folders in arms.items()}
    try:
        from core.layers import open_library
        store = open_library([str(path) for path in run_samples.LIBRARIES])
    except Exception:
        store = None  # without the library on this computer two of the counts are left out
    by_code = {arm: counted_defects(folders, store) for arm, folders in arms.items()}

    stamp = time.strftime("%Y%m%d-%H%M%S", time.gmtime())
    out = OUT / f"{args.label}-{stamp}"
    jobs = [(arm, folder) for arm, folders in arms.items() for folder in folders for _ in range(args.readers)]
    random.Random(stamp).shuffle(jobs)  # the arms are read mixed together, not one after another
    readings: list[tuple[str, Path, dict]] = []
    if jobs:
        out.mkdir(parents=True, exist_ok=True)
        ask = bedrock_reader(args.reader_model)
        with ThreadPoolExecutor(max_workers=min(4, len(jobs))) as pool:
            answers = list(pool.map(lambda job: read_blind(request_of(job[1], keys), job[1], ask), jobs))
        readings = [(arm, folder, answer) for (arm, folder), answer in zip(jobs, answers)]
        (out / "readings.json").write_text(json.dumps([{"arm": arm, "draft": folder.name, **answer}
                                                       for arm, folder, answer in readings], indent=1), encoding="utf-8")
    text = table(totals(readings), counted, by_code)
    failed = [f"{folder.name}: {answer['failed']}" for _arm, folder, answer in readings if answer["failed"]]
    new_cost = counted[args.label]["cost_exact"] if not args.reuse else 0.0
    readers_cost = reader_cost(readings, args.reader_model) if readings else 0.0
    lines = [text, "", "Counts marked \"code\" are means a draft, counted by code (eval/defects.py); \"defects\" is their sum without "
                       "size. Readers' scores are means over the readings (1 to 10), each draft read on its own; their fault "
                       "counts are a draft; the rank is worked out from the scores within each request."]
    if failed:
        lines.append("Readings that could not be used after a second try: " + "; ".join(failed) + ".")
    lines.append(f"This bench cost about {new_cost:.2f} USD for the drafts it started and {readers_cost:.2f} USD for "
                 f"{len(readings)} readings by {run_samples.short_model(args.reader_model)}.")
    if jobs:
        lines.append(f"The readings: {out / 'readings.json'} (not in git).")
        (out / "table.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main())
