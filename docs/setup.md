# Setup

TraceBright is **partly reproducible without data**. The tests and the page in sample mode run on any computer with no AWS account, no keys and no internet access after installing. Making real drafts needs the source library (not included; rebuilt from official sources, see [data-notes.md](data-notes.md)) and access to the models, on Amazon Bedrock or through OpenRouter. The cloud deployment is **sandbox-only**: it was built for, and tested in, the Hub's AWS sandbox account.

The commands below are for macOS or Linux and were tested on macOS ([testing.md](testing.md) has the exact run). On Windows, use `.venv\Scripts\python` where they say `.venv/bin/python`.

## Prerequisites

| Needed for | What |
|---|---|
| Everything | git; Python 3.12 (the code uses 3.12 features; `pyproject.toml` asks for 3.12 or later) |
| The page | Node.js 20.19 or later, with npm |
| Browser tests and screenshots (optional) | Playwright's Chromium: `npx playwright install chromium` in `web/` |
| Real drafts on your computer (optional) | The built library; AWS credentials from an SSO profile with Amazon Bedrock model access in us-east-1, or an OpenRouter key |
| Deploying (optional) | An AWS sandbox account and SSO profile, us-east-1, permission to create the resources in [`../infra/README.md`](../infra/README.md), and [`uv`](https://docs.astral.sh/uv/) |

## 1. Get the code and install

```sh
git clone https://github.com/MSITS-AI-Innovation-Hub/TraceBright.git
cd TraceBright
python3.12 -m venv .venv
.venv/bin/pip install -e ".[agents,dev]"
```

`agents` installs the agent libraries (Strands Agents, the Bedrock AgentCore SDK, the Anthropic client); the tests need them too. `dev` installs pytest.

## 2. Run the Python tests

```sh
.venv/bin/python -m pytest
```

Nothing here calls AWS or the internet: tests that do are marked `live` and left out unless you run `pytest -m live` with credentials. Tests that need the built library are skipped in this copy ([testing.md](testing.md) lists them).

## 3. Install the page and run its tests

```sh
cd web
npm ci
npm run typecheck
npx vitest run --maxWorkers=3
```

## 4. Open the page in sample mode

Sample mode answers from made-up data built into the page: no server, no keys.

```sh
npm run dev:samples
```

Open http://localhost:5180 and enter the access key `sample`. Or build it once and serve the build:

```sh
VITE_USE_SAMPLES=1 npm run build
npx vite preview --port 4173          # http://localhost:4173, access key "sample"
```

## 5. Optional: the API on your own computer

`api/local.py` serves the same routes as the cloud API from local folders. It needs a built library. Without the full library you can still try it on the two synthetic sources:

```sh
mkdir -p build/empty-library
.venv/bin/python -m library_build.split --library build/empty-library --out build/library --samples data/synthetic
.venv/bin/python -m api.local --library build/library --data runs-local --keyword-search --key local-test
```

It prints its address (http://localhost:8787) and the access key. Then, in `web/`:

```sh
VITE_API_URL=http://localhost:8787 npx vite --port 5173
```

The local API accepts the page only from http://localhost:5173, so start the page on that port (not `npm run dev`, which uses 5180). Starting a draft calls Amazon Bedrock with your AWS profile (`AWS_PROFILE=...`); without credentials the page works but drafts fail with a plain message. To use OpenRouter instead, see the `TB_OUTSIDE_` settings in [`../.env.example`](../.env.example). `--keyword-search` keeps it from looking for a Bedrock Knowledge Base.

With the full library (built as in [data-notes.md](data-notes.md)), use `--library build/library` the same way.

## 6. Optional: deploy to an AWS sandbox

Read [`../infra/README.md`](../infra/README.md) first: it lists every resource, the settings, and what the PoC learned on the Hub's account. In outline, with your SSO profile:

```sh
.venv/bin/python -m library_build.upload --only library kb  # the built library to the data bucket
.venv/bin/python -m library_build.kb build --sync            # the Knowledge Base (search by meaning)
.venv/bin/python infra/deploy.py                             # runtime, API, page; prints the page address
.venv/bin/python infra/teardown.py                           # lists, asks, deletes everything deploy made
```

Run each with `AWS_PROFILE=<your profile>`. These steps were run by the team on the Hub's account in November 2026; they were not run again for this copy, which was made without any AWS access. The first deploy makes a random access key, prints it once and keeps it in Parameter Store. Without `TB_OUTSIDE_MODELS=allowed` every draft is made on Amazon Bedrock and no agency document leaves the account; read [architecture.md](architecture.md), "Where the models run", before allowing outside models.

## Known setup limitations

- `tests/test_mdrs_draft.py::test_load_private_refuses_a_folder_git_would_commit` asks git whether a folder is ignored, so it fails in a copy that is not a git checkout (for example a downloaded ZIP). Clone the repository instead.
- The tests that compare against the full library are skipped until you build it ([testing.md](testing.md)).
- The local API accepts the page only from port 5173 (step 5).
- The browser tests in `web/e2e/` need Playwright's Chromium. One screenshot test (`screenshots.spec.ts`, "asking") stops at its last step; see [testing.md](testing.md).
- The deploy scripts were tested only in us-east-1 on the Hub's account, where an organisation policy forced a Cognito sign-in between the API and the runtime; `infra/README.md` says how to go back to signed calls on an account without that policy.
- Real drafts need model access: Bedrock model access for the Claude models in your account, or an OpenRouter key with credit.
