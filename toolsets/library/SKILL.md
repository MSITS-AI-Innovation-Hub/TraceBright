---
name: library
description: Use when you need a law, rule, standard or MDRS practice document that is already stored in the TraceBright library. Always check here first.
---
# Stored library

The library holds the sources TraceBright has already collected and checked. Everything you cite must have been read from a source, and these tools read from stored text.

## Functions
1. `search_library(query, jurisdiction, kind)` finds sections by meaning and by words. It returns citations, references and short snippets, not full text. `jurisdiction` is one of federal, mississippi, mdrs, professional. `kind` is one of law, rule, guidance, standard, practice, manual, template.
2. `read_section(citation_or_ref, start)` returns the full exact text of one section with its status and retrieved date. Give a citation such as "34 CFR 361.47" or a reference such as "34-cfr-361#361.47". If nothing matches you get the three nearest citations; try one of them.
3. `list_source(source_id)` lists the sections of one source, for example "34-cfr-361", so you can see what else it holds.

## How to search
Ask in a full sentence, the way staff would ask the question ("How many days does the agency have to decide whether an applicant is eligible?"), not a few keywords. Always pass `jurisdiction` and `kind` for the kind of source you want, and search again with other filters for each other kind. Without filters, state rules and MDRS documents that restate a federal rule crowd out the federal text.

| You want | jurisdiction | kind |
|---|---|---|
| Federal regulations and statutes (CFR, U.S.C.) | federal | law |
| Federal Register rules | federal | rule |
| Federal guidance (RSA, CMS, OMB) | federal | guidance |
| GAO audit and internal control standards | federal | standard |
| Mississippi Code | mississippi | law |
| Mississippi Administrative Code | mississippi | rule |
| State Personnel Board manuals | mississippi | standard |
| Mississippi guidance (DFA, PEER) | mississippi | guidance |
| An MDRS manual or checklist | mdrs | manual |
| MDRS drafts of procedures | mdrs | practice |
| MDRS state plans and reports | mdrs | guidance |

## How to cite
Search first, then read the section, then quote only words you read. Cite by the citation the tool shows. Example: 34 CFR 361.47 (Record of services).

## Limits
- A search hit is not a reading. You cannot cite a section until `read_section` has returned it.
- Read the status line. A section marked old_edition, proposed, repealed or unknown must be reported with that status, never as current law.
- The library can be out of date. Use the official-site sources when the current text matters.
