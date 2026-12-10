"""Load the MDRS working drafts into a private source store, kept apart from the public library.

    python -m library_build.load_private --out build/private

Reads every .docx in the MDRS use-case folder (default: references/mdrs/use-case-data-2026-10-13 in the
repository). The output folder must be one git ignores, so the drafts can never be committed.
"""
import argparse
import re
import shutil
import subprocess
import sys
from pathlib import Path

from core.sources import open_store
from library_build.kb_files import write_section
from library_build.parsers import mdrs_draft

REPOSITORY = Path(__file__).resolve().parents[2]  # the folder that holds app/, library/ and references/
DEFAULT_SOURCE = REPOSITORY / "references" / "mdrs" / "use-case-data-2026-10-13"


def is_ignored(folder: Path) -> bool | None:
    """True if git ignores the folder, False if it would be committed, None if git cannot tell."""
    try:
        result = subprocess.run(["git", "check-ignore", "-q", str(folder)], cwd=folder.parent if folder.parent.exists()
                                else Path.cwd(), capture_output=True)
    except FileNotFoundError:
        return None
    return {0: True, 1: False}.get(result.returncode)


def load(source: Path, out: Path, kb: Path) -> list[tuple[str, int]]:
    retrieved = (re.search(r"\d{4}-\d{2}-\d{2}", source.name) or [""])[0]
    for folder in (out, kb):
        if folder.is_dir():
            shutil.rmtree(folder)
    kb.mkdir(parents=True, exist_ok=True)
    store = open_store(str(out))
    loaded = []
    for path in sorted(source.glob("*.docx")):
        if path.name.startswith("~$"):
            continue
        record, sections = mdrs_draft.parse(path, retrieved=retrieved)
        store.put_source(record)
        for section in sections:
            store.put(section)
            write_section(kb, section)
        loaded.append((record.source_id, len(sections)))
    store.rebuild_index()
    store.write_bundle()
    return loaded


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", required=True, help="private store folder, for example build/private")
    parser.add_argument("--kb", help="private Knowledge Base files (default: private-kb beside --out)")
    parser.add_argument("--source", default=str(DEFAULT_SOURCE), help="folder holding the MDRS .docx files")
    args = parser.parse_args(argv)
    out = Path(args.out).resolve()
    kb = Path(args.kb).resolve() if args.kb else out.parent / "private-kb"
    out.parent.mkdir(parents=True, exist_ok=True)
    for folder in (out, kb):
        if is_ignored(folder) is False:
            print(f"Stopped: {folder} is not ignored by git, so the MDRS drafts could be committed. "
                  "Choose a folder under build/.")
            return 1
    source = Path(args.source)
    if not source.is_dir():
        print(f"Stopped: the MDRS folder {source} was not found.")
        return 1
    loaded = load(source, out, kb)
    for source_id, count in loaded:
        print(f"{source_id:<50} {count:>4} sections")
    print(f"Total: {len(loaded)} documents, {sum(c for _, c in loaded)} sections, written to {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
