"""Rebuild pdf_addresses.json from the URL lines of the library's Mississippi administrative code files.

Run from the tracebright folder:  python toolsets/mississippi-code/build_pdf_addresses.py ../library
"""
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).parent
FOLDERS = {"32": "title-32-rehabilitation", "23": "title-23-medicaid"}
PDF = re.compile(r"^URL:\s*(https://\S+?\.pdf)\b", re.MULTILINE)
STATUS = re.compile(r"^Status:\s*(.+)$", re.MULTILINE)
# Found by web search, not in the library's URL lines: the archived copy of the adopted Part 10.
EXTRA = {"32-10": "https://da.mdah.ms.gov/series-files/sos/s0034/2024/pdf/Code%20Documents/Rehabilitation%20Services/Part%2010.pdf"}


def build(library: Path) -> dict:
    addresses = {}
    for title, folder in FOLDERS.items():
        for path in sorted((library / "mississippi" / "admin-code" / folder).glob("part-*.txt")):
            parts = re.match(r"part-(\d+)(?:-subpart-(\d+))?-(.+)\.txt", path.name)
            key = f"{title}-{parts.group(1)}" + (f"-{parts.group(2)}" if parts.group(2) else "")
            state = "repealed" if "REPEALED" in path.name else "proposed" if "PROPOSED" in path.name else "unknown"
            if state == "proposed":
                key += "-proposed"
            head = path.read_text(encoding="utf-8")[:3000]
            url = PDF.search(head)
            note = STATUS.search(head)
            entry = {"url": url.group(1) if url else None, "file": path.name, "state": state,
                     "note": (note.group(1).strip()[:200] if note else "")}
            if key in EXTRA and entry["url"] is None:
                entry["url"] = EXTRA[key]
                entry["url_note"] = "Not in the library's URL line; found on the state archive (da.mdah.ms.gov)."
            addresses[key] = entry
    return addresses


if __name__ == "__main__":
    library = Path(sys.argv[1] if len(sys.argv) > 1 else "../library")
    (HERE / "pdf_addresses.json").write_text(
        json.dumps(build(library), indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
