"""Turn one library file into a SourceRecord and its Sections. The parser is chosen by folder and file name."""
from pathlib import Path

from core.sources import Section, SourceRecord
from library_build.parsers import cfr, fedreg, gao, guidance, manual, ms_admin, ms_code, mspb, poms, template, usc
from library_build.parsers.common import read_doc

MANUAL_FILE = "case-review-manual-SYNTHETIC.md"
TEMPLATE_FILE = "procedure-template.md"


def family(path: Path) -> str:
    parts = path.parts
    name = path.name
    if name == MANUAL_FILE:
        return "manual"
    if name == TEMPLATE_FILE:
        return "template"
    if name.lower().startswith(("fr-", "ssr-")) or name == "green-book-2025-federal-register-notice.txt":
        return "fedreg"
    if "regulations" in parts:
        return "cfr"
    if "statutes" in parts:
        return "usc"
    if "admin-code" in parts:
        return "ms_admin"
    if path.parent.name == "code" and "mississippi" in parts:
        return "ms_code"
    if path.parent.name == "ssa-poms" and name[:3] in ("DI-", "GN-", "QR-"):
        return "poms"
    if path.parent.name == "gao":
        return "gao"
    if path.parent.name == "mspb":
        return "mspb"
    return "guidance"


PARSERS = {
    "cfr": cfr.parse, "usc": usc.parse, "ms_admin": ms_admin.parse, "ms_code": ms_code.parse,
    "poms": poms.parse, "gao": gao.parse, "mspb": mspb.parse, "fedreg": fedreg.parse, "guidance": guidance.parse,
}


def parse(path: str | Path) -> tuple[SourceRecord, list[Section]]:
    path = Path(path)
    kind = family(path)
    if kind == "manual":
        return manual.parse(path)
    if kind == "template":
        return template.parse(path)
    return PARSERS[kind](read_doc(path))


def library_files(library: str | Path) -> list[Path]:
    return sorted(Path(library).rglob("*.txt"))
