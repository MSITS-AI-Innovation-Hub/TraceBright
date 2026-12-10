# TraceBright

## Overview

This repository contains the code and documentation for an Artificial Intelligence Innovation Hub Proof of Concept focused on audit procedures that are written in many different shapes and are hard to trace to the rules behind them. The PoC was developed to explore whether AI agents, checked by ordinary code, could help the Office of Program Integrity of the Mississippi Department of Rehabilitation Services (MDRS) draft each procedure in one 12-section template, with every quoted source found word for word in stored text before staff see it. The project demonstrates feasibility within a limited prototype environment and is not a production-ready solution.

A staff member picks a procedure or types one sentence. TraceBright searches a library of public law, rules and standards, plans the research, has several model agents read and quote the sources, writes the draft section by section, and then code checks every quote against the stored text. Anything it cannot find is marked for staff. Staff decide the open items, edit (every edit is checked again), finalize and download a Word file. Nothing is final until a person finalizes it.

Built by Abhishek Ray and Abhiyan Poudel (The University of Southern Mississippi) for the Mississippi AI Innovation Hub, autumn 2026.

## Agency Problem

The Office of Program Integrity audits how MDRS programs follow their procedures, but its own procedures were written by different people at different times. They differ in structure, terms, how they cite authority and how they are documented. Every step should rest on a federal or state law or rule, an agency policy or an audit standard, and those sources change. That makes compliance harder to show, audits harder to prepare and knowledge harder to hand on. Drafting from many long sources is work language models do quickly, but they can invent or misquote citations, so the question was whether code checks could make AI drafts traceable enough for staff to review.

## PoC Scope and Demonstrated Capabilities

What the repository contains: the drafting engine, the API, the web page, the Word export, the scripts that build the source library from official sources, the AWS deployment and teardown scripts, the evaluation scripts, the tests, and sample and synthetic data. It does not contain the library itself, the agency's documents or any saved draft (see [Data Notes](#data-notes)).

What the PoC demonstrated, on the Hub's AWS sandbox account in November 2026 (details and the basis of each figure in [docs/testing.md](docs/testing.md)):

- Drafting a procedure in the 12-section template from one sentence: 19 of 19 drafts in the default mode ended ready.
- Every quote checked by code against stored text: no quote marked "found" failed a later word-for-word re-check in the drafts measured.
- Missing, outdated and conflicting references raised for staff (conflicts are raised by the writer model and were sometimes missed).
- A staff edit checked again on save, and finalized edits reused as "agency practice" in later drafts of the same procedure, never as law.
- A Word download with numbered citations and the quoted words at the back.
- A run that keeps going when an official site is down, saying which stored copy it used.
- Two modes (Professional and Expert), on newer Claude models through an outside provider or on Amazon Bedrock.

Not demonstrated: use by agency staff, a staff judgement of format or accuracy, time saved against drafting by hand.

## Architecture Overview

![TraceBright architecture](docs/images/architecture.png)

The page (React, on AWS Amplify Hosting) calls an API on AWS Lambda, which checks a shared access key and starts the draft on Amazon Bedrock AgentCore Runtime, where the engine runs (Python, Strands Agents). In one draft, code runs 12 searches of the library, a lead agent plans the research, researchers read sections in parallel and hand back exact quotes that code checks before accepting, six writers write groups of sections that code checks as they land, and a last pass edits and checks everything again. The library, drafts, run records and lessons are kept in a private S3 bucket; a Bedrock Knowledge Base gives search by meaning.

By default the models are newer Claude models reached through **OpenRouter, an outside provider**; a switch in Settings makes the same drafts on Amazon Bedrock inside the AWS account. On the outside route the text a draft reads is sent to that provider. More, with the agent roles, their boundaries and the human checkpoints: [docs/architecture.md](docs/architecture.md).

The PoC ran only in the Hub's sandbox AWS account (us-east-1), behind one shared access key. It was never connected to agency systems.

## Repository Structure

The application keeps the folder layout it was built and tested in (Python packages import each other by their top-level names). [docs/architecture.md](docs/architecture.md) maps these folders to the Hub's structure for agentic PoCs.

| Folder | What it holds |
|---|---|
| `agents/` | The drafting engine: the lead, researchers, writers, editor and claim check, the pipeline that runs them, their prompts (`playbooks/`, `rules.md`) |
| `toolsets/` | The agents' tools, one folder per kind of source (library search, eCFR, U.S. Code, Mississippi Code, POMS, standards, Federal Register, GovInfo, web search) |
| `checks/` | Code that checks a draft: every quote, every named authority, automatic flags, staff edits |
| `core/` | Shared data formats and settings: sources, drafts, runs, errors, modes, prices |
| `api/` | The API: one Lambda handler, its routes, and a local server for running on your own computer |
| `web/` | The page (React and TypeScript), with a sample mode that needs no server |
| `export/` | The Word file |
| `memory/` | Lessons from staff edits, matched to later drafts |
| `library_build/` | Turns the library's text files into sections, builds the Knowledge Base files, refreshes sources from official sites |
| `infra/` | Deploy and teardown for AWS (boto3 scripts), with what was learned deploying them |
| `eval/` | Evaluation scripts: scoring drafts against answer keys, search quality, speed |
| `tests/` | Python tests, test fixtures and end-to-end scenarios |
| `data/` | The list of library sources and their official addresses, synthetic sources, a sample document |
| `demos/` | Screenshots taken in sample mode, and sample prompts |
| `docs/` | Architecture, setup, testing, data notes, limitations, security notes, handoff |

## Setup

Prerequisites: Python 3.12, Node.js 20.19 or later with npm, git. No AWS account and no keys are needed for the tests and the sample mode.

```sh
git clone https://github.com/MSITS-AI-Innovation-Hub/TraceBright.git
cd TraceBright
python3.12 -m venv .venv
.venv/bin/pip install -e ".[agents,dev]"
.venv/bin/python -m pytest                 # Python tests; nothing calls AWS or the internet

cd web
npm ci
npm run typecheck
npx vitest run --maxWorkers=3              # the page's tests
npm run dev:samples                        # the page in sample mode: http://localhost:5180, access key "sample"
```

Full steps, the optional local API, deployment to an AWS sandbox and known setup limits: [docs/setup.md](docs/setup.md). The project is **partly reproducible without data**: the tests and the page in sample mode run on any computer; making real drafts needs the library (rebuilt from official sources) and access to the models.

## Configuration

Every setting the code reads is listed, without values, in [.env.example](.env.example). Nothing reads that file for you: settings come from the environment, and in the cloud `infra/deploy.py` sets them on the Lambda function and the runtime. Secrets are never kept in files: the access key is created by deploy and kept in AWS Systems Manager Parameter Store, the OpenRouter key in AWS Secrets Manager, and AWS access comes from your own SSO profile. Sample mode needs no settings at all.

## Data Notes

This repository does not include real data. Any included datasets are placeholder samples or illustrative only.

- **Included:** short excerpts of public law used as test fixtures, a synthetic case review manual, the team's procedure template, a short sample list of procedures, a team-written sample draft, and the list of the library's 230 public sources with their official addresses (`data/library-sources.csv`).
- **Not included:** the library's texts (rebuild them from the official addresses), the agency's working papers and its list of procedures, saved drafts, run records, lessons and evaluation outputs.
- **Sent outside:** on the default route the request and the passages a draft reads go to OpenRouter; in the PoC's deployment, so did the agency's working papers, lessons and documents staff added.

More, and how to rebuild the library: [docs/data-notes.md](docs/data-notes.md).

## Usage

Sample mode (`npm run dev:samples` in `web/`, access key `sample`) shows the whole workflow with made-up data: pick a procedure on Procedures or type a request on Home, watch the run screen, open the report with the quotes beside each part, decide open items, edit, finalize and download Word. Add `?speed=4` to the page address to make a sample draft run four times faster. Sample requests are in [demos/sample-prompts/](demos/sample-prompts/README.md); captioned screenshots in [demos/screenshots/](demos/screenshots/README.md).

With a built library and model access, the same page runs against the local API (`python -m api.local`) or the deployed one; see [docs/setup.md](docs/setup.md).

## Testing and Evaluation

- **Automated tests:** about 1,300 Python tests (no AWS or internet; tests that call them are marked `live` and skipped by default) and about 340 tests of the page, plus browser tests in `web/e2e/`. Exact commands and results: [docs/testing.md](docs/testing.md).
- **Evaluation** (November 2026, on the deployed sandbox, team-written answer keys for two test requests): in the default mode (Professional, Claude Haiku 5.5 throughout) drafts took a median of about 113 seconds and cost about 7 US cents at list prices over 19 drafts, and three drafts included 91%, 93% and 96% of the authorities in the key. Every draft measured ended ready, and no quote marked "found" failed the re-check. Other modes, and the basis of each number: [docs/testing.md](docs/testing.md).
- **Not measured:** no agency staff member used the tool or judged a draft, so the brief's format and accuracy targets, and time saved, were not measured.

## Limitations

This PoC was developed within a limited timeline and controlled environment. It may contain simplified workflows, mock integrations, limited testing coverage, and prototype user interfaces. In particular: one shared access key and no user accounts; no staff evaluation; conflicts between sources are raised by a model and were sometimes missed; the library is refreshed by hand; the default models are reached through an outside provider. The full list: [docs/limitations.md](docs/limitations.md). Security notes: [docs/security-notes.md](docs/security-notes.md).

## Disclaimer

This repository contains code and supporting materials developed as part of a Mississippi Artificial Intelligence Innovation Hub Proof of Concept project. The contents are provided for prototype demonstration purposes. They are not production ready by default and may include simplified workflows, incomplete security guardrails, placeholder integrations, or reduced controls appropriate only for a Proof-of-Concept environment.

The drafts TraceBright produces are advisory. A quote marked "found" means its words are in the cited section, not that the step is right. Do not use this repository with production data or in production environments without additional architecture, security, privacy, testing and stakeholder review.

## License

MIT License; see [LICENSE](LICENSE). The public law and rules the library is built from belong to their publishers and are not included here. The fonts the page uses (Literata and Public Sans, through Fontsource) are under the SIL Open Font License.

## Contributors

- Abhishek Ray: project lead and primary developer
- Abhiyan Poudel: AI workflow and development

The Office of Program Integrity of the Mississippi Department of Rehabilitation Services was the agency partner, through the Mississippi AI Innovation Hub (Mississippi Department of Information Technology Services). Handoff notes for anyone continuing the work: [docs/handoff.md](docs/handoff.md).
