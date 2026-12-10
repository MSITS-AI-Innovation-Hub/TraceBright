# Data notes

This repository does not include real data. Any included datasets are placeholder samples or illustrative only.

## What is included

| What | Where | What it is |
|---|---|---|
| Sample sections of public law | `tests/fixtures/sections/` | 34 CFR Part 361 (seven sections), one rule of Title 32 Part 21 of the Mississippi Administrative Code, two sections of the Mississippi Internal Audit Act (Miss. Code § 25-65), cut from the official texts; and the synthetic manual's sections. The tests and the page's sample mode use them. |
| A synthetic case review manual | `data/synthetic/case-review-manual-SYNTHETIC.md`, `tests/fixtures/sections/crm-synthetic/` | Written by the team for testing. It is not an agency document; every section is marked synthetic. |
| The procedure template | `data/synthetic/procedure-template.md`, `agents/playbooks/template.md` | The 12-section template the drafts follow, written by the team. |
| A sample draft and run statuses | `tests/fixtures/draft-new-procedure.json`, `tests/fixtures/status-*.json` | A team-written draft of a routine case review procedure, citing only the sample sections above; one made-up run status for each stage. |
| Sample lists | `api/procedures.json`, `api/gaps.json`, `web/src/api/samples.ts` | Made-up procedures and library gaps, so the screens have something to show. The agency's own list of procedures is not published. |
| A listing of the library | `web/src/test/fixtures/library-live.json` | Titles, dates and section counts of the PoC's library (no text), for the page's tests. The five agency working papers in it are renamed "MDRS working paper 1 to 5 (not published)". |
| The library's sources | `data/library-sources.csv` | The 230 public sources the library was built from: file name, title, official address, date retrieved and standing. |
| A synthetic document to add | `data/sample/sample-policy-SYNTHETIC.txt` | A made-up policy for trying "Add document" in the Source library. |
| Evaluation inputs | `eval/answer_keys.json`, `eval/search_questions.json`, `eval/reader_prompt.md` | Team-written answer keys for two test requests, search questions, and the prompt given to the model that read drafts. |

## What is not included

- **The library's texts.** About 2.5 million words of public law, rules and standards from federal and Mississippi government sites, the GAO, the State Personnel Board and MDRS's own public reports. They are public, but the Hub's guide says not to publish a solution with data, so only the list of sources and their addresses is here.
- **The agency's documents.** MDRS gave the team five internal working papers through the Hub. They stay private, as does the agency's list of procedures.
- **Anything the running app made:** drafts, run records, lessons from staff edits, documents staff added, evaluation outputs and logs. They may quote agency papers.
- **Licensed text:** the IIA standards are licensed, so the library held only their index.

## Rebuilding the library

The library was collected from the official addresses in `data/library-sources.csv`, by hand and with fetching tools, on 26 November 2026. There is no single script that fetches all of it: several state sites refuse automated tools. To rebuild it:

1. Make a folder `library/` at the top of the repository (git-ignored) with the same sub-folders as the `file` column, and save each source's text there from its address. Each file starts with header lines the parsers read: `Source:`, `URL:`, `Retrieved:` and `Status:`, then a blank line and the text. Phone numbers and personal contact details were replaced with `[phone removed]` and `[personal contact removed]`.
2. Refresh the 48 sources that have a machine-readable official copy (eCFR parts, SSA POMS sections, Secretary of State rule PDFs) from their sites: `.venv/bin/python -m library_build.refresh --library library --no-publish` (`library_build/refresh_addresses.json` lists them). It updates files that already exist; it does not create them. Without `--no-publish` it also uploads the changes to the AWS data bucket and starts a Knowledge Base sync.
3. Cut the library into sections and write the Knowledge Base files: `.venv/bin/python -m library_build.split --library library --out build/library --samples data/synthetic`.
4. Run the tests again: the library tests skipped before now run against your copy.

The parsers check that each file's sections keep at least 98% of its words; a file that does not is reported.

## Agency documents, kept apart

An agency's own working papers are loaded into a separate store (`python -m library_build.load_private --out build/private --source <folder of .docx files>`), which refuses to write to a folder git would commit, and in the cloud into a separate folder of the data bucket. Drafts label them agency practice, never law. Documents staff add through the page are kept in their own folder (`added/`) and are quoted under the same check as any source.

## Where the models run, and what is sent to them

By default the drafts are made with newer Claude models reached through **OpenRouter, an outside model provider**; a switch in Settings makes them on Amazon Bedrock inside the AWS account instead. On the outside route, the request and every passage a draft reads are sent to the provider. The agency's working papers, the lessons and the documents staff add are sent too only when the deployment says `TB_OUTSIDE_MDRS_DOCS=send`. **The PoC's deployment did, so the text of MDRS working papers and of documents staff added was sent to OpenRouter during the PoC.** Whether to allow this is for the agency and the Hub to decide before any further use; with the default setting, or with outside models off, it does not happen.

## Data the deployed app keeps

In the S3 data bucket (private, versioned, encrypted, HTTPS only): `library/` and `kb/` (the public library), `private/` (agency papers), `added/` and `added-removed/` (documents staff added and removed; removed ones are kept so older drafts keep their words), `runs/` (each draft's request, status, timeline, draft and final version), `lessons/`, `settings/`, `stats/`, `cache/` and `model-limits/`. Nothing is deleted by the app; `infra/teardown.py` deletes the bucket.
