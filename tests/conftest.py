import pytest

from core.draft import TEMPLATE_SECTIONS, Block, Citation, Draft, DraftSection
from core.sources import Section


@pytest.fixture
def section():
    return Section(
        source_id="34-cfr-361", section_id="361.47", citation="34 CFR 361.47",
        heading="Record of services",
        text="§ 361.47 Record of services. (a) The designated State unit must maintain for each "
             "applicant and eligible individual a record of services.",
        kind="law", jurisdiction="federal", status="in_force",
        url="https://www.ecfr.gov/current/title-34/part-361", retrieved="2026-11-26",
    )


def make_draft(**changes):
    """A small valid draft: 12 template sections, one cited step in section 7."""
    citation = Citation(
        section_ref="34-cfr-361#361.47",
        quote="must maintain for each applicant and eligible individual a record of services",
        label="34 CFR 361.47 (Record of services)", check="verified",
    )
    step = Block(block_id="7.1", kind="step", actor="Program Auditor",
                 text="The Program Auditor confirms the case file holds a record of services.",
                 citations=[citation], basis="cited")
    sections = [DraftSection(number=n, title=title, blocks=[step] if n == 7 else [])
                for n, title in enumerate(TEMPLATE_SECTIONS, 1)]
    data = dict(run_id="run-test", title="Routine case review", procedure_kind="new", sections=sections)
    data.update(changes)
    return Draft(**data)


@pytest.fixture
def draft():
    return make_draft()
