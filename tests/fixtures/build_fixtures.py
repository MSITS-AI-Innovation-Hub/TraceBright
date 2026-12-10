"""Rebuild the sample files the web page is built against.

Run from the project folder:  .venv/bin/python tests/fixtures/build_fixtures.py

It writes, next to this script:
  draft-new-procedure.json   the Run 1 answer key as a Draft
  sections/<source_id>/*.json  every section the draft cites, with its full text taken from the library
  status-<state>.json        one RunStatus for each stage of a run

Everything is built as pydantic objects and dumped, so the files are valid by construction. Section text is
read from the library files by code, never retyped. Quotes are checked against that text before anything is
written, using the same comparison as tests/test_fixtures.py.
"""
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[1]          # .../tracebright
HUB = HERE.parents[2]              # the folder that holds tracebright/, library/ and sample-workflow/
sys.path.insert(0, str(PROJECT))

from core.draft import Block, Citation, Draft, DraftSection, Flag, TEMPLATE_SECTIONS  # noqa: E402
from core.errors import message_for  # noqa: E402
from core.runs import Notice, ResearcherStatus, RunError, RunStatus  # noqa: E402
from core.sources import Section  # noqa: E402
from tests.test_fixtures import squeeze  # noqa: E402

LIBRARY = HUB / "library"
CFR_FILE = LIBRARY / "federal/regulations/34-CFR/part-361-state-vr-services.txt"
PART21_FILE = LIBRARY / "mississippi/admin-code/title-32-rehabilitation/part-21-vr-policy-and-resource-guide.txt"
CODE_FILE = LIBRARY / "mississippi/code/title-25-ch-65-internal-audit-act.txt"
MANUAL_FILE = HUB / "sample-workflow/2-tracebright-library/case-review-manual-SYNTHETIC.md"

RUN_ID = "sample-new-procedure"
REQUEST = "Draft a procedure for routine vocational rehabilitation case reviews"
MODEL = "us.anthropic.claude-opus-4-6-v1"
MANUAL_NAME = "Program Evaluation OVR/OVRB Case Review Manual"

CFR, PART21, CODE, CRM = "34-cfr-361", "ms-admin-code-32-21", "ms-code-25-65", "crm-synthetic"


# ---------------------------------------------------------------- reading the library

def read_lines(path: Path) -> list[str]:
    return path.read_text(encoding="utf-8").splitlines()


def header(lines: list[str]) -> dict[str, str]:
    """The Source / URL / Retrieved / Status lines at the top of a library file."""
    found = {}
    for line in lines[:12]:
        name, sep, value = line.partition(":")
        if sep and name in ("Source", "URL", "Retrieved", "Status"):
            found[name] = value.strip()
    url = re.match(r"https?://\S+", found["URL"]).group(0)
    retrieved = re.search(r"\d{4}-\d{2}-\d{2}", found["Retrieved"]).group(0)
    return {"url": url, "retrieved": retrieved}


PHONE = re.compile(r"(?:\+?1[\s.-]?)?(?:\(\d{3}\)|\b\d{3})[\s.-]\d{3}[\s.-]\d{4}\b")


def clean(text: str) -> str:
    return PHONE.sub("[phone removed]", text.strip())


def take(lines: list[str], start: int, is_end) -> str:
    """Lines from `start` up to (not including) the first later line for which is_end is true."""
    end = len(lines)
    for i in range(start + 1, len(lines)):
        if is_end(lines[i]):
            end = i
            break
    return clean("\n".join(line.rstrip() for line in lines[start:end]))


def cfr_section(number: str) -> Section:
    lines = read_lines(CFR_FILE)
    head = re.compile(rf"^§ {re.escape(number)} (.+?)\.?$")
    start = next(i for i, line in enumerate(lines) if head.match(line))
    heading = head.match(lines[start]).group(1).rstrip(".")
    text = take(lines, start, lambda line: line.startswith("§ 361.") or line.startswith("Subpart "))
    return Section(
        source_id=CFR, section_id=number, citation=f"34 CFR {number}", heading=heading, text=text,
        kind="law", jurisdiction="federal", status="in_force", **header(lines),
    )


def part21_rule(number: str, heading: str) -> Section:
    lines = read_lines(PART21_FILE)
    start = next(i for i, line in enumerate(lines) if re.match(rf"^{re.escape(number)}\.? {re.escape(heading)}\s*$", line))
    text = take(lines, start, lambda line: re.match(r"^\d+\.\d+\.\d+\.? [A-Z]", line) is not None)
    return Section(
        source_id=PART21, section_id=number,
        citation=f"Miss. Admin. Code, Title 32, Part 21, Rule {number}", heading=heading, text=text,
        kind="rule", jurisdiction="mississippi", status="unknown",
        status_note="Not marked repealed; Part 10 was adopted in 2022 and may have replaced it",
        **header(lines),
    )


def code_section(number: str) -> Section:
    lines = read_lines(CODE_FILE)
    head = re.compile(rf"^§ {re.escape(number)}\. (.+)$")
    start = next(i for i, line in enumerate(lines) if head.match(line))
    text = take(lines, start, lambda line: line.startswith("§ 25-65-") or line.startswith("Chapter "))
    return Section(
        source_id=CODE, section_id=number, citation=f"Mississippi Code § {number}",
        heading=head.match(lines[start]).group(1).strip(), text=text,
        kind="law", jurisdiction="mississippi", status="old_edition",
        status_note="2013 edition of the Mississippi Code; later amendments are not reflected",
        **header(lines),
    )


def manual_sections() -> dict[str, Section]:
    """CRM-1.1 to CRM-6.2 (one per table row) and Scoring."""
    lines = read_lines(MANUAL_FILE)
    found, group = {}, ""
    for i, line in enumerate(lines):
        match = re.match(r"^## \d+\. (.+)$", line)
        if match:
            group = re.sub(r"\s*\(.*\)$", "", match.group(1).strip())  # "File documentation (all cases)" -> "File documentation"
        row = re.match(r"^\| (CRM-\d+\.\d+) \| (.+?) \| (.+?) \|$", line)
        if row:
            crm_id, question, authority = row.groups()
            found[crm_id] = Section(
                source_id=CRM, section_id=crm_id, citation=f"{MANUAL_NAME}, {crm_id}", heading=group,
                text=clean(f"{crm_id} {question} Authority: {authority}"),
                kind="manual", jurisdiction="mdrs", status="synthetic", url="synthetic", retrieved="2026-11-26",
            )
        if line.strip() == "## Scoring":
            body = take(lines, i + 1, lambda text: text.startswith("*Sources"))
            found["Scoring"] = Section(
                source_id=CRM, section_id="Scoring", citation=f"{MANUAL_NAME}, § Scoring",
                heading="Accuracy percentage", text=body, kind="manual", jurisdiction="mdrs",
                status="synthetic", url="synthetic", retrieved="2026-11-26",
            )
    return found


# ---------------------------------------------------------------- the sections the draft cites

SECTIONS: dict[str, Section] = {}
for number in ["361.12", "361.41", "361.42", "361.43", "361.45", "361.47", "361.56"]:
    SECTIONS[f"{CFR}#{number}"] = cfr_section(number)
SECTIONS[f"{PART21}#1.1.4"] = part21_rule("1.1.4", "Case File Documentation")
for number in ["25-65-3", "25-65-9"]:
    SECTIONS[f"{CODE}#{number}"] = code_section(number)
for crm_id, section in manual_sections().items():
    SECTIONS[f"{CRM}#{crm_id}"] = section


# ---------------------------------------------------------------- citations

def verified(ref: str, label: str, quote: str) -> Citation:
    assert ref in SECTIONS, f"no section for {ref}"
    assert squeeze(quote) in squeeze(SECTIONS[ref].text), f"quote not in {ref}: {quote[:60]}"
    return Citation(section_ref=ref, label=label, quote=quote, check="verified")


def paraphrased(ref: str, label: str, quote: str) -> Citation:
    """The one example of a failed check: words close to the section, but not in it."""
    assert squeeze(quote) not in squeeze(SECTIONS[ref].text), "the not-verified example is really in the section"
    return Citation(section_ref=ref, label=label, quote=quote, check="not_verified", reason="quote_not_found")


def crm(crm_id: str, quote: str) -> Citation:
    label = f"{MANUAL_NAME}, {crm_id} ({SECTIONS[f'{CRM}#{crm_id}'].heading})"
    return verified(f"{CRM}#{crm_id}", label, quote)


# Manual questions, quoted whole.
CRM_QUOTE = {
    "CRM-1.1": "Does the file hold the signed application, or the applicant's written request for services?",
    "CRM-1.2": "Does the file show how the individual exercised informed choice in assessment and in the plan?",
    "CRM-2.1": "Was eligibility decided within 60 days of the application? If not, does the file show exceptional "
               "and unforeseen circumstances and an agreed extension, or an exploration of abilities (trial work)?",
    "CRM-2.2": "Does the file support an impairment, a substantial impediment to employment, and a counselor's "
               "finding that services are needed?",
    "CRM-3.1": "Was the individualized plan for employment (IPE) developed within 90 days of the eligibility "
               "decision, or within an agreed extension?",
    "CRM-3.2": "Is the IPE signed by the individual and approved and signed by a qualified counselor?",
    "CRM-3.3": "Was the IPE reviewed at least annually with the individual?",
    "CRM-4.1": "If the job is competitive, does the file verify pay at or above minimum wage and wages and benefits "
               "no less than the employer's usual for similar work?",
    "CRM-5.1": "Does the file show the individual kept the employment outcome for at least 90 days before closure?",
    "CRM-5.2": "Does the file show the individual and the counselor agreed the employment was satisfactory, and the "
               "individual was told about post-employment services?",
    "CRM-6.1": "Does the file explain the reason for closure?",
    "CRM-6.2": "If closed as ineligible, did the individual receive written notice of the decision and its reasons?",
}


def crms(*ids: str) -> list[Citation]:
    return [crm(i, CRM_QUOTE[i]) for i in ids]


def scoring() -> Citation:
    return verified(
        f"{CRM}#Scoring", f"{MANUAL_NAME}, § Scoring (Accuracy percentage)",
        "Accuracy percentage = items met (Yes) / items applicable (Yes + No; leave out N/A). Report it per case "
        "and overall in the Review Summary.",
    )


def cfr(number: str, label_suffix: str, quote: str) -> Citation:
    return verified(f"{CFR}#{number}", f"34 CFR {number}{label_suffix}", quote)


Q_361_12 = "These methods must include procedures to ensure accurate data collection and financial accountability."
Q_361_41_B1 = ("an eligibility determination must be made within 60 days, unless— (i) Exceptional and unforeseen "
               "circumstances beyond the control of the designated State unit preclude making an eligibility "
               "determination within 60 days and the designated State unit and the individual agree to a specific "
               "extension of time; or (ii) An exploration of the individual's abilities, capabilities, and capacity "
               "to perform in work situations is carried out")
Q_361_41_B2 = ("Has completed and signed an agency application form; (B) Has completed a common intake application "
               "form in a one-stop center requesting vocational rehabilitation services; or (C) Has otherwise "
               "requested services from the designated State unit;")
Q_361_42 = ("A determination by qualified personnel that the applicant has a physical or mental impairment; (ii) A "
            "determination by qualified personnel that the applicant's physical or mental impairment constitutes or "
            "results in a substantial impediment to employment for the applicant")
Q_361_43_B = ("Inform the individual in writing, supplemented as necessary by other appropriate modes of "
              "communication consistent with the informed choice of the individual, of the ineligibility "
              "determination, including the reasons for that determination")
Q_361_45_E = ("The individualized plan for employment must be developed as soon as possible, but not later than 90 "
              "days after the date of determination of eligibility, unless the State unit and the eligible "
              "individual agree to the extension of that deadline to a specific date")
Q_361_45_D3 = ("Agreed to and signed by the eligible individual or, as appropriate, the individual's "
               "representative; and (ii) Approved and signed by a qualified vocational rehabilitation counselor "
               "employed by the designated State unit")
Q_361_45_D5 = ("The individualized plan for employment is reviewed at least annually by a qualified vocational "
               "rehabilitation counselor and the eligible individual")
# A close paraphrase of 361.45(d)(5): the example of a quote the check does not find.
Q_361_45_D5_PARAPHRASE = ("The individualized plan for employment must be reviewed at least once a year by a "
                          "qualified vocational rehabilitation counselor together with the eligible individual")
Q_361_47_A = ("The designated State unit must maintain for each applicant and eligible individual a record of "
              "services that includes, to the extent pertinent, the following documentation")
Q_361_47_A3 = ("Documentation that describes the justification for closing an applicant's or eligible individual's "
               "record of services if that closure is based on reasons other than ineligibility")
Q_361_47_A7 = ("Documentation describing the extent to which the applicant or eligible individual exercised informed "
               "choice regarding the provision of assessment services and the extent to which the eligible "
               "individual exercised informed choice in the development of the individualized plan for employment")
Q_361_47_A9 = ("verification that the individual is compensated at or above the minimum wage and that the "
               "individual's wage and level of benefits are not less than that customarily paid by the employer for "
               "the same or similar work performed by non-disabled individuals")
Q_361_56_B = ("The individual has maintained the employment outcome for an appropriate period of time, but not less "
              "than 90 days, necessary to ensure the stability of the employment outcome")
Q_361_56_CD = ("the individual and the qualified rehabilitation counselor employed by the designated State unit "
               "consider the employment outcome to be satisfactory and agree that the individual is performing well "
               "in the employment. (d) Post-employment services. The individual is informed through appropriate "
               "modes of communication of the availability of post-employment services.")
Q_PART21 = "A case file must be maintained for each applicant/client containing all required forms and case records."
PART21_LABEL = "Miss. Admin. Code, Title 32, Part 21, Rule 1.1.4 (Case File Documentation)"
Q_CODE_3 = ("The purpose of this chapter is to establish a full-time program of internal auditing to assist in "
            "improving university, community/junior college and agency operations")
Q_CODE_9 = ("The internal audit organization shall have organizational status outside the agency's staff or line "
            "management functions or units subject to audit, and shall be free of operational and management "
            "responsibilities that would impair the ability to make independent audits of any aspects of the "
            "agency's operations.")


def code_chapter() -> Citation:
    return verified(f"{CODE}#25-65-3", "Mississippi Code § 25-65-3 (Purpose and application)", Q_CODE_3)


def code_independence() -> Citation:
    return verified(f"{CODE}#25-65-9", "Mississippi Code § 25-65-9 (independence of audit functions)", Q_CODE_9)


# ---------------------------------------------------------------- blocks

def para(block_id: str, text: str, heading: str | None = None) -> Block:
    return Block(block_id=block_id, kind="paragraph", text=text, heading=heading, basis="none_identified")


def bullet(block_id: str, text: str, citations: list[Citation] | None = None) -> Block:
    return Block(block_id=block_id, kind="bullet", text=text, citations=citations or [],
                 basis="cited" if citations else "none_identified")


def step(number: int, actor: str, text: str, citations: list[Citation] | None = None,
         heading: str | None = None) -> Block:
    return Block(block_id=f"7.{number}", kind="step", actor=actor, text=text, heading=heading,
                 citations=citations or [], basis="cited" if citations else "none_identified")


AUDITOR, DIRECTOR = "Program Auditor", "Director of Program Evaluation"

step_75 = [*crms("CRM-2.1", "CRM-2.2"), cfr("361.41", "(b)(1)", Q_361_41_B1), cfr("361.42", "(a)(1)", Q_361_42)]

section_blocks: dict[int, list[Block]] = {
    1: [para("1.p1", "Routine Case Review of OVR and OVRB Cases. Program area: Program Integrity, Program "
                     "Evaluation. Prepared by: Director of Program Evaluation. Draft for staff review; advisory only.")],
    2: [para("2.p1", "Program Evaluation reviews sampled OVR and OVRB cases to see that they were handled on time, "
                     "correctly and within federal and state rules. Objectives: support compliance, give independent oversight, give "
                     "program staff timely feedback, and promote improvement through corrective-action follow-up. "
                     "Scope: OVR and OVRB cases in [districts and case statuses — to be set]. OSDP casework is "
                     "outside this draft.")],
    3: [
        bullet("3.b1", "Mississippi Code § 25-65 (internal auditing; chapter level); Mississippi Code § 25-65-9 "
                       "(independence of audit functions)", [code_chapter(), code_independence()]),
        bullet("3.b2", "34 CFR 361.12 (methods of administration); 34 CFR 361.41, 361.42, 361.43, 361.45, 361.47, "
                       "361.56 (the case requirements reviewed in 7.4-7.9)", [
            cfr("361.12", "", Q_361_12),
            cfr("361.41", "", Q_361_41_B1),
            cfr("361.42", "", Q_361_42),
            cfr("361.43", "", Q_361_43_B),
            cfr("361.45", "", Q_361_45_E),
            cfr("361.47", "", Q_361_47_A),
            cfr("361.56", "", Q_361_56_B),
        ]),
        bullet("3.b3", "Miss. Admin. Code, Title 32, Part 21, Rule 1.1.4 (Case File Documentation)",
               [verified(f"{PART21}#1.1.4", PART21_LABEL, Q_PART21)]),
        bullet("3.b4", "Program Evaluation OVR/OVRB Case Review Manual, CRM-1.1 to CRM-6.2 and § Scoring (synthetic)",
               [*crms(*CRM_QUOTE), scoring()]),
        bullet("3.b5", "IIA Standard 1110 (Organizational Independence)"),
    ],
    4: [
        bullet("4.b1", "Program Auditor (Program Evaluation). Selects cases, reviews them against the manual and "
                       "reports findings. Reports to the Director of Program Evaluation [to be confirmed]."),
        bullet("4.b2", "Director of Program Evaluation. Leads Program Evaluation; sets the sample parameters [to be "
                       "confirmed]. Reports to the Director of Program Integrity [to be confirmed]."),
        bullet("4.b3", "Director of Program Integrity. Sets oversight strategy and reports to the Executive "
                       "Director. Role in case reviews [to be set]."),
        bullet("4.b4", "Counselors and district managers. Own the cases reviewed."),
    ],
    5: [Block(
        block_id="5.p1", kind="paragraph", basis="cited", citations=[code_independence()],
        text="Program Evaluation is separate from the units it reviews. Auditors follow the IIA standards and code "
             "of ethics: integrity, objectivity, confidentiality and due professional care, with conclusions "
             "supported by evidence. Auditors keep itineraries and an annual audit plan.",
    )],
    6: [para("6.p1", "This procedure covers the routine OVR/OVRB case review only. Trigger or frequency: [to be "
                     "set]. Fraud inquiries and specialty audit requests are separate review types and are not "
                     "covered here.")],
    7: [
        para("7.p1", "Compliance with federal and state rules, complete and accurate documentation, proper "
                     "authorization and eligibility decisions, and evidence of timely service.",
             heading="What the Program Auditor looks for"),
        para("7.p2", "Sample size, case statuses (Eligible, Service, Employed, Closed Rehabilitated, Closed Other "
                     "than Rehabilitated), review period, districts and selection method: [to be set].",
             heading="Sampling process"),
        para("7.p3", "Program Evaluation OVR/OVRB Case Review Manual (checklist items CRM-1.1 to CRM-6.2); case "
                     "records in [AACE, to be confirmed]; Review Summary.", heading="Tools and instruments"),
        step(1, DIRECTOR, "The Director of Program Evaluation sets the sample parameters: [sample size — to be set]; "
                          "[case statuses — to be set]; [period and districts — to be set]; [selection method — to "
                          "be set].", heading="Steps"),
        step(2, AUDITOR, "The Program Auditor selects the sample from [case list source — to be confirmed] using "
                         "those parameters."),
        step(3, AUDITOR, "The Program Auditor [notifies or does not notify the counselor and district manager "
                         "before review — to be decided]."),
        step(4, AUDITOR, "For every sampled case, the Program Auditor answers Yes, No or N/A on file documentation: "
                         "the signed application or written request for services, and informed choice in "
                         "assessment and plan.",
             [*crms("CRM-1.1", "CRM-1.2"), verified(f"{PART21}#1.1.4", PART21_LABEL, Q_PART21),
              cfr("361.41", "(b)(2)(i)", Q_361_41_B2), cfr("361.47", "(a)(7)", Q_361_47_A7)]),
        step(5, AUDITOR, "For Eligible cases, the Program Auditor checks that eligibility was decided within 60 "
                         "days, or that the file shows a permitted exception (exceptional and unforeseen "
                         "circumstances with an agreed extension, or trial work), and that the file supports the "
                         "impairment, the substantial impediment and the counselor's finding.", step_75),
        step(6, AUDITOR, "For Service cases, the Program Auditor checks that the IPE was developed within 90 days "
                         "of eligibility or an agreed extension, was signed by the individual and approved and "
                         "signed by a qualified counselor, and was reviewed at least annually.",
             [*crms("CRM-3.1", "CRM-3.2", "CRM-3.3"), cfr("361.45", "(e)", Q_361_45_E),
              cfr("361.45", "(d)(3)", Q_361_45_D3),
              paraphrased(f"{CFR}#361.45", "34 CFR 361.45(d)(5)", Q_361_45_D5_PARAPHRASE)]),
        step(7, AUDITOR, "For Employed cases with a competitive job, the Program Auditor checks the file verifies "
                         "minimum-wage pay and wages and benefits no less than the employer's usual.",
             [*crms("CRM-4.1"), cfr("361.47", "(a)(9)", Q_361_47_A9)]),
        step(8, AUDITOR, "For Closed Rehabilitated cases, the Program Auditor checks the outcome was kept at least "
                         "90 days, both parties agreed it was satisfactory, and the individual was told about "
                         "post-employment services.",
             [*crms("CRM-5.1", "CRM-5.2"), cfr("361.56", "(b)", Q_361_56_B), cfr("361.56", "(c), (d)", Q_361_56_CD)]),
        step(9, AUDITOR, "For Closed Other than Rehabilitated cases, the Program Auditor checks the file explains "
                         "the closure and, for ineligibility, shows written notice with reasons.",
             [*crms("CRM-6.1", "CRM-6.2"), cfr("361.47", "(a)(3)", Q_361_47_A3), cfr("361.43", "(b)", Q_361_43_B)]),
        step(10, AUDITOR, "The Program Auditor calculates accuracy per case and overall as Yes items divided by Yes "
                          "plus No items, leaving out N/A.", [scoring()]),
        step(11, AUDITOR, "The Program Auditor records the per-case and overall results in the Review Summary and "
                          "submits it to [recipient — to be set] by [deadline — to be set]."),
        para("7.p4", "Review Summary to [recipient] by [deadline]. Management then gets a chance to respond "
                     "[format and period — to be set].", heading="Submission process"),
    ],
    8: [para("8.p1", "Not covered by the available materials.")],
    9: [para("9.p1", "Program Integrity drafts each report, gives management a chance to answer, then issues the "
                     "final report with dates for any corrective action. Report types, recipients, response period, follow-up review and "
                     "corrective timelines for case reviews: [to be set].")],
    10: [para("10.p1", "Program Integrity staff attend the Department Annual Training and IIA seminars. Case-review "
                       "training and how procedure changes are communicated: [to be set].")],
    11: [para("11.p1", "Not covered by the available materials.")],
    12: [],
}

# ---------------------------------------------------------------- flags

_flag_count = 0


def flag(type_: str, text: str, block_id: str | None = None, raised_by: str = "writer") -> Flag:
    global _flag_count
    _flag_count += 1
    return Flag(flag_id=f"flag-{_flag_count}", type=type_, block_id=block_id, text=text, raised_by=raised_by)


OLD_EDITION = ("Mississippi Code § {n} comes from the 2013 edition of the Code; later amendments are not "
               "reflected. Check the current wording before relying on it.")

FLAGS = [
    # Missing reference
    flag("missing_reference", "No authority found for sample parameters; confirm none is required.", "7.1"),
    flag("missing_reference", "No authority found for case selection; confirm none is required.", "7.2"),
    flag("missing_reference", "No authority found for counselor notice before review; confirm none is required.",
         "7.3"),
    flag("missing_reference", "No authority or rule found for who receives the Review Summary or when.", "7.11"),
    flag("missing_reference", "Nothing covers case reviews. The OSDP QA draft escalates to its director, then to the "
                              "Director of Program Integrity if unavailable; staff to decide whether that applies.",
         "8.p1"),
    flag("missing_reference", "IIA Standard 1110 (Organizational Independence): the text of this standard is not "
                              "held in the TraceBright library, so it could not be quoted or checked.", "3.b5"),
    # Outdated reference
    flag("outdated_reference", "IIA Standard 1110, from the 2017 IIA Standards, replaced by the Global Internal "
                               "Audit Standards on January 9, 2025. Possibly outdated.", "5.p1"),
    flag("outdated_reference", "Miss. Admin. Code, Title 32, Part 21 says the Rehabilitation Act was \"amended in "
                               "the 1998 Workforce Investment Act\"; WIOA replaced it in 2014. Part 21 may also be "
                               "superseded by the proposed Part 10.", "7.4"),
    # Conflicting reference
    flag("conflicting_reference", "Part 21's table of contents numbers Case File Documentation 1.1.2; the body "
                                  "numbers it 1.1.4 (body 1.1.2 is Informed Choice). This draft uses 1.1.4, the "
                                  "body and manual numbering. Rule 1.1.4 requires a case file with required forms "
                                  "but does not mention a signed application; CRM-1.1 relies on 34 CFR "
                                  "361.41(b)(2)(i) for that.", "7.4"),
    # Open questions
    flag("open_question", "Sampling and trigger: sample size, statuses, period, districts, selection method, review "
                          "frequency, counselor notice, and which manual sections apply to which sampled case. Who "
                          "can answer: Director of Program Evaluation."),
    flag("open_question", "Is AACE the full case record for OVR/OVRB, and the source for the case list? Who can "
                          "answer: Director of Program Evaluation."),
    flag("open_question", "Who receives the Review Summary and the report, deadlines, management response period, "
                          "corrective timelines and follow-up? Who can answer: Director of Program Evaluation and "
                          "Director of Program Integrity."),
    flag("open_question", "Reporting lines in Section 4, and the Director of Program Integrity's role in case "
                          "reviews. Who can answer: Director of Program Integrity."),
    flag("open_question", "Records: where review files are stored, retention period, access. None of the materials "
                          "say. Who can answer: Director of Program Integrity."),
    flag("open_question", "Case-review training and how procedure changes are communicated. Who can answer: "
                          "Director of Program Integrity."),
    flag("open_question", "Mississippi Code § 25-65 and § 25-65-9 appear only in MDRS drafts and were not checked "
                          "against a saved source. The Director's outline cites the chapter; another draft cites "
                          "the section. Who can answer: Director of Program Integrity."),
    flag("open_question", "34 CFR 361.12 is cited in the Director's outline, not tied to case review. Is it the "
                          "right authority for this procedure? Who can answer: Director of Program Integrity."),
    flag("open_question", "Is Title 32, Part 21 or the proposed Part 10 in force? Which IIA edition does MDRS "
                          "follow? Who can answer: Director of Program Integrity."),
    # Raised by code
    flag("outdated_reference", OLD_EDITION.format(n="25-65 and § 25-65-9"), "3.b1", raised_by="code"),
    flag("outdated_reference", OLD_EDITION.format(n="25-65-9"), "5.p1", raised_by="code"),
    flag("citation_not_verified", "34 CFR 361.45(d)(5): " + message_for("quote_not_found"), "7.6", raised_by="code"),
]

# ---------------------------------------------------------------- the draft

draft = Draft(
    run_id=RUN_ID,
    title="Routine Case Review of OVR and OVRB Cases",
    procedure_kind="new",
    sections=[DraftSection(number=n, title=title, blocks=section_blocks[n])
              for n, title in enumerate(TEMPLATE_SECTIONS, 1)],
    flags=FLAGS,
    model=MODEL,
    state="draft",
)

all_citations = [c for block in draft.blocks() for c in block.citations]
n_checked = len(all_citations)
n_verified = sum(c.check == "verified" for c in all_citations)
assert n_checked - n_verified == 1

# ---------------------------------------------------------------- run status for each stage

T0 = "2026-11-26T14:02:10+00:00"


def at(minute: int, second: int) -> str:
    return f"2026-11-26T14:{minute:02d}:{second:02d}+00:00"


ANGLES = [
    "Federal VR case requirements (34 CFR 361)",
    "Mississippi rules and code",
    "Audit independence and the case review manual",
]
NOTICE = Notice(
    time=at(3, 41), level="warning",
    message=message_for("source_unreachable", site="www.sos.ms.gov", date="2026-11-26"),
)
DONE = [
    ResearcherStatus(angle=ANGLES[0], state="done", sections_read=14, findings=9),
    ResearcherStatus(angle=ANGLES[1], state="done", sections_read=9, findings=6,
                     note="Part 21 read from the saved copy."),
    ResearcherStatus(angle=ANGLES[2], state="done", sections_read=5, findings=4),
]


def status(state: str, updated: str, **fields) -> RunStatus:
    base = dict(run_id=RUN_ID, request=REQUEST, state=state, model=MODEL, procedure_kind="new",
                started=T0, updated=updated)
    base.update(fields)
    return RunStatus(**base)


STATUSES = {
    "queued": status("queued", T0, model=None, procedure_kind=None),
    "planning": status("planning", at(2, 24)),
    "researching": status("researching", at(3, 52), researchers=[
        ResearcherStatus(angle=ANGLES[0], state="done", sections_read=14, findings=9),
        ResearcherStatus(angle=ANGLES[1], state="working", sections_read=6, findings=3,
                         note="Reading Title 32, Part 21."),
        ResearcherStatus(angle=ANGLES[2], state="waiting"),
    ], notices=[NOTICE]),
    "writing": status("writing", at(6, 18), researchers=DONE, notices=[NOTICE]),
    "checking": status("checking", at(9, 47), researchers=DONE, notices=[NOTICE],
                       citations_checked=n_checked, citations_verified=n_verified),
    "ready": status("ready", at(10, 5), researchers=DONE, notices=[NOTICE],
                    citations_checked=n_checked, citations_verified=n_verified),
    "failed": status("failed", at(16, 30), researchers=DONE, notices=[NOTICE], error=RunError(
        code="stalled", message=message_for("stalled"),
        saved="The research from all three angles (28 sections read, 19 findings) is saved.",
        next_step="Start the draft again. You do not need to re-enter the request.",
    )),
}

# ---------------------------------------------------------------- write

def dump(path: Path, model) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(model.model_dump(), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def file_name(section_id: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]", "_", section_id)


if __name__ == "__main__":
    for old in (HERE / "sections").rglob("*.json"):
        old.unlink()
    dump(HERE / "draft-new-procedure.json", draft)
    for section in SECTIONS.values():
        dump(HERE / "sections" / section.source_id / f"{file_name(section.section_id)}.json", section)
    for state, run_status in STATUSES.items():
        dump(HERE / f"status-{state}.json", run_status)
    print(f"blocks {len(draft.blocks())}, citations {n_checked} ({n_verified} verified), "
          f"flags {len(draft.flags)}, section files {len(SECTIONS)}")
