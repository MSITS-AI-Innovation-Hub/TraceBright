---
name: mississippi-code
description: Use when you need Mississippi law, either an administrative rule from the Mississippi Administrative Code (for example Title 32 Part 21 for Rehabilitation) or a section of the Mississippi Code (for example 25-65-9).
---
# Mississippi Administrative Code and Mississippi Code

## Functions
1. `ms_admin_code(title, part, rule, refresh)` reads one rule, for example title 32, part 21, rule "1.1.4". Without a rule it lists the rules the library holds for that part. It reads the library first. With `refresh` true it downloads the Secretary of State PDF and saves the rule from it.
2. `ms_code_section(section)` reads one section of the Mississippi Code from the library, for example "25-65-9".

## How to cite
Use the citation the tool shows. Examples: Miss. Admin. Code, Title 32, Part 21, Rule 1.1.4 and Mississippi Code § 25-65-9.

## Limits
- The stored Mississippi Code text is the 2013 edition. The status line says old_edition. Report that the current text was not obtained.
- Some parts have been repealed, proposed or replaced. Read the status line and its note, especially for Title 32 Part 21 against Part 10.
- It cannot search. Use the library search to find the rule first.
- Some parts have no Secretary of State PDF address; refresh then falls back to the stored copy.
