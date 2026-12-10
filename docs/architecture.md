# Architecture

TraceBright as released: a web page, an API, an agent runtime, the models, and the data it reads and keeps. The diagram matches the code in this repository and the PoC's deployment in the Hub's AWS sandbox account in November 2026.

![TraceBright architecture](images/architecture.png)

Source of the diagram: [images/architecture.mmd](images/architecture.mmd) (Mermaid), drawn as [images/architecture.svg](images/architecture.svg) and [images/architecture.png](images/architecture.png).

## Components

| Part | Where in the code | What it does | Runs on (in the PoC) |
|---|---|---|---|
| The page | `web/` | Asks for the access key; Home, Procedures, Drafts, Source library, Lessons, Methodology, Settings; the run screen; the report with the quotes beside each part; Word download | AWS Amplify Hosting (a static build, no server) |
| The API | `api/` | Checks the access key on every call; starts drafts; reads status, drafts, the library and lessons; saves edits and finalizes; adds documents to the library | AWS Lambda with a function URL |
| The engine | `agents/`, `toolsets/`, `checks/`, `memory/`, `export/` | Makes one draft from a request: searches, plan, research, writing, checks, last pass | Amazon Bedrock AgentCore Runtime (one session kept loaded) |
| The models | `agents/models.py`, `agents/openrouter.py`, `core/modes.py` | Two modes, Professional and Expert; one retry on the same model, then the draft stops with a plain reason | OpenRouter by default, or Amazon Bedrock |
| The library | `library_build/`, `core/sources.py`, `core/search.py` | Public law, rules and standards cut into citable sections; search by meaning and by words | S3, and a Bedrock Knowledge Base on S3 Vectors with Nova embeddings |
| Run data | `core/runs.py`, `core/files.py` | Each draft's request, status, timeline, draft and final version; lessons; settings | A private S3 bucket (a local folder when run on your own computer) |
| Deployment | `infra/` | Creates, updates and deletes every resource above with boto3 | The developer's computer, with an AWS SSO profile |

The API reaches the runtime with a token from Amazon Cognito because the Hub account's organisation policy denies AgentCore calls from deployed roles; the same policy blocked AgentCore Memory and AgentCore web search, so lessons are kept in S3 and web search is off in the cloud (`infra/README.md`, "Organisation policy").

## Where the models run, and what is sent to them

By default the drafts are made with newer Claude models (Claude Haiku 5.5, and Sonnet 5.5 in Expert mode) reached through **OpenRouter, an outside model provider**, because those models were not available on Amazon Bedrock to the Hub's student accounts. A switch in Settings, "AWS models", makes the same two modes on Amazon Bedrock inside the AWS account (Claude Opus 4.5, Sonnet 4.5 and Haiku 4.5). The switch exists only when the deployment allows outside models (`TB_OUTSIDE_MODELS=allowed`); without that setting every draft is made on Bedrock.

On the outside route, the request, any notes, and the text of every passage the draft reads are sent to the model provider. Whether the agency's own working papers, the lessons from staff edits and the documents staff add to the library are sent too is a deployment setting, `TB_OUTSIDE_MDRS_DOCS`: by default they are left out of outside drafts (the draft says so), and with `send` they are included. **The PoC's deployment used `send`, so in the PoC the text of MDRS working papers and of documents staff added was sent to the model provider.** The page and the Word file name the models used, not the provider.

## How one draft is made

1. **Searches, by code.** Twelve searches of the library at once, one for each kind of source, and a recall of lessons from earlier staff edits of the same procedure (`agents/survey.py`).
2. **A plan, by the lead agent,** in one model turn: whether the agency already has a draft of this procedure, the lines of research, the sources to read whole, the lessons that apply (`agents/lead.py`).
3. **Research.** Code reads the sections each line of research needs into a researcher's prompt; five to eight researchers work at once. Each hands back findings with exact quotes; code checks each quote against the section and refuses any it cannot find word for word (`agents/reading.py`, `agents/researcher.py`, `agents/trail.py`).
4. **Writing.** Six writers write groups of the 12 sections from accepted findings only. Code checks each group (every quote, every number, every named law, the officer a source names, findings left out), sends it back once for a real problem, and shows it on the page as soon as it passes (`agents/writer.py`, `checks/`).
5. **Authority and staff review sections.** Code builds section 3 (Authority) from the checked citations; section 12 (For staff review) lists the open items.
6. **The last check.** Code removes parts that only repeat another section. In the newer-model modes an editor and a claim check read the draft and hand back edits only, which code applies only where no step, source or section is lost (`agents/editor.py`, `agents/claims.py`). Then code checks every citation again and raises its own doubts (`checks/review.py`, `checks/auto_flags.py`).
7. **Staff.** The draft ends ready, or failed with a plain reason (a draft that stops keeps what it had shown). Staff decide open items, edit, finalize and download Word (`api/run_routes.py`, `export/word.py`).

## Agent roles, boundaries and human approval points

| Role | Model or code | May | May not |
|---|---|---|---|
| Survey | Code | Search the library and recall lessons | Call a model |
| Lead | Model, one turn | Plan the research, pick sources and lessons | Write any part of the draft |
| Researchers | Model, in parallel | Read the sections code gives them, return findings with exact quotes | Cite text no tool showed them in this run; a quote code cannot find is refused |
| Writers | Model, six at once | Write their group of sections from accepted findings | Add numbers not in a cited quote; cite anything not accepted; a failed group is sent back once |
| Editor and claim check | Model (newer-model modes) | Propose edits | Change the draft directly: code applies an edit only if nothing is lost |
| Checks | Code | Decide whether every quote is found word for word, flag missing, outdated and conflicting references, re-check staff edits | Be overruled by a model |
| Staff | People | Decide every open item, edit any part, finalize, download | Finalize without the edits being checked again |

The rules every agent gets are in `agents/rules.md`; each role's instructions are in `agents/playbooks/`. Other boundaries kept by code:

- The agents cite only text stored in the library or saved by a tool in the same run; tools save sources, an agent never writes a source record itself.
- Web tools open official government sites only: hosts ending in `.gov`, plus the short list in `toolsets/_shared/allowed_sites.txt`.
- "Found word for word" means the quoted words are in the cited section. It never means the step is right.
- Agency documents and lessons from staff edits are labelled agency practice, never law.
- No draft moves between models: a failed model call is made once more on the same model, then the draft stops with a short reason.
- A run always ends ready or failed. Nothing is faked; partial work is kept and shown as such.

**Human approval points.** Nothing is final until a staff member finalizes the draft. Before that, staff see every open item (missing, outdated or conflicting references, quotes not found, questions for staff) and decide each one; every edit is checked again by code; a finalized draft becomes the procedure's current version and can be withdrawn. Lessons from finalized edits are kept by procedure and can be removed on the Lessons page.

## How the folders map to the Hub's structure

The Hub's repository guide gives a baseline structure and a variant for agentic workflows. This repository keeps the layout the application was built and tested in, because its Python packages import each other by their top-level names (`from core.draft import ...`), and the tests, the deploy packaging and the page's sample mode find files by their place in the tree. Moving them under `src/` would have meant changing working code.

| Hub agentic variant | Hub baseline | Here |
|---|---|---|
| `agents/` | `src/backend/` | `agents/`: the lead, researchers, writers, editor, claim check, and the pipeline |
| `tools/` | `src/backend/` | `toolsets/` (one folder per kind of source, each with `SKILL.md` and `tools.py`), and `library_build/` for the library itself |
| `workflows/` | `src/backend/` | `agents/pipeline.py` (the stages, time limits and failures) and `agents/progress.py` (the live status) |
| `policies/` | | `agents/rules.md`, `agents/playbooks/`, `checks/` (the rules code enforces), `toolsets/_shared/allowed_sites.txt` |
| | `src/frontend/` | `web/` |
| | `src/shared/` | `core/` |
| | `src/backend/` | `api/`, `export/`, `memory/` |
| `sample-inputs/` | `data/sample/`, `data/synthetic/`, `demos/sample-prompts/` | `data/`, `demos/sample-prompts/`, and the fixtures in `tests/fixtures/` |
| `infra/` | `infra/` | `infra/` (boto3 scripts: `deploy.py`, `teardown.py`, `package.py`, `web_hosting.py`) |
| `tests/` | `tests/` | `tests/` (Python), `web/src/**/*.test.ts(x)` and `web/e2e/` (the page) |
| | `scripts/` | `eval/` (evaluation scripts) |
| | `docs/`, `docs/images/`, `demos/screenshots/` | the same |

## Technology

Python 3.12 (pydantic, boto3, python-docx, pypdf; Strands Agents, the Bedrock AgentCore SDK and the Anthropic client for the engine); React 19 and TypeScript with Vite and Vitest for the page, Playwright for browser tests; AWS: Amplify Hosting, Lambda, Bedrock AgentCore Runtime, Bedrock models and a Knowledge Base on S3 Vectors with Nova 2 embeddings, S3, Cognito, Systems Manager Parameter Store, Secrets Manager, CloudWatch Logs; OpenRouter for the newer Claude models.
