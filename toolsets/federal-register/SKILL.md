---
name: federal-register
description: Use when you need a Federal Register rule, proposed rule or notice, for example a recent change to a federal regulation or an agency notice about a program.
---
# Federal Register

## Functions
1. `federal_register_search(query, since)` finds rules, proposed rules and notices by words. `since` is an optional date such as 2024-01-31. Results are not citable.
2. `federal_register_document(number)` reads the published text of one document by its document number, for example "2026-23987", and saves it.

## How to cite
Use the citation the tool shows, which is the Federal Register page citation. Example: 89 FR 40542. Name the section inside the document when you quote one, for example 89 FR 40542, § 441.302.

## Limits
- A proposed rule is not law. The status line says proposed; report it as proposed.
- A final rule may have been amended since it was published. The tool does not check.
- It does not give the codified regulation text. Use the regulation source for the current text.
- Long documents come back in pieces; call again with `start` to read the rest.
