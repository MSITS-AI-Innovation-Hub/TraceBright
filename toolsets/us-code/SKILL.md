---
name: us-code
description: Use when you need a section of the United States Code (federal statute), for example 29 U.S.C. 722 in the Rehabilitation Act.
---
# United States Code

## Functions
1. `usc_section(title, section)` returns one section of the U.S. Code. It uses the stored library text when it has the section, and otherwise saves the official copy from govinfo.gov.

## How to cite
Use the citation the tool shows. Example: 29 U.S.C. 722 (Eligibility and individualized plans). Quote only words from the text the tool returned.

## Limits
- It reads one section at a time and cannot search by topic. Use the library search to find which section you need.
- The govinfo copy is the latest published edition of the Code; amendments since then may be missing. Report the edition and date in the status line.
- It does not cover regulations or state law.
