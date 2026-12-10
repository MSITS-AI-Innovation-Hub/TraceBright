# Data

Sample and synthetic data only. This repository does not include real data; see [../docs/data-notes.md](../docs/data-notes.md).

| File | What it is |
|---|---|
| `library-sources.csv` | The 230 public sources the PoC's library was built from, with their official addresses, the date each was retrieved and its standing. The texts themselves are not included; `docs/data-notes.md` says how to rebuild them. |
| `synthetic/case-review-manual-SYNTHETIC.md` | A case review manual written by the team for testing. Not an agency document. |
| `synthetic/procedure-template.md` | The 12-section procedure template the drafts follow, written by the team. The library build reads both files (`--samples data/synthetic`). |
| `sample/sample-policy-SYNTHETIC.txt` | A made-up policy to try "Add document" on the Source library page. |

More sample data, used by the tests and the page's sample mode, is in `tests/fixtures/` (short sections of public law, the synthetic manual's sections, a sample draft and run statuses).
