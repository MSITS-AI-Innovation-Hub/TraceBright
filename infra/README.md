# infra: deploy and teardown

Tested 2026-11-27 on the Hub account, us-east-1, with `AWS_PROFILE=tracebright`. Everything here is plain boto3 plus `uv`. The retired starter toolkit is not used.

```
AWS_PROFILE=tracebright .venv/bin/python infra/deploy.py      # build, upload, create or update; run it again any time
AWS_PROFILE=tracebright .venv/bin/python infra/teardown.py    # lists, asks, deletes in order, checks with list calls
```

`deploy.py` has every name and limit in a Settings block at the top. `TB_PREFIX=tracebright-probe-x` changes all names at once (used for tests). `--source-root DIR` packages a different tree. `--refresh-deps` fetches dependencies again. `--skip-page` leaves the web page alone.

The first deploy makes a random access key, prints it once and writes it to `infra/.build/access-key.txt` (git-ignored, mode 600). Later deploys rewrite that file from Parameter Store. The web page address, the API address and the runtime ids go to `infra/.build/deployed.json`.

## What deploy creates (in order)

| Step | Name | Notes |
|---|---|---|
| Data bucket | `tracebright-data-<account>` | Private, public access blocked, versioned, encrypted, HTTPS only. Agent code goes under `agent-code/`, Lambda code under `api-code/`. |
| Access key | SSM `/tracebright/access-key` | SecureString, random, created once. |
| Sign-in pool | Cognito `tracebright_pool` | One service user for the Lambda. Password in SSM `/tracebright/service-password`. Needed because of the organisation policy below. |
| Agent role | `tracebright_agent_role` | Models, bucket, Knowledge Base retrieve, web search, memory, logs. |
| Runtime | `tracebright_agent` | Direct code upload, Python 3.12, public network, JWT sign-in. |
| API role | `tracebright_api_role` | Logs, the two SSM parameters, the bucket, a model check. |
| Lambda | `tracebright-api` + function URL | arm64, auth NONE; the function checks `x-access-key`. |
| Web page | Amplify Hosting app `tracebright-web`, branch `main` | `npm run build` with `VITE_API_URL` set to the function URL, `dist/` zipped and published by hand (`create-deployment`, upload, `start-deployment`; no Git connection). Address `https://main.<app id>.amplifyapp.com`. Skipped when the page has not changed (hash kept as the app's `PageHash` tag). `infra/web_hosting.py`. |

Running deploy twice prints `unchanged` for every line. Changing code prints `updated to version N` and `code updated`.

## Findings

### Direct code deploy without the toolkit: works

`create_agent_runtime(agentRuntimeArtifact={"codeConfiguration": {"code": {"s3": {"bucket", "prefix"}}, "runtime": "PYTHON_3_12", "entryPoint": ["main.py"]}}, roleArn, networkConfiguration={"networkMode": "PUBLIC"}, tags={...})`.

Timings (probe agent, 31 MB zip): zip build 2 s (dependencies cached), upload 10 s, create call 1 s, `CREATING` to `READY` 13 to 14 s. First invoke (cold) 3 to 5 s, later invokes in the same session under 1 s. A `DEFAULT` endpoint is created automatically.

Update: upload a new zip, `update_agent_runtime(agentRuntimeId, agentRuntimeArtifact, roleArn, networkConfiguration, lifecycleConfiguration, environmentVariables, authorizerConfiguration)`. It replaces the whole configuration, so pass everything again. It makes a new version; `READY` after 9 to 10 s and `DEFAULT` already points at it. Running sessions keep the old code until they end.

### The zip recipe

1. Dependencies for Linux arm64, never built on the Mac:
   `uv pip install --python-platform aarch64-manylinux2014 --python-version 3.12 --only-binary=:all: --target DEPS -r requirements.txt`
   `--only-binary` makes it fail loudly instead of building a Mac wheel. The service checks the ELF headers of every `.so` and fails the create if one is not arm64.
2. Zip the contents of `DEPS` at the root of the zip, then add the source folders (`core/`, `agents/`, ...) and a root `main.py`.
3. No `__pycache__`. Files 644, directories 755. Maximum 250 MB zipped, 750 MB unzipped. Our agent zip is about 55 MB.
4. The entry point is `["main.py"]`, run with `python main.py` from the zip root. `package.py` writes a two-line `main.py`: `from agents.entrypoint import app` and `app.run()`. So `agents/entrypoint.py` must define `app = BedrockAgentCoreApp()` at module level. Tested through this shim.
5. The zip is built deterministically (sorted, fixed timestamps) and stored as `agent-code/<hash>.zip`. The runtime is updated only when the key changes.

The execution role trust policy needs `bedrock-agentcore.amazonaws.com` with the `aws:SourceAccount` and `aws:SourceArn` conditions. A new role can take a few seconds; deploy retries the create.

### Background runs: PASS

A thread started inside the entry point, wrapped in `app.add_async_task(...)` and `app.complete_async_task(id)`, kept running after the invoke returned (3 s, the cold start). It wrote to S3 every 30 s for 12 minutes (24 ticks, `done: true`) on two runtimes: default lifecycle (`idleRuntimeSessionTimeout` 900) and `idleRuntimeSessionTimeout` 60. So the busy status, not the idle timeout, keeps it alive.

Controls (idle 60, maxLifetime 150, ticks every 10 s):

| Case | Result |
|---|---|
| Same thread without `add_async_task` | Stopped at about 60 s (idle timeout). |
| With `add_async_task` | Ran until about 141 s, stopped at `maxLifetime` 150. |

So `maxLifetime` must be longer than the longest run, and the task must be registered. A second invoke on the same session while the thread runs works (0.9 s).

### One shared session, kept loaded (2026-11-27)

A new session takes about five seconds to start and then loads the library, so a session for each run meant nothing on screen for six seconds or more. Runs now share a session (`SharedRuntime` in `api/handler.py`):

- The session id is `tracebright-shared-<code version>-<four-hour slot>`. Runs started in the same four hours on the same agent code share it. Settings: `idleRuntimeSessionTimeout` 1800, `maxLifetime` 28800 (the most the service allows), so a run always has four hours or more left.
- A session keeps the code it started with. Deploy puts the agent package's hash and the runtime version in the Lambda's `TB_CODE_VERSION`, so new code gets a new session at once.
- Any request to the API reminds the session to stay loaded, at most every four minutes (`{"action": "warm"}`, sent from a background thread and never waited for). The runtime also loads the library, the searcher, its AWS credentials and the access check while it starts (`agents/entrypoint.py` `serve`).
- Measured with a loaded session: the start request is answered in 0.7 to 0.9 s and the run's first status is written about 1 s after the request. Not measured: a request through the page to a session that is not running.
- Two or three runs then share one process. All model clients use one AWS session (`agents/models.py`): when each agent made its own, two runs starting together sent thirty requests for credentials in one second and ten got none.

The Lambda fallback (hold the connection for up to 15 minutes) was not needed and not tested.

### Lambda function URL: works, with a catch

- Function URL with auth NONE, CORS for `x-access-key` and `content-type`. The function checks the header against SSM. From outside with curl: no key or wrong key gives 401 with a plain message (0.2 to 1 s); the right key gives 200 with the agent's answer (4 to 6 s with a new session). Preflight (OPTIONS) is answered by Lambda.
- A public function URL needs two permissions: `lambda:InvokeFunctionUrl` (with `FunctionUrlAuthType NONE`) and `lambda:InvokeFunction` with `InvokedViaFunctionUrl`. deploy adds both.
- Cold start of the function is about 0.5 s init.

### Organisation policy: only the signed-in user can call AgentCore

In the sandbox account this was built in, a policy set above the account let only a signed-in user call AgentCore; roles could not. Model calls, S3, SSM, Lambda, Cognito and logs were not affected.

What works around it for starting runs: the runtime accepts JWT sign-in (no IAM signature), so the Lambda gets an access token from Cognito (`InitiateAuth` with the service user) and calls
`POST https://bedrock-agentcore.us-east-1.amazonaws.com/runtimes/<url-encoded arn>/invocations?qualifier=DEFAULT`
with `Authorization: Bearer <access token>` and `X-Amzn-Bedrock-AgentCore-Runtime-Session-Id`. The token must be the access token (the id token is refused: `client_id` claim). The runtime's `authorizerConfiguration` is `customJWTAuthorizer` with `discoveryUrl` and `allowedClients`. Tested end to end from curl through the Lambda.

What does not have a workaround: AgentCore Memory (Part 6) and AgentCore web search (Part 2) called from the runtime or Lambda are blocked by the same policy. They work only when called with the SSO user's own credentials. Ask whoever owns the organisation to exempt the agent role, or decide where those calls run.

To go back to signed calls (an account without that policy), set `RUNTIME_AUTH = "iam"` in deploy.py: no pool, no authorizer, and the API role gets `bedrock-agentcore:InvokeAgentRuntime`.

### Amplify Hosting: works

Manual deployment on this account worked the first time (create app 1 s, publish 93 kB about 15 s). The page uses hash addresses (`#/runs/...`), so no rewrite rules are needed. The S3 and CloudFront fallback was not needed.

### What the agent role can reach, checked from inside the runtime (2026-11-27)

`{"action": "check_access"}` sent to the runtime (with a Cognito token) answers from inside it (`agents/access.py`):

| Service | Result |
|---|---|
| Knowledge Base `bedrock:Retrieve` | ok |
| AgentCore web search | denied (organisation policy) |
| AgentCore Memory (`ListMemories`) | denied (organisation policy) |

The runtime makes the same check when it starts and remembers the answer for ten minutes (it took about 1 s at the start of every run). What is denied is switched off for each run and named in a notice on the page: web search ("Web search is not available on this account ..."); the Knowledge Base, if refused, gives keyword search and a notice. Lessons are kept in the data bucket, so Memory being denied changes nothing.

### Testing an official site that is down

`TB_BLOCK_SITES=www.ecfr.gov` (comma-separated hosts) makes `toolsets/_shared/capture.py` treat those hosts as not responding, without a request. For tests only: deploy with it set to put it on the runtime, deploy again without it to remove it. When a tool reports a site that did not respond, the run shows one notice per site naming it and what was used instead (`unreachable_notice`).

## Environment variables deploy sets

Both: `TB_BLOCK_SITES` only when set for a test (above), `TB_DATA` (`s3://<bucket>`, run files and lessons), `TB_DATA_BUCKET`, `TB_LIBRARY` (`<TB_DATA>/library`), `TB_PRIVATE_LIBRARY` (`<TB_DATA>/private/library`, the MDRS drafts), and when they exist `TB_KB_ID` (the Knowledge Base named `tracebright-library`, or the `TB_KB_ID` given to deploy) and `TB_MEMORY_ID` (only if given to deploy).
Lambda also: `TB_RUNTIME_ARN`, `TB_RUNTIME_AUTH`, `TB_KEY_PARAM`, `TB_REGION`, `TB_CODE_VERSION` (above), `PYDANTIC_DISABLE_PLUGINS=__all__` (a faster cold start), and with JWT sign-in `TB_PASSWORD_PARAM`, `TB_CLIENT_ID`, `TB_SERVICE_USER`. `TB_RUNS_PER_DAY` and `TB_RUNS_AT_ONCE` are passed on when set for the deploy (the API's own limits are 40 a day and 3 at once; every deploy since 28 November sets 250 a day, below). The Lambda handler is `api.handler.handler`; it has 1769 MB, because a cold start is bound by the processor and Lambda shares that out by memory, and it builds the API while the function starts. After each deploy the script asks for `GET /library` once, so the list is built before a visitor asks.

How widely a run fans out is set in `core/settings.py` (`FanOut`) and can be changed for a deploy with `TB_RESEARCHER_SECTIONS`, `TB_RESEARCHER_PARTS`, `TB_WRITERS` and `TB_WRITERS_FIRST` in the environment of `deploy.py` (they go to the runtime; `core/settings.py` says what each costs and buys).

**Models outside this AWS account (through OpenRouter).** Off unless the deploy is run with `TB_OUTSIDE_MODELS=allowed` and a key is at hand: one line in `infra/.build/openrouter-key.txt` (git-ignored), or already in the secret store. Four settings, all given in the environment of `deploy.py`:

| Setting | Default | What it does |
|---|---|---|
| `TB_OUTSIDE_MODELS` | not set | `allowed` makes the newer models through OpenRouter the default, and lets staff switch AWS models on and off again in Settings (`GET`/`PUT /settings`; the choice is kept in `settings/app.json` in the bucket, and with nothing kept the newer models are on). Anything else: drafts are made on AWS and the page shows nothing to switch. |
| `TB_OUTSIDE_MDRS_DOCS` | `leave_out` | `send` lets a draft written outside read MDRS's working papers (the private library) and use the lessons. Anything else leaves both out of such a draft, which then says so in one notice. |
| `TB_OUTSIDE_KEY_SECRET` | set by deploy | The name of the secret that holds the key (`tracebright/openrouter-key`). Only the runtime gets it. |
| `TB_HAND_OVER` | off | `on` restores the old ladder: a role whose model fails moves to another model, a draft through OpenRouter moves to its mode's AWS models, and a model refused for the day is passed over. Off (the owner's decision, 2026-11-28): a failed call is made once more on the same model, then the draft stops with a short reason; OpenRouter out of credit or AWS's daily limit stops it at once. Goes to the runtime and the API only when set to `on`. |

The key is kept in Secrets Manager. To replace it, put the new value in the secret (or in the file and deploy): the runtime reads the secret again every five minutes, and at once when OpenRouter refuses the key, so no deploy is needed. The agent's role may read that one secret and nothing else may: the API's role cannot, no route returns it, and it is in no environment variable, log, run file or message. For `GET /preflight` the API asks the runtime to test the key and gets back one plain line. The runtime reads the key into memory when the first outside draft starts. A deploy without `TB_OUTSIDE_MODELS=allowed` takes the switch away again (the stored secret and the staff setting stay where they are and have no effect); `teardown.py` deletes the secret.

The modes (`GET /modes`: Professional and Expert for whichever provider is in force) and their setups are one table, `core/modes.py`. Every deploy of this project since 2026-11-28 is run with `TB_OUTSIDE_MODELS=allowed TB_OUTSIDE_MDRS_DOCS=send` and a day's limit of drafts (`TB_RUNS_PER_DAY=250` since 28 November), and without `TB_HAND_OVER`.

The runtime also reads `TB_READER_MODEL` when set: the model the researchers use, if not the run's own (tried with Haiku 4.5 and not kept).

Bucket folders the roles may use: both read `library/` and `private/library/`; both read and write `runs/` and `lessons/`; the agent writes `stats/` (how long drafts take) and the API reads it; the API writes `model-limits/`, `cache/` (its own lists) and `settings/` (what staff switch on the page).

**Documents staff add** (`POST /library`, `core/added.py`). Kept in the data bucket in `added/` (one file a document, written once) and, once removed, in `added-removed/` (so drafts that quoted one keep its words). No library build or upload touches either folder. The API's role reads and writes both, and deletes in `added/` only (a removal moves the file); the agent's role reads `added/` only. `TB_LIBRARY_UPLOAD` (default on) goes to the API when set for the deploy: `off` refuses adding and removing and hides the button, and documents already added stay in use. Nothing to create by hand: the folders appear with the first document.

`agents/stores.py` reads these in the runtime; `api/handler.py` reads the same names.

## What goes in the code packages

`package.py` follows the imports from the entry modules (`agents.entrypoint` and each toolset's `tools.py` for the agent, `api.handler` for the Lambda) and packs every local module reached, plus the `.md`, `.json` and `.txt` files of those packages (rules, playbooks, `SKILL.md` files, the allowed-sites list, `api/gaps.json`). From `library_build` only the imported modules go in (`kb.py`, `upload.py`). `tests/test_package.py` copies each package's files to an empty folder and imports the entry modules from there.

## Teardown

Order: web page app, function URL, function and log group, runtime (then waits until it is gone, about 3 minutes) and its log groups, sign-in pool, SSM parameters, the OpenRouter secret, API role, agent role, data bucket (every version and delete marker). It lists what it found, asks you to type the prefix (`--yes` skips), and ends with list calls for web apps, functions, runtimes, memories, roles, buckets, pools, parameters and log groups. `--keep-data` leaves the data bucket and deletes only the code in it. It warns about memories with the prefix but does not delete memories or Knowledge Bases, which deploy does not create.

## Not covered here

Knowledge Base, memory and the library upload belong to Parts 1 and 6. X-Ray traces are blocked (see the plan); runtime logs go to CloudWatch under `/aws/bedrock-agentcore/runtimes/`.

The probe scripts that produced the findings above are not part of this copy.
