"""Build export/sample-output.docx from the sample draft.

Run from the project folder:  .venv/bin/python -m export.build_sample
"""
import json
import shutil
import tempfile
from pathlib import Path

from checks.auto_flags import add_flags
from checks.citation_check import check_draft
from core.draft import Draft
from core.runs import ReadLog
from core.sources import open_store
from export.word import to_word

FIXTURES = Path(__file__).resolve().parents[1] / "tests" / "fixtures"


def build() -> Path:
    draft = Draft.model_validate(json.loads((FIXTURES / "draft-new-procedure.json").read_text(encoding="utf-8")))
    with tempfile.TemporaryDirectory() as folder:
        shutil.copytree(FIXTURES / "sections", Path(folder) / "sections")
        store = open_store(folder)
        read_log = ReadLog()
        for source_id in sorted(p.name for p in (FIXTURES / "sections").iterdir()):
            for section_id, _ in store.list_source(source_id):
                read_log.add(f"{source_id}#{section_id}")
        checked, _failed = check_draft(draft, store, read_log)
        data = to_word(add_flags(checked, store, []), store)
    out = Path(__file__).with_name("sample-output.docx")
    out.write_bytes(data)
    return out


if __name__ == "__main__":
    print(build())
