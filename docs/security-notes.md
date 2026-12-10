# Security notes

What the PoC does to protect data and keys, and what a production version would still need. None of this has been through a security review.

## Access

- **One shared access key** guards the page and every API call. Deploy makes it at random, prints it once and keeps it in Systems Manager Parameter Store as a SecureString; the Lambda function compares the `x-access-key` header with it. It is a demo control, not authentication: there are no user accounts, no roles and no record of which person acted.
- **The API's address is public** (a Lambda function URL with auth `NONE`); the function itself refuses calls without the key (401, plain message). CORS allows only the headers the page sends.
- **The runtime** accepts only a Cognito access token (JWT), which the API gets with a service user whose password is in Parameter Store. This was needed because the Hub account's organisation policy denies AgentCore calls from deployed roles.
- **The local API** (`api/local.py`) listens on 127.0.0.1 only, makes a random key unless given one, accepts the page only from http://localhost:5173, and gives Word downloads through signed links that expire.

## Keys and secrets

- No key is kept in the code or in git. AWS access comes from each person's SSO profile.
- The OpenRouter key is kept in AWS Secrets Manager. Only the agent's role may read that secret: the API's role cannot, no route returns it, and it is in no environment variable, log, run file or message. The runtime reads it again every five minutes, so it can be replaced without a deploy.
- Locally, deploy keeps the access key and the deployment's addresses in `infra/.build/` (git-ignored, the key file with mode 600).
- `.env` files are git-ignored; `.env.example` holds names only.

## Data

- The S3 data bucket is private, with public access blocked, versioning, encryption and HTTPS-only access. The agency's papers sit in their own folder (`private/`), kept apart from the public library, and are read only by the roles that need them.
- **Outside model provider.** On the default route, what a draft reads is sent to OpenRouter; with `TB_OUTSIDE_MDRS_DOCS=send` (as in the PoC's deployment) that includes the agency's working papers, lessons and documents staff add. With the default setting they are left out of outside drafts; without `TB_OUTSIDE_MODELS=allowed` no draft leaves the AWS account. See [architecture.md](architecture.md).
- Documents staff add are limited to Word or text files of up to 5 MB, are never deleted (a removed one moves to `added-removed/`), and can be turned off with `TB_LIBRARY_UPLOAD=off`.
- Path checks keep a section reference or source id from reaching outside the library (found by the scenario tests in `tests/scenarios/`).

## What the agents can reach

- The agents' web tools open official government sites only (hosts ending in `.gov`, and the short list in `toolsets/_shared/allowed_sites.txt`).
- Agents never write source records; tools save sources, and code decides whether a quote is found. A model cannot mark its own quote as checked.
- Limits: 40 drafts a day and 3 at once by default (`TB_RUNS_PER_DAY`, `TB_RUNS_AT_ONCE`); the PoC's deployment allowed 250 a day.

## Logs and records

Each run keeps its request, status, timeline, the models that answered, and the draft before and after staff edits; finalizing records every edit. Logs go to CloudWatch. Who acted is not recorded (one shared key).

## Before any production use

A security review (authentication with individual accounts, the public API address, rate limits, the shared key), a privacy review (what may be sent to an outside model provider, under what terms), an accessibility review beyond the automated check, a records-retention decision for drafts and lessons, a budget alarm, and the approvals the agency and the Hub require.
