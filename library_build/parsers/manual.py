"""The synthetic case review manual. One section per review item (CRM-2.1), written as the item's ID,
question and authority, plus the Scoring rule and each group's table as it appears in the file."""
import re
from pathlib import Path

from core.sources import SourceRecord
from library_build.parsers.common import Meta, Piece, build, slice_text

SOURCE_ID = "crm-synthetic"
NAME = "Program Evaluation OVR/OVRB Case Review Manual"
RETRIEVED = "2026-11-26"
GROUP = re.compile(r"^## (\d+)\. (.+)$")
ROW = re.compile(r"^\| (CRM-\d+\.\d+) \| (.+?) \| (.+?) \|$")


def parse(path: Path):
    lines = path.read_text(encoding="utf-8").split("\n")
    pieces: list[Piece] = []
    group_start, group_number, group_title = None, "", ""
    first_group = next(i for i, line in enumerate(lines) if GROUP.match(line))
    pieces.append(Piece(Meta("Introduction", f"{NAME}, § Introduction", "Introduction"),
                        slice_text(lines, 0, first_group)))

    def close_group(end: int) -> None:
        if group_start is not None:
            pieces.append(Piece(Meta(f"Part-{group_number}", f"{NAME}, Part {group_number}", group_title),
                                slice_text(lines, group_start, end)))

    for i, line in enumerate(lines):
        if match := GROUP.match(line):
            close_group(i)
            group_start, group_number = i, match.group(1)
            group_title = re.sub(r"\s*\(.*\)$", "", match.group(2).strip())
        elif line.strip() == "## Scoring":
            close_group(i)
            group_start = None
            end = next(j for j in range(i + 1, len(lines)) if lines[j].startswith("*Sources"))
            pieces.append(Piece(Meta("Scoring", f"{NAME}, § Scoring", "Accuracy percentage"),
                                slice_text(lines, i + 1, end)))
            pieces.append(Piece(Meta("Sources", f"{NAME}, § Sources", "Sources"), slice_text(lines, end, len(lines))))
        if match := ROW.match(line):
            crm_id, question, authority = match.groups()
            pieces.append(Piece(Meta(crm_id, f"{NAME}, {crm_id}", group_title),
                                f"{crm_id} {question} Authority: {authority}"))
    record = SourceRecord(
        source_id=SOURCE_ID, title=f"{NAME} (synthetic)", url="synthetic", retrieved=RETRIEVED, status="synthetic",
        status_note="Written by the TraceBright team for prototype testing; not an MDRS document",
        kind="manual", jurisdiction="mdrs", official=False,
    )
    return build(record, pieces)
