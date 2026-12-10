"""Search quality check: do the expected citations come back in the top 5?

    python -m eval.check_search [--build build] [--top 5] [--filtered] [--write eval/SEARCH-RESULTS.md]

Runs the questions in eval/search_questions.json against the keyword search (over the built store) and the
Knowledge Base (needs AWS), and against a simple merge of the two lists. Prints one row per question.
--filtered adds a column for each searcher with the filter an agent would set (the expected source's
jurisdiction and kind).
With --write, the table is placed between the markers in the results file; text outside them is kept.
"""
import argparse
import json
import sys
from pathlib import Path

from core.search import KeywordSearcher, SearchHit
from core.sources import open_store

QUESTIONS = Path(__file__).with_name("search_questions.json")
START, END = "<!-- results:start -->", "<!-- results:end -->"
DEPTH = 10  # lists are fetched this deep so a near miss shows its rank


def load_questions(path: Path = QUESTIONS) -> list[dict]:
    return json.loads(path.read_text(encoding="utf-8"))


def rank_of(hits: list[SearchHit], expected: list[str]) -> int | None:
    """1-based position of the first expected section in the list, or None."""
    for position, hit in enumerate(hits, 1):
        if hit.section_ref in expected:
            return position
    return None


def merge(first: list[SearchHit], second: list[SearchHit], k: int = 60) -> list[SearchHit]:
    """Reciprocal rank fusion: a section scores 1/(k + rank) in each list; the sums decide the order."""
    scores: dict[str, float] = {}
    seen: dict[str, SearchHit] = {}
    for hits in (first, second):
        for position, hit in enumerate(hits, 1):
            scores[hit.section_ref] = scores.get(hit.section_ref, 0.0) + 1 / (k + position)
            seen.setdefault(hit.section_ref, hit)
    return [seen[ref] for ref in sorted(scores, key=scores.get, reverse=True)]


def keyword_searcher(build: Path) -> KeywordSearcher:
    """Every section the Knowledge Base holds: the public library and MDRS's own drafts."""
    sections = []
    for folder in ("library", "private"):
        if (build / folder).is_dir():
            sections += KeywordSearcher.from_store(open_store(str(build / folder))).sections
    return KeywordSearcher(sections)


def run(questions: list[dict], searchers: dict, filtered: bool = False) -> list[dict]:
    """One row per question: the list each searcher returned and the rank of the expected citation in it.
    With `filtered`, each searcher also runs with the question's jurisdiction and kind filter."""
    rows = []
    for item in questions:
        lists = {name: searcher.search(item["question"], max_results=DEPTH) for name, searcher in searchers.items()}
        if "keyword" in lists and "knowledge base" in lists:
            lists["merged"] = merge(lists["keyword"], lists["knowledge base"])[:DEPTH]
        if filtered:
            for name, searcher in searchers.items():
                lists[f"{name} + filter"] = searcher.search(item["question"], max_results=DEPTH, **item["filter"])
        rows.append({"item": item, "lists": lists,
                     "ranks": {name: rank_of(hits, item["expected"]) for name, hits in lists.items()}})
    return rows


def score(rows: list[dict], name: str, top: int = 5) -> int:
    return sum(1 for row in rows if row["ranks"].get(name) and row["ranks"][name] <= top)


def show(rank: int | None, top: int) -> str:
    return "miss" if rank is None else f"{rank}" if rank <= top else f"{rank} (outside)"


def table(rows: list[dict], top: int = 5) -> str:
    names = list(rows[0]["ranks"]) if rows else []
    lines = ["| # | Question | Expected | " + " | ".join(f"Rank, {name}" for name in names) + " |",
             "|---|---|---|" + "---|" * len(names)]
    for row in rows:
        item = row["item"]
        cells = " | ".join(show(row["ranks"][name], top) for name in names)
        lines.append(f"| {item['id'][1:]} | {item['question']} | {item['citation']} | {cells} |")
    lines.append("")
    lines.append("Hits in the top %d: %s" % (top, ", ".join(f"{name} {score(rows, name, top)} of {len(rows)}" for name in names)))
    return "\n".join(lines)


def misses(rows: list[dict], name: str, top: int = 5) -> str:
    lines = []
    for row in rows:
        rank = row["ranks"].get(name)
        if rank is not None and rank <= top:
            continue
        got = "; ".join(f"{h.citation}" for h in row["lists"][name][:top]) or "nothing"
        lines.append(f"- q{row['item']['id'][1:]} {row['item']['citation']} ({name}, rank {show(rank, top)}): returned {got}")
    return "\n".join(lines)


def write_results(path: Path, body: str) -> None:
    block = f"{START}\n{body}\n{END}"
    text = path.read_text(encoding="utf-8") if path.is_file() else ""
    if START in text and END in text:
        before, _, rest = text.partition(START)
        text = before + block + rest.partition(END)[2]
    else:
        text = (text.rstrip() + "\n\n" if text else "# Search quality check\n\n") + block + "\n"
    path.write_text(text, encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--build", default="build")
    parser.add_argument("--top", type=int, default=5)
    parser.add_argument("--write", help="results file to update")
    parser.add_argument("--no-kb", action="store_true", help="keyword search only (no AWS)")
    parser.add_argument("--filtered", action="store_true",
                        help="also run each searcher with the question's jurisdiction and kind filter")
    args = parser.parse_args(argv)
    searchers = {"keyword": keyword_searcher(Path(args.build))}
    if not args.no_kb:
        from library_build.kb import KnowledgeBaseSearcher
        searchers["knowledge base"] = KnowledgeBaseSearcher.from_name()
    rows = run(load_questions(), searchers, args.filtered)
    body = table(rows, args.top)
    for name in searchers:
        missed = misses(rows, name, args.top)
        if missed:
            body += f"\n\nMisses, {name}:\n{missed}"
    print(body)
    if args.write:
        write_results(Path(args.write), body)
    return 0


if __name__ == "__main__":
    sys.exit(main())
