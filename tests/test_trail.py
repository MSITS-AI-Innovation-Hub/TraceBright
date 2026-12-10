from agents import trail
from core.draft import Finding
from tests.fakeweb import load_fixture_sections, make_run


def finding(ref, quote, n=1):
    return Finding(finding_id=f"f-{n:02d}", angle="Manual", point="p", section_ref=ref, quote=quote)


def test_sections_a_quote_names_as_authority_are_found_once_and_only_when_held(tmp_path):
    run = make_run(tmp_path, load_fixture_sections())
    found = [
        finding("crm-synthetic#CRM-1.1", "CRM-1.1 Does the file hold the signed application? Authority: Miss. Admin. Code, "
                "Title 32, Part 21, Rule 1.1.4; 34 CFR 361.41(b)(2)(i)", 1),
        finding("crm-synthetic#CRM-2.1", "Was eligibility decided within 60 days? Authority: 34 CFR 361.41(b)(1)", 2),
        finding("crm-synthetic#CRM-9.9", "Authority: 34 C.F.R. § 361.47(a)(7) and 99 CFR 1.2 and Mississippi Code § 25-65-9", 3),
        finding("34-cfr-361#361.47", "must maintain for each applicant and eligible individual a record of services", 4),
    ]
    refs = [s.ref for s in trail.pointed_to(found, run.store)]
    assert refs == ["ms-admin-code-32-21#1.1.4", "34-cfr-361#361.41", "ms-code-25-65#25-65-9"]
    assert trail.pointed_to(found, run.store, limit=1)[0].ref == "ms-admin-code-32-21#1.1.4"


def test_the_follow_up_angle_names_each_section_by_citation_and_ref(tmp_path):
    run = make_run(tmp_path, load_fixture_sections())
    angle = trail.follow_up_angle([run.store.get("34-cfr-361#361.41")])
    assert angle.name == trail.ANGLE_NAME and angle.toolsets == ["library"]
    assert "34 CFR 361.41" in angle.question and "34-cfr-361#361.41" in angle.question


def test_more_than_five_sections_are_shared_between_two_follow_up_angles(tmp_path):
    run = make_run(tmp_path, load_fixture_sections())
    sections = [run.store.get(f"34-cfr-361#361.{n}") for n in ("12", "41", "42", "43", "45", "47")]
    angles = trail.follow_up_angles(sections)
    assert [a.name for a, _ in angles] == [trail.ANGLE_NAME, f"{trail.ANGLE_NAME} (2)"]
    assert "361.12" in angles[0][0].question and "361.43" in angles[1][0].question and "361.47" in angles[1][0].question
    assert [[s.ref for s in read] for _, read in angles] == [[s.ref for s in sections[:3]], [s.ref for s in sections[3:]]]
    assert len(trail.follow_up_angles(sections[:5])) == 1
    assert trail.follow_up_angles(sections[:2], start=2)[0][0].name == f"{trail.ANGLE_NAME} (3)"
    assert trail.follow_up_angles([]) == []


def test_sections_named_in_the_text_read_are_followed_up_with_the_section_that_names_them(tmp_path):
    run = make_run(tmp_path, load_fixture_sections())
    item = run.store.get("crm-synthetic#CRM-2.1")
    record = run.store.get("34-cfr-361#361.47")
    pointed = trail.pointed_from([item, record], run.store, known={item.ref, record.ref})
    assert [(section.ref, citing.ref) for section, citing in pointed][0] == ("34-cfr-361#361.41", "crm-synthetic#CRM-2.1")
    assert all(section.ref not in (item.ref, record.ref) for section, _ in pointed)
    assert trail.pointed_from([item], run.store, known={item.ref, "34-cfr-361#361.41"}) == []
    angle, read = trail.follow_up_angles(pointed[:1])[0]
    assert "34 CFR 361.41 (ref 34-cfr-361#361.41, named by Program Evaluation OVR/OVRB Case Review Manual, CRM-2.1)" \
        in angle.question
    assert [s.ref for s in read] == ["34-cfr-361#361.41"]


def test_a_section_somebody_is_already_reading_is_not_followed_up_from_a_quote(tmp_path):
    run = make_run(tmp_path, load_fixture_sections())
    found = [finding("crm-synthetic#CRM-2.1", "Was eligibility decided within 60 days? Authority: 34 CFR 361.41(b)(1)")]
    assert [s.ref for s in trail.pointed_to(found, run.store)] == ["34-cfr-361#361.41"]
    assert trail.pointed_to(found, run.store, known={"34-cfr-361#361.41"}) == []
