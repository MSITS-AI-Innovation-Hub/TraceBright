"""Short citable names for agency guidance and other documents without their own citation form.

A citation is the name plus the place in the document: "RSA TAC-23-03, p. 4",
"CMS 1915(c) Technical Guide v3.7, Appendix G-1", "MS.0255.R07.00 waiver, Appendix G-1".
"""
import re

NAMES = {
    # federal/cms
    "1915-waiver-processing-tools-page": "CMS web page: 1915 Waiver Processing Tools for States",
    "1915c-appendices-i-j-documentation-checklist": "CMS 1915(c) Documenting Appendices I and J",
    "1915c-technical-guide-v3-7": "CMS 1915(c) Technical Guide v3.7",
    "cib-2014-03-12-1915c-quality-measures-reporting": "CMS Informational Bulletin of March 12, 2014 (1915(c) quality measures)",
    "hcbs-settings-exploratory-questions-non-residential": "CMS HCBS Exploratory Questions, Non-Residential Settings",
    "hcbs-settings-exploratory-questions-residential": "CMS HCBS Exploratory Questions, Residential Settings",
    "hcbs-settings-guidance-settings-that-isolate": "CMS Guidance on Settings That Have the Effect of Isolating",
    "hcbs-settings-questions-and-answers": "CMS HCBS Settings Questions and Answers",
    "hcbs-settings-regulatory-requirements-summary": "CMS Regulatory Requirements for HCBS Settings",
    "hcbs-settings-statewide-transition-plan-toolkit": "CMS Statewide Transition Plan Toolkit",
    "hcbs-settings-toolkit-page": "CMS web page: HCBS Settings Compliance Toolkit",
    "incident-management-101": "CMS Incident Management 101",
    "incident-management-recommendations": "CMS Incident Management Recommendations",
    "smd-22-003-hcbs-quality-measure-set": "CMS SMD# 22-003",
    # federal/omb
    "compliance-supplement-2025-part-3-compliance-requirements": "OMB 2025 Compliance Supplement, Part 3",
    "compliance-supplement-2025-part-4-ed-84.000-cross-cutting-section": "OMB 2025 Compliance Supplement, Part 4, ED 84.000",
    "compliance-supplement-2025-part-4-ed-84.126-vocational-rehabilitation": "OMB 2025 Compliance Supplement, Part 4, ED 84.126",
    "compliance-supplement-2025-part-4-hhs-93.778-medicaid-cluster": "OMB 2025 Compliance Supplement, Part 4, HHS 93.778",
    "compliance-supplement-2025-part-4-ssa-96.001-disability-insurance-ssi-cluster": "OMB 2025 Compliance Supplement, Part 4, SSA 96.001",
    "compliance-supplement-index-page": "OMB web page: Compliance Supplement",
    # federal/rsa-guidance
    "Client-Assistance-Program-page": "RSA web page: Client Assistance Program",
    "FAQ-2016-04-13-pre-employment-transition-services": "RSA FAQ on Pre-Employment Transition Services (4/13/2016)",
    "IL-OIB-program-assurances": "RSA IL-OIB Program Assurances",
    "IL-OIB-program-page": "RSA web page: IL-OIB Program",
    "RSA-7-OB-reporting-instructions": "RSA-7-OB Reporting Instructions",
    "RSA-911-policy-directive-and-version-history-page": "RSA web page: Case Service Report (RSA-911)",
    "RSA-monitoring-report-mississippi-FFY-2025": "RSA FFY 2025 Monitoring Report on MDRS",
    "RSA-section-107-letter-mississippi-pre-ets-FFY-2021": "RSA Section 107 Letter to MDRS on Pre-ETS (FY 2021)",
    "VR-monitoring-index-page": "RSA web page: VR Program Monitoring",
    "MTAG-FFY-2026-vr-monitoring-and-technical-assistance-guide": "RSA MTAG FFY 2026",
    "MTAG-FFY-2027-vr-monitoring-and-technical-assistance-guide": "RSA MTAG FFY 2027",
    # federal/ssa-poms (web pages)
    "oig-cooperative-disability-investigations": "SSA OIG web page: Cooperative Disability Investigations",
    "oig-report-fraud": "SSA OIG web page: Report Fraud",
    # mdrs-public
    "mdrs-annual-report-2023": "MDRS Annual Report 2023",
    "request-for-appeal-form-mdrs-vr-104-2025": "MDRS Request for Appeal, form MDRS-VR-104",
    "src-annual-report-2023": "Mississippi SRC 2023 Annual Report",
    "src-annual-report-2024": "Mississippi SRC 2024 Annual Report",
    "src-annual-report-2025": "Mississippi SRC 2025 Annual Report",
    "state-plan-2022-23-mod-vr-wioa-title-iv": "Mississippi VR State Plan PY 2022-2023 (Modification)",
    "state-plan-2024-27-vr-wioa-title-iv": "Mississippi VR State Plan PY 2024-2027",
    "vr-appeal-process-flyer-2025": "MDRS VR Appeal Process flyer (5/2025)",
    # mississippi
    "lbo-strategic-plan-mdrs-fy2026-2030": "LBO MDRS Strategic Plan FY 2026-2030",
    "lbo-strategic-plan-mdrs-fy2028-2032": "LBO MDRS Strategic Plan FY 2028-2032",
    "il-waiver-ms0255-r07-00-approved-2023": "MS.0255.R07.00 waiver",
    "tbi-sci-waiver-ms0366-r05-00-approved-2023": "MS.0366.R05.00 waiver",
    "peer-report-348-accountability-assessment-mdrs-1996": "PEER Report #348 (1996)",
    "peer-report-480-review-of-rehabilitation-services-2005": "PEER Report #480 (2005)",
    "peer-report-721-disability-determination-services-mdrs-2025": "PEER Report #721 (2025)",
    "ago-medicaid-fraud-control-unit": "Mississippi Attorney General web page: Medicaid Fraud Control Unit",
    "ethics-commission-home": "Mississippi Ethics Commission web page",
    "mdhs-adult-protective-services": "MDHS web page: Adult Protective Services",
    "report-fraud": "Mississippi State Auditor web page: Report Fraud",
}

RSA_CODE = re.compile(r"^(DCL|TAC|FAQ|PD|IM)-(\d{2})-(\d{2})")


def name_for(stem: str, source_line: str) -> str:
    if stem in NAMES:
        return NAMES[stem]
    if match := RSA_CODE.match(stem):
        kind, year, number = match.groups()
        if kind in ("PD", "IM"):
            return f"RSA-{kind}-{year}-{number}"
        return f"RSA {kind}-{year}-{number}"
    if match := re.match(r"^(\d{2})-(\d{2})-(\d{2})-", stem):
        return "DFA MAAPP " + ".".join(match.groups())
    if match := re.match(r"^ic-assessment-tool-section-(\d+)-", stem):
        return f"DFA Internal Control Assessment Tool, Section {match.group(1)}"
    return source_line.split(",")[0].strip()


def id_for(stem: str, folder: str) -> str:
    """A short source id: the agency code where the file has one, else the file name."""
    stem_l = stem.lower()
    if match := RSA_CODE.match(stem):
        return "rsa-" + "-".join(g.lower() for g in match.groups())
    if stem.startswith("MTAG-FFY-"):
        return "rsa-mtag-ffy-" + stem.split("-")[2]
    if match := re.match(r"^(\d{2})-(\d{2})-(\d{2})-", stem):
        return "dfa-maapp-" + "-".join(match.groups())
    if match := re.match(r"^ic-assessment-tool-section-(\d+)-", stem):
        return f"dfa-ic-assessment-tool-{match.group(1)}"
    prefixes = {
        "cms": "cms-", "omb": "omb-", "rsa-guidance": "rsa-", "ssa-poms": "ssa-", "mdrs-public": "mdrs-",
        "lbo": "", "medicaid": "medicaid-", "peer": "", "reporting-routes": "ms-", "state-auditor": "ms-auditor-",
    }
    prefix = prefixes.get(folder, "")
    stem_l = re.sub(r"^rsa-", "", stem_l) if prefix == "rsa-" else stem_l
    return prefix + stem_l
