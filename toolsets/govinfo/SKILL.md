---
name: govinfo
description: Use when you need a government publication from govinfo.gov that the other sources do not hold, such as a U.S. Code section or a GAO report, and a govinfo key is set up.
---
# govinfo.gov

## Functions
1. `govinfo_search(query, collection)` searches govinfo by words. `collection` is an optional code such as USCODE or GAOREPORTS. Results show a package id and sometimes a granule id. They are not citable.
2. `govinfo_document(package_id, granule_id)` reads the text of one document and saves it. Use the ids from the search result.

## How to cite
Use the citation the tool shows. Example: 29 U.S.C. 794 for a U.S. Code section. Other documents are cited by title and package id.

## Limits
- It needs a free govinfo key kept by the TraceBright team. If the tool says govinfo is not set up, use another source and do not retry.
- It reads one document or part at a time. A whole package is usually too large.
- Status is unknown for anything that is not the U.S. Code. Report it as such.
