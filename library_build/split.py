"""Split every library file into sections and write the source store and the Knowledge Base files.

    python -m library_build.split --library ../library --out build/library

writes `sources/`, `sections/` and `index/` under --out, and the Knowledge Base files under --kb
(default: a `kb` folder beside --out). The synthetic case review manual and the procedure template are
read from the sample workflow folder beside the library. Running it twice gives the same files.
"""
import argparse
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path

from core.sources import Section, SourceRecord, citation_key, open_store
from library_build.coverage import MINIMUM, body_of, coverage
from library_build.kb_files import write_section
from library_build.parsers import MANUAL_FILE, TEMPLATE_FILE, library_files, parse
from library_build.parsers.common import words

SAMPLE_FOLDER = Path("sample-workflow/2-tracebright-library")


@dataclass
class Result:
    path: Path
    record: SourceRecord
    sections: list[Section]
    words: int
    coverage: float


def input_files(library: Path, extra: Path | None) -> list[Path]:
    files = library_files(library)
    if extra is not None:
        files += [path for path in (extra / MANUAL_FILE, extra / TEMPLATE_FILE) if path.is_file()]
    return files


def parse_all(files: list[Path]) -> list[Result]:
    results = []
    for path in files:
        record, sections = parse(path)
        body = body_of(path)
        results.append(Result(path, record, sections, len(words(body)), coverage(body, sections)))
    return results


def check_unique(results: list[Result]) -> None:
    """Two sections must never share a reference or a citation, or a lookup would return the wrong one."""
    refs: dict[str, str] = {}
    keys: dict[str, str] = {}
    for result in results:
        for section in result.sections:
            for table, value in ((refs, section.ref), (keys, citation_key(section.citation))):
                if value in table:
                    raise ValueError(f"{section.ref} repeats {table[value]} ({value!r})")
                table[value] = section.ref


def clear(folder: Path, names: tuple[str, ...]) -> None:
    for name in names:
        target = folder / name
        if target.is_dir():
            shutil.rmtree(target)


def write(results: list[Result], out: Path, kb: Path) -> int:
    clear(out, ("sources", "sections", "index", "bundle"))
    if kb.is_dir():
        shutil.rmtree(kb)
    kb.mkdir(parents=True, exist_ok=True)
    store = open_store(str(out))
    pieces = 0
    for result in results:
        store.put_source(result.record)
        for section in result.sections:
            store.put(section)
            pieces += write_section(kb, section)
    store.rebuild_index()
    store.write_bundle()
    return pieces


def summary(results: list[Result], pieces: int) -> list[str]:
    lines = [f"{r.record.source_id:<72} {len(r.sections):>5} sections" for r in results]
    sections = sum(len(r.sections) for r in results)
    total_words = sum(r.words for r in results)
    lines.append(f"Total: {len(results)} sources, {sections} sections, {total_words:,} words, "
                 f"{pieces} Knowledge Base files")
    low = [r for r in results if r.coverage < MINIMUM]
    if low:
        lines.append(f"Files below {MINIMUM:.0%} coverage:")
        lines += [f"  {r.path} ({r.coverage:.1%})" for r in low]
    else:
        lines.append(f"Files below {MINIMUM:.0%} coverage: none")
    return lines


def run(library: Path, out: Path, kb: Path, samples: Path | None) -> list[str]:
    """Build the store and the Knowledge Base files; returns the summary lines."""
    results = parse_all(input_files(library, samples if samples and samples.is_dir() else None))
    check_unique(results)
    pieces = write(results, out, kb)
    return summary(results, pieces)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--library", required=True, help="the library folder")
    parser.add_argument("--out", required=True, help="where to write the source store")
    parser.add_argument("--kb", help="where to write the Knowledge Base files (default: kb beside --out)")
    parser.add_argument("--samples", help="folder holding the synthetic manual and the template "
                                          "(default: sample-workflow/2-tracebright-library beside the library)")
    args = parser.parse_args(argv)
    library = Path(args.library)
    out = Path(args.out)
    kb = Path(args.kb) if args.kb else out.parent / "kb"
    samples = Path(args.samples) if args.samples else library.resolve().parent / SAMPLE_FOLDER
    print("\n".join(run(library, out, kb, samples)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
