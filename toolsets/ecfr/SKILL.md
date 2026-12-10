---
name: ecfr
description: Use when you need the current official text of a federal regulation section in the Code of Federal Regulations, for example 34 CFR 361.47, or need to find CFR sections on a topic.
---
# eCFR (Code of Federal Regulations)

## Functions
1. `ecfr_section(title, section)` fetches the current official text of one section from the eCFR, for example title 34, section "361.47". If the stored library copy differs, the current text is saved and the answer says the stored copy may be out of date; report that to the lead.
2. `ecfr_search(query, title)` finds current sections by words. Its results are not citable. Read a section with `ecfr_section` before you cite it.

## How to cite
Use the citation the tool shows. Example: 34 CFR 361.47 (Record of services). Quote only words from the text the tool returned.

## Limits
- It covers regulations only, not statutes, guidance or state rules.
- It gives the current text, not an earlier version.
- Appendices and whole parts are not supported; ask for one section at a time.
- Long sections come back in pieces; call again with `start` to read the rest.
