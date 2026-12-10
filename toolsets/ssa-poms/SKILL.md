---
name: ssa-poms
description: Use when you need Social Security Administration guidance from the Program Operations Manual System (POMS), such as DI 30001.001 on disability determination quality assurance.
---
# SSA POMS

## Functions
1. `poms_section(reference, refresh)` reads one POMS section by its reference, such as "DI 30001.001". The prefix is DI, GN, RS or SI. It uses the stored copy when the library has it. With `refresh` true it fetches the official page instead.

## How to cite
Use the citation the tool shows. Example: POMS DI 30001.001 (Disability Determination Services (DDS) Quality Assurance System).

## Limits
- POMS is agency guidance, not law. Say so when you cite it.
- POMS changes often. The status line shows the page date; mention it.
- It reads one section at a time and cannot search. Use the library search to find the reference first.
- A reference with no section part, such as "DI 30001", returns the subchapter contents page.
- Other prefixes are not supported.
