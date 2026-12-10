# Testing and evaluation

Two kinds of evidence: the automated tests in this repository, which anyone can run, and the evaluation of real drafts made on the Hub's sandbox AWS account in November 2026, which needs the library and model access.

## The automated tests

| Suite | Command | What it covers |
|---|---|---|
| Python | `.venv/bin/python -m pytest` | Data formats, the library parsers, the citation check and every other check, the agents with a scripted model (no model calls), the API routes on local files, lessons, the Word file, deploy packaging, and 112 end-to-end scenario tests in `tests/scenarios/` (failures, misuse, concurrency, data rules) |
| Python, live | `.venv/bin/python -m pytest -m live` | Calls AWS and official sites; needs credentials. Not run for this copy. |
| The page | `npx vitest run --maxWorkers=3` (in `web/`) | Screens, the sample server, the report, the run screen, caching, the Word preview |
| Types | `npm run typecheck` (in `web/`) | TypeScript, strict |
| Browser | `npx playwright test` (in `web/`, after `npx playwright install chromium`) | A walkthrough, accessibility (axe), layout at several sizes, and screenshots, all in sample mode |

### Tests skipped in this copy

The public copy does not include the library ([data-notes.md](data-notes.md)), so tests that compare against it are skipped with the reason "needs the public library". They run again once the library is built at `library/`:

- `tests/test_parsers.py`: `test_the_library_is_there`, `test_section_text_is_the_sources_own_words` (one case for each library file, so none here), `test_34_cfr_361_has_133_sections_with_the_right_headings`, `test_361_4_and_361_41_and_361_410_are_different_sections`, `test_status_comes_from_the_status_line`, `test_citation_formats`, and `test_the_sample_sections_match_the_library` for the sample sections cut from public law (the synthetic ones still run). `test_every_file_parses_and_keeps_its_text` runs on the two synthetic files only.
- `tests/test_split.py`: `test_the_summary_lists_each_source_and_a_total`, `test_find_by_citation_on_the_built_store`, `test_every_section_has_its_own_file_and_citation`, `test_knowledge_base_files_are_small_and_carry_the_citation`, `test_running_twice_gives_identical_output`.
- `tests/test_kb.py`: one test of the built library, and `tests/test_toolset_mississippi_code.py`: one test of the library's addresses (both skipped already when the library has not been built).
- `tests/test_word.py`: one test that opens the Word file in LibreOffice, when LibreOffice is not installed.

Tests changed for the public copy: the test of the packaged procedure list checks its shape, not the agency's 17 procedures; the test of the agency papers' short ids uses made-up file names; one lesson test uses a procedure of the sample list; two test sentences were reworded so that no agency text is published. No test was dropped.

### Known failures

- `web/e2e/screenshots.spec.ts`, "asking", at both sizes: it waits for "No drafts yet" after clearing the sample drafts and times out. It fails the same way in the team's working copy; the screenshots before that step are taken.
- `tests/test_mdrs_draft.py::test_load_private_refuses_a_folder_git_would_commit` fails outside a git checkout (for example in a downloaded ZIP), because it asks git whether a folder is ignored.

## The stranger test

Done on 29 November 2026, the way a stranger would, with no AWS account, no keys and no model calls: a `git clone` of this repository as published (to a local copy standing in for the Hub's repository), on macOS (Apple silicon) with Python 3.12.12, Node.js 20.19.6 and npm 10.8.2. AWS was switched off for the whole run (`AWS_CONFIG_FILE=/dev/null AWS_SHARED_CREDENTIALS_FILE=/dev/null AWS_EC2_METADATA_DISABLED=true`, no `AWS_PROFILE`), so any call to AWS would have failed. The commands are those in [setup.md](setup.md):

| Step | Command | Result |
|---|---|---|
| Install | `python3.12 -m venv .venv` and `.venv/bin/pip install -e ".[agents,dev]"` | Installed (26 s) |
| Python tests | `.venv/bin/python -m pytest` | **1305 passed, 60 skipped, 16 deselected** (the `live` tests), 0 failed, in 2 min 1 s. The 60 skipped: 58 need the library, 1 needs the built library, 1 needs the library's addresses. |
| Page install | `cd web && npm ci` | 123 packages added, 0 vulnerabilities reported |
| Types | `npm run typecheck` | No errors |
| Page tests | `npx vitest run --maxWorkers=3` | **36 files, 342 tests passed** |
| Sample build | `VITE_USE_SAMPLES=1 npm run build` | Built |
| Serve it | `npx vite preview --port 4173` | The page answered (HTTP 200); in Chromium (Playwright), the access key `sample` opened Home ("What procedure do you need?"); no request left localhost |
| Dev server | `npm run dev:samples` | The same, on http://localhost:5180 |
| Clean tree | `git status` | Nothing to commit: everything the steps made (`.venv`, `node_modules`, `dist`, `build`, `runs-local`) is git-ignored |
| Local API (optional, step 5) | `library_build.split` on the two synthetic sources, then `python -m api.local --library build/library --data runs-local --keyword-search --key local-test` | 2 sources, 37 sections built; the API refused a call without the key (401) and listed the sources and the sample procedures with it; it allowed the page from port 5173 and not from 5180; the page on 5173 (`VITE_API_URL=http://localhost:8787 npx vite --port 5173`) opened Home with the key. No draft was started (that calls a model). |

The screenshot suite (`npx playwright test --project=screenshots`) was run once on this copy, to take the pictures in `demos/screenshots/`: 18 passed and the two "asking" tests failed as described under Known failures. Not run for this copy: the `live` tests, the other browser suites in `web/e2e/`, real drafts, the library rebuild, and the deploy and teardown scripts.

## The evaluation (November 2026)

Real drafts made through the deployed API on the Hub's sandbox account (`eval/run_samples.py start`), scored by code against two team-written answer keys (`eval/run_samples.py score`, `eval/answer_keys.json`). The two graded requests are the same request for a routine case review procedure: run 1 as a new procedure, run 2 with the agency's own working paper on case reviews in the library. Each draft was also re-checked word for word afterwards, and read once by a model (Claude Opus 4.5, `eval/reader_prompt.md`, `eval/bench.py`).

| Mode | Models (roles) | Cost a draft | Time a draft | Authorities in the key included | Main open points raised (of 3) | Drafts behind the figures |
|---|---|---|---|---|---|---|
| Professional (the default) | Claude Haiku 5.5 in every role, through OpenRouter | 0.07 USD (median) | 113 s (median) | 91% (run 1), 93% (run 2); a later run 2 draft 96% | 3; 2 in one run 2 draft | 19 drafts (the 17 procedures and the 2 test requests); also 17 drafts of the procedures read by the model reader |
| Expert | Sonnet 5.5 plans and writes, Haiku 5.5 researches, through OpenRouter | 0.53 USD | 84 s | 100% (run 2), 96% (run 1) | 2 (run 2), 3 (run 1) | 1, and one more as a check |
| Professional on AWS models | Opus 4.5 plans, Haiku 4.5 researches, Sonnet 4.5 writes, on Amazon Bedrock | 0.85 USD | 91 s | 87%, 93%; a later run 2 draft 89% | 3 | 2, and one more as a check |
| Expert on AWS models | Opus 4.5 plans and writes, Sonnet 4.5 researches, on Amazon Bedrock | 1.50 USD (median) | 127 s (median) | 91% to 96% | 3 | 6 |

How to read it:

- **Every draft measured ended ready**, and **no quote marked "found" failed the later word-for-word re-check** (for example 163 of 163 citations in one draft made on the live site).
- The team's gates were 90% of the key's authorities in every draft and all three main open points. Professional on AWS models missed the 90% gate in two of its three drafts; the two modes on the newer models each left out one main open point (which of two state rule sets is in force) in one run 2 draft. Every draft missed one licensed standard whose text the library does not hold.
- **The model reader** (1 to 10) gave Professional drafts 7 for grounded and 6.5 for usable on the two test requests, against the team's targets of 7 and 6.5, and 6.3 and 5.3 on the 17 procedures.
- **Thin figures:** Expert rests on one draft and Professional on AWS models on two. They do not rank the modes.
- Costs are estimates at list prices (`core/prices.py`); for the newer models they matched what OpenRouter reported to a tenth of a cent. Times run from the request to a ready draft. The figures the page shows are in `core/modes.py` (`MEASURED`).
- **The keys were written by the team and used while tuning**, not held out, and no agency staff judged a draft. Run 2 needs the agency's paper, which is not in this copy, so this evaluation cannot be repeated exactly from this repository.

Other checks made on the deployed sandbox: with eCFR made unreachable (`TB_BLOCK_SITES`), a draft finished from the stored copy and named the site; a finalized staff edit was used in the next draft of the same procedure and labelled practice; a document added by staff (a made-up policy) was quoted by the next draft, all its citations found, and no longer cited after it was removed; a scripted browser test did five new-user tasks from request to Word download.
