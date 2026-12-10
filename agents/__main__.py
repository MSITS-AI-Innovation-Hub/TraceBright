"""Run one request from the command line.

    python -m agents "Draft a procedure for routine case reviews" --library tests/fixtures --out runs/

Library folders are only read (give --library more than once to combine them); web captures and the citation index for this run go in the run folder.
Files land in <out>/<run_id>/: request, status, plan, findings, draft, usage, and store/ for captures.
"""
import argparse
import logging
import sys
import threading
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from agents.models import bedrock_factory, choose_model
from agents.overlay import LayeredFiles
from agents.pipeline import run_pipeline
from core.errors import message_for
from core.files import LocalFiles
from core.runs import RunFiles, RunRequest
from agents.stores import find_kb_id, searcher_for
from core.sources import SourceStore


def library_root(path: str) -> Path:
    root = Path(path)
    if root.name == "sections" and not (root / "sections").is_dir():
        root = root.parent
    if not (root / "sections").is_dir():
        raise SystemExit(f"No library at {path}: expected a folder holding sections/.")
    return root


def watch(runs: RunFiles, done: threading.Event) -> None:
    last = None
    while not done.wait(2):
        status = runs.status()
        if status is None:
            continue
        line = status.state + "".join(
            f" | {r.angle}: {r.state}, {r.sections_read} read, {r.findings} findings" for r in status.researchers)
        if line != last:
            print(f"  [{time.strftime('%H:%M:%S')}] {line}", flush=True)
            last = line


def report(runs: RunFiles, draft, folder: Path) -> None:
    status = runs.status()
    usage = runs.read("usage") or {}
    tokens = usage.get("tokens", {})
    print(f"\nResult: {status.state}")
    print(f"Model: {status.model}")
    print(f"Time: {usage.get('seconds', 0):.0f} s")
    print(f"Tokens: {tokens.get('input', 0):,} in, {tokens.get('output', 0):,} out, {tokens.get('total', 0):,} total; "
          f"{tokens.get('cache_read', 0):,} read from cache, {tokens.get('cache_write', 0):,} written to cache")
    for role, row in usage.get("by_role", {}).items():
        print(f"  {role}: {row['input']:,} in, {row['output']:,} out")
    if status.error:
        print(f"Why: {status.error.message}\n{status.error.saved} {status.error.next_step}")
    for notice in status.notices:
        print(f"Notice: {notice.message}")
    if draft is not None:
        blocks = draft.blocks()
        steps = [b for b in blocks if b.kind == "step"]
        print(f"Draft: {len(blocks)} blocks, {len(steps)} steps, "
              f"{status.citations_verified} of {status.citations_checked} citations verified")
        print("Flags: " + ", ".join(f"{n} {t}" for t, n in Counter(f.type for f in draft.flags).items()))
    print(f"Files: {folder}")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="python -m agents", description="Draft a procedure from one request.")
    parser.add_argument("request")
    parser.add_argument("--library", required=True, action="append",
                        help="A library folder holding sections/. Repeat to combine stores.")
    parser.add_argument("--hide", action="append", default=[],
                        help="A source id to leave out, as if it were not held. Repeatable.")
    parser.add_argument("--out", default="runs", help="Folder for run files.")
    parser.add_argument("--model", default=None, help="A Bedrock model id. Default: the best one that answers.")
    parser.add_argument("--run-id", default=None)
    parser.add_argument("--notes", default=None)
    parser.add_argument("--keyword-search", action="store_true",
                        help="Search with keywords only, even when the Knowledge Base can be reached.")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")

    choice = choose_model(args.model)
    if choice is None:
        print(message_for("model_not_available", model=args.model or "No Claude model") if args.model
              else message_for("model_error"))
        return 1
    run_id = args.run_id or "run-" + datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    folder = Path(args.out) / run_id
    bases = [LocalFiles(library_root(path)) for path in args.library]
    store = SourceStore(LayeredFiles(LocalFiles(folder / "store"), bases, tuple(args.hide)))
    runs = RunFiles(LocalFiles(args.out), run_id)
    runs.files = LocalFiles(folder)
    request = RunRequest(run_id=run_id, request=args.request, notes=args.notes, model=choice.model_id)

    kb_id = None if args.keyword_search else find_kb_id()
    searcher = searcher_for([str(library_root(path)) for path in args.library], kb_id, tuple(args.hide))
    print(f"Run {run_id} with {choice.label}; search: " + (f"Knowledge Base {kb_id}" if kb_id else "keywords"),
          flush=True)
    done = threading.Event()
    watcher = threading.Thread(target=watch, args=(runs, done), daemon=True)
    watcher.start()
    try:
        draft = run_pipeline(request, store, runs, bedrock_factory(choice.model_id), choice.model_id, searcher)
    finally:
        done.set()
    report(runs, draft, folder)
    return 0 if draft is not None else 2


if __name__ == "__main__":
    sys.exit(main())
