"""Deploy TraceBright to AWS. Safe to run again: anything already right is left alone.

    AWS_PROFILE=tracebright .venv/bin/python infra/deploy.py [--source-root DIR] [--refresh-deps]

Order: data bucket, access key, sign-in pool, agent role, agent code, runtime, Lambda role,
Lambda code, Lambda and its web address. Names and limits are the settings below.
"""
import argparse
import json
import os
import secrets
import sys
import time
from pathlib import Path

import boto3
from botocore.exceptions import ClientError

sys.path.insert(0, str(Path(__file__).parent))
import package  # noqa: E402
import web_hosting  # noqa: E402

# ---- Settings ---------------------------------------------------------------------------------
PREFIX = os.environ.get("TB_PREFIX", "tracebright")  # hyphens; underscores are derived for AgentCore
REGION = "us-east-1"
PROFILE = os.environ.get("AWS_PROFILE", "tracebright")
TAGS = {"Project": "TraceBright"}

UNDERSCORE = PREFIX.replace("-", "_")
AGENT_NAME = f"{UNDERSCORE}_agent"        # AgentCore names: letters, digits, underscore
AGENT_ROLE = f"{UNDERSCORE}_agent_role"
API_ROLE = f"{UNDERSCORE}_api_role"
POOL_NAME = f"{UNDERSCORE}_pool"
POOL_CLIENT = f"{UNDERSCORE}_api_client"
SERVICE_USER = "tracebright-api"
FUNCTION = f"{PREFIX}-api"
KEY_PARAM = f"/{PREFIX}/access-key"
PASSWORD_PARAM = f"/{PREFIX}/service-password"
WEB_APP = f"{PREFIX}-web"                 # Amplify Hosting app for the web page
BUCKET_BASE = f"{PREFIX}-data"            # the account number is added: bucket names are global
AGENT_CODE_PREFIX = "agent-code/"
API_CODE_PREFIX = "api-code/"

# Anthropic models the agent may call (cross-region profiles and the models behind them).
MODEL_FAMILY = "anthropic.claude-*"
PROFILE_FAMILY = "us.anthropic.claude-*"
EMBEDDING_MODEL = "amazon.nova-2-multimodal-embeddings-v1:0"  # matches lessons to requests
KB_NAME = "tracebright-library"  # made by `python -m library_build.kb build`; search uses it when it exists
MEMORY_ID = os.environ.get("TB_MEMORY_ID", "")  # an AgentCore Memory for lessons; empty keeps lessons in the bucket

# "jwt": the Lambda calls the runtime with a sign-in token. "iam": the Lambda signs the call.
# This account's organisation policy denies every AgentCore call signed by a role, so "jwt".
RUNTIME_AUTH = "jwt"
# Seconds. Runs share one session for four hours (api/handler.py SharedRuntime), so a session stays up half an
# hour after its last request and lives eight hours at most, the longest the service allows.
LIFECYCLE = {"idleRuntimeSessionTimeout": 1800, "maxLifetime": 28800}
RUNTIME_PYTHON = "PYTHON_3_12"
LAMBDA_TIMEOUT = 120
LAMBDA_MEMORY = 1769  # MB. A cold start is bound by the processor, which Lambda shares out by memory: one full core here
LAMBDA_CONCURRENCY = 10  # reserved: a flood of calls to the public address cannot take the account's whole pool
ALLOWED_ORIGINS = ["*"]
DEFAULT_SOURCE_ROOT = Path(__file__).resolve().parent.parent
BUILD_DIR = Path(__file__).resolve().parent / ".build"
KEY_FILE = BUILD_DIR / "access-key.txt"  # git-ignored; the page asks for this key
# Models outside this AWS account (through OpenRouter). Off unless this deploy is run with TB_OUTSIDE_MODELS=allowed
# and a key is at hand: one line in the git-ignored file below, or already in the secret store. The key goes to
# Secrets Manager and only the agent's role may read it. TB_OUTSIDE_MDRS_DOCS=send lets MDRS's working papers
# go to those models; anything else leaves them out of such drafts.
OUTSIDE_SECRET = f"{PREFIX}/openrouter-key"
OUTSIDE_KEY_FILE = BUILD_DIR / "openrouter-key.txt"
outside = {"allowed": False}  # set by ensure_outside_key when a deploy starts
# -----------------------------------------------------------------------------------------------

session = boto3.Session(profile_name=PROFILE, region_name=REGION)
account = session.client("sts").get_caller_identity()["Account"]
BUCKET = f"{BUCKET_BASE}-{account}"
tag_list = [{"Key": k, "Value": v} for k, v in TAGS.items()]
DATA = f"s3://{BUCKET}"
LIBRARY_KEYS = ["library/*", "private/library/*"]  # read-only for both roles: the citation check trusts them
# Documents staff add on the page (core/added.py): the API writes them, and moves one to added-removed/ when staff
# remove it; the agent reads added/ only. No library rebuild touches either folder.
ADDED_KEYS = ["added/*", "added-removed/*"]


def knowledge_base_id() -> str:
    """TB_KB_ID if set, else the id of the Knowledge Base named KB_NAME, else empty (keyword search only)."""
    if os.environ.get("TB_KB_ID"):
        return os.environ["TB_KB_ID"]
    agent = session.client("bedrock-agent")
    for page in agent.get_paginator("list_knowledge_bases").paginate():
        for kb in page["knowledgeBaseSummaries"]:
            if kb["name"] == KB_NAME:
                return kb["knowledgeBaseId"]
    return ""


def shared_environment() -> dict:
    """Where the agent and the API read the libraries and keep run files (agents/stores.py, api/handler.py)."""
    env = {"TB_DATA": DATA, "TB_DATA_BUCKET": BUCKET, "TB_LIBRARY": f"{DATA}/library",
           "TB_PRIVATE_LIBRARY": f"{DATA}/private/library"}
    kb_id = knowledge_base_id()
    if kb_id:
        env["TB_KB_ID"] = kb_id
    if MEMORY_ID:
        env["TB_MEMORY_ID"] = MEMORY_ID
    if os.environ.get("TB_BLOCK_SITES"):  # testing only: official sites the agent treats as down
        env["TB_BLOCK_SITES"] = os.environ["TB_BLOCK_SITES"]
    for name in ("TB_RESEARCHER_SECTIONS", "TB_RESEARCHER_PARTS", "TB_WRITERS", "TB_WRITERS_FIRST", "TB_READER_MODEL"):
        if os.environ.get(name):  # how widely a run fans out (core/settings.py FanOut); the defaults are in the code
            env[name] = os.environ[name]
    if os.environ.get("TB_HAND_OVER", "").strip().lower() == "on":  # the old ladder: a failed model hands over
        env["TB_HAND_OVER"] = "on"                                    # (core/settings.hand_over; off by default)
    if outside["allowed"]:  # the page may then offer outside models, and staff switch them on or off there
        env["TB_OUTSIDE_MODELS"] = "allowed"
        if os.environ.get("TB_OUTSIDE_MDRS_DOCS", "").strip().lower() == "send":
            env["TB_OUTSIDE_MDRS_DOCS"] = "send"
    return env


def say(what: str, state: str) -> None:
    print(f"{what:<48}{state}")


def waiter(check, what: str, seconds: int = 600, pause: int = 3):
    """Call `check()` until it returns something other than None."""
    end = time.time() + seconds
    while time.time() < end:
        result = check()
        if result is not None:
            return result
        time.sleep(pause)
    raise TimeoutError(f"{what} did not finish in {seconds} seconds")


def retry_until_role_ready(call, marker: str):
    """A new IAM role takes a few seconds to be usable by other services."""
    for _ in range(12):
        try:
            return call()
        except ClientError as error:
            if marker not in str(error):
                raise
            time.sleep(5)
    return call()


# ---- Bucket -----------------------------------------------------------------------------------
def ensure_bucket() -> None:
    s3 = session.client("s3")
    try:
        s3.head_bucket(Bucket=BUCKET)
        state = "unchanged"
    except ClientError:
        s3.create_bucket(Bucket=BUCKET)
        state = "created"
    s3.put_public_access_block(Bucket=BUCKET, PublicAccessBlockConfiguration={
        "BlockPublicAcls": True, "IgnorePublicAcls": True, "BlockPublicPolicy": True, "RestrictPublicBuckets": True})
    s3.put_bucket_versioning(Bucket=BUCKET, VersioningConfiguration={"Status": "Enabled"})
    s3.put_bucket_encryption(Bucket=BUCKET, ServerSideEncryptionConfiguration={
        "Rules": [{"ApplyServerSideEncryptionByDefault": {"SSEAlgorithm": "AES256"}}]})
    s3.put_bucket_tagging(Bucket=BUCKET, Tagging={"TagSet": tag_list})
    s3.put_bucket_policy(Bucket=BUCKET, Policy=json.dumps({"Version": "2012-10-17", "Statement": [{
        "Sid": "SecureTransportOnly", "Effect": "Deny", "Principal": "*", "Action": "s3:*",
        "Resource": [f"arn:aws:s3:::{BUCKET}", f"arn:aws:s3:::{BUCKET}/*"],
        "Condition": {"Bool": {"aws:SecureTransport": "false"}}}]}))
    say("data bucket", state)


def upload_code(path: Path, prefix: str, s3=None) -> str:
    """Upload the code zip unless the stored one has the same SHA-256 (as S3 computed it), so a zip changed
    in the bucket is never deployed again."""
    s3 = s3 or session.client("s3")
    key = f"{prefix}{path.stem}.zip"
    digest = package.lambda_code_sha256(path)
    try:
        stored = s3.head_object(Bucket=BUCKET, Key=key, ChecksumMode="ENABLED").get("ChecksumSHA256")
    except ClientError:
        stored = None
    if stored != digest:
        s3.put_object(Bucket=BUCKET, Key=key, Body=path.read_bytes(), ChecksumSHA256=digest)
        say(f"code {key}", "uploaded" if stored is None else "replaced: the stored copy did not match")
    return key


# ---- Roles ------------------------------------------------------------------------------------
def agent_trust() -> dict:
    return {"Version": "2012-10-17", "Statement": [{
        "Effect": "Allow", "Principal": {"Service": "bedrock-agentcore.amazonaws.com"}, "Action": "sts:AssumeRole",
        "Condition": {"StringEquals": {"aws:SourceAccount": account},
                      "ArnLike": {"aws:SourceArn": f"arn:aws:bedrock-agentcore:{REGION}:{account}:*"}}}]}


def _objects(*patterns: str) -> list[str]:
    return [f"arn:aws:s3:::{BUCKET}/{pattern}" for pattern in patterns]


def agent_policy(kb_id: str = "") -> dict:
    logs = f"arn:aws:logs:{REGION}:{account}:log-group"
    memory = f"arn:aws:bedrock-agentcore:{REGION}:{account}:memory/{UNDERSCORE}_*"
    return {"Version": "2012-10-17", "Statement": [
        {"Sid": "Logs", "Effect": "Allow", "Action": ["logs:DescribeLogStreams", "logs:CreateLogGroup"],
         "Resource": f"{logs}:/aws/bedrock-agentcore/runtimes/*"},
        {"Effect": "Allow", "Action": "logs:DescribeLogGroups", "Resource": f"{logs}:*"},
        {"Effect": "Allow", "Action": ["logs:CreateLogStream", "logs:PutLogEvents"],
         "Resource": f"{logs}:/aws/bedrock-agentcore/runtimes/*:log-stream:*"},
        {"Sid": "RuntimeTelemetry", "Effect": "Allow", "Resource": "*", "Action": [
            "xray:PutTraceSegments", "xray:PutTelemetryRecords", "xray:GetSamplingRules", "xray:GetSamplingTargets"]},
        {"Effect": "Allow", "Action": "cloudwatch:PutMetricData", "Resource": "*",
         "Condition": {"StringEquals": {"cloudwatch:namespace": "bedrock-agentcore"}}},
        {"Sid": "WorkloadToken", "Effect": "Allow", "Action": [
            "bedrock-agentcore:GetWorkloadAccessToken", "bedrock-agentcore:GetWorkloadAccessTokenForJWT",
            "bedrock-agentcore:GetWorkloadAccessTokenForUserId"],
         "Resource": [f"arn:aws:bedrock-agentcore:{REGION}:{account}:workload-identity-directory/default",
                      f"arn:aws:bedrock-agentcore:{REGION}:{account}:workload-identity-directory/default/workload-identity/{AGENT_NAME}-*"]},
        {"Sid": "Models", "Effect": "Allow", "Action": ["bedrock:InvokeModel", "bedrock:InvokeModelWithResponseStream"],
         "Resource": [f"arn:aws:bedrock:*::foundation-model/{MODEL_FAMILY}",
                      f"arn:aws:bedrock:*:{account}:inference-profile/{PROFILE_FAMILY}"]},
        # Its own code zip is readable in case the runtime fetches it with this role; never writable.
        {"Sid": "ReadLibraries", "Effect": "Allow", "Action": "s3:GetObject",
         "Resource": _objects(*LIBRARY_KEYS, f"{AGENT_CODE_PREFIX}*")},
        {"Sid": "RunsAndLessons", "Effect": "Allow", "Action": ["s3:GetObject", "s3:PutObject"],
         "Resource": _objects("runs/*", "lessons/*", "stats/*", "model-limits/*")},  # how long drafts take; models refused today
        {"Sid": "ReadAdded", "Effect": "Allow", "Action": "s3:GetObject", "Resource": _objects("added/*")},
        {"Effect": "Allow", "Action": "s3:ListBucket", "Resource": f"arn:aws:s3:::{BUCKET}"},
        {"Sid": "Embeddings", "Effect": "Allow", "Action": "bedrock:InvokeModel",
         "Resource": f"arn:aws:bedrock:{REGION}::foundation-model/{EMBEDDING_MODEL}"},
        *([{"Sid": "KnowledgeBase", "Effect": "Allow", "Action": "bedrock:Retrieve",
            "Resource": f"arn:aws:bedrock:{REGION}:{account}:knowledge-base/{kb_id}"}] if kb_id else []),
        {"Sid": "WebSearch", "Effect": "Allow", "Action": "bedrock-agentcore:InvokeWebSearch", "Resource": "*"},
        # The key for outside models: this role alone may read it, and only where the deployment allows them.
        *([{"Sid": "OutsideKey", "Effect": "Allow", "Action": "secretsmanager:GetSecretValue",
            "Resource": f"arn:aws:secretsmanager:{REGION}:{account}:secret:{OUTSIDE_SECRET}-*"}] if outside["allowed"] else []),
        {"Sid": "Memory", "Effect": "Allow", "Resource": memory, "Action": [
            "bedrock-agentcore:CreateEvent", "bedrock-agentcore:ListEvents", "bedrock-agentcore:GetEvent",
            "bedrock-agentcore:RetrieveMemoryRecords", "bedrock-agentcore:ListMemoryRecords",
            "bedrock-agentcore:GetMemoryRecord", "bedrock-agentcore:DeleteMemoryRecord",
            "bedrock-agentcore:BatchDeleteMemoryRecords", "bedrock-agentcore:BatchCreateMemoryRecords",
            "bedrock-agentcore:GetMemory"]},
    ]}


def api_trust() -> dict:
    return {"Version": "2012-10-17", "Statement": [
        {"Effect": "Allow", "Principal": {"Service": "lambda.amazonaws.com"}, "Action": "sts:AssumeRole"}]}


def api_policy(runtime_arn: str | None) -> dict:
    statements = [
        {"Sid": "Logs", "Effect": "Allow", "Action": ["logs:CreateLogGroup", "logs:CreateLogStream", "logs:PutLogEvents"],
         "Resource": f"arn:aws:logs:{REGION}:{account}:log-group:/aws/lambda/{FUNCTION}*"},
        {"Sid": "Secrets", "Effect": "Allow", "Action": "ssm:GetParameter", "Resource": [
            f"arn:aws:ssm:{REGION}:{account}:parameter{KEY_PARAM}", f"arn:aws:ssm:{REGION}:{account}:parameter{PASSWORD_PARAM}"]},
        {"Sid": "ReadLibraries", "Effect": "Allow", "Action": "s3:GetObject", "Resource": _objects(*LIBRARY_KEYS)},
        {"Sid": "RunsAndLessons", "Effect": "Allow", "Action": ["s3:GetObject", "s3:PutObject"],
         # cache/: the API's own lists; settings/: what staff switch on the page (api/settings_routes.py)
         "Resource": _objects("runs/*", "lessons/*", "model-limits/*", "cache/*", "settings/*")},
        {"Sid": "ReadRunTimes", "Effect": "Allow", "Action": "s3:GetObject", "Resource": _objects("stats/*")},
        {"Sid": "ForgetLessons", "Effect": "Allow", "Action": "s3:DeleteObject", "Resource": _objects("lessons/*")},
        {"Sid": "AddedDocuments", "Effect": "Allow", "Action": ["s3:GetObject", "s3:PutObject"],
         "Resource": _objects(*ADDED_KEYS)},
        {"Sid": "RemoveAdded", "Effect": "Allow", "Action": "s3:DeleteObject", "Resource": _objects("added/*")},
        {"Effect": "Allow", "Action": "s3:ListBucket", "Resource": f"arn:aws:s3:::{BUCKET}"},
        {"Sid": "ModelCheck", "Effect": "Allow", "Action": "bedrock:InvokeModel",
         "Resource": [f"arn:aws:bedrock:*::foundation-model/{MODEL_FAMILY}",
                      f"arn:aws:bedrock:*:{account}:inference-profile/{PROFILE_FAMILY}",
                      f"arn:aws:bedrock:{REGION}::foundation-model/{EMBEDDING_MODEL}"]},
    ]
    if RUNTIME_AUTH == "iam" and runtime_arn:
        statements.append({"Sid": "CallAgent", "Effect": "Allow", "Action": "bedrock-agentcore:InvokeAgentRuntime",
                           "Resource": [runtime_arn, f"{runtime_arn}/*"]})
    return {"Version": "2012-10-17", "Statement": statements}


def ensure_role(name: str, trust: dict, policy: dict) -> str:
    iam = session.client("iam")
    try:
        role = iam.get_role(RoleName=name)["Role"]
        state = "unchanged"
        if role["AssumeRolePolicyDocument"] != trust:
            iam.update_assume_role_policy(RoleName=name, PolicyDocument=json.dumps(trust))
            state = "updated"
    except iam.exceptions.NoSuchEntityException:
        role = iam.create_role(RoleName=name, AssumeRolePolicyDocument=json.dumps(trust), Tags=tag_list)["Role"]
        state = "created"
    try:
        current = iam.get_role_policy(RoleName=name, PolicyName="tracebright")["PolicyDocument"]
    except iam.exceptions.NoSuchEntityException:
        current = None
    if current != policy:
        iam.put_role_policy(RoleName=name, PolicyName="tracebright", PolicyDocument=json.dumps(policy))
        state = "created" if state == "created" else "updated"
    say(f"role {name}", state)
    return role["Arn"]


# ---- Access key and sign-in -------------------------------------------------------------------
def ensure_parameter(name: str, value: str | None = None, replace: bool = False) -> str:
    """Create the secret parameter if missing. `replace` overwrites an existing one."""
    ssm = session.client("ssm")
    try:
        current = ssm.get_parameter(Name=name, WithDecryption=True)["Parameter"]["Value"]
    except ssm.exceptions.ParameterNotFound:
        value = value or secrets.token_urlsafe(32)
        ssm.put_parameter(Name=name, Value=value, Type="SecureString", Tags=tag_list)
        say(f"parameter {name}", "created")
        if name == KEY_PARAM:
            print(f"\nNew access key (shown once; also in {KEY_FILE.relative_to(KEY_FILE.parent.parent)}): {value}\n")
        return value
    if replace and value is not None and value != current:
        ssm.put_parameter(Name=name, Value=value, Type="SecureString", Overwrite=True)
        say(f"parameter {name}", "updated")
        return value
    say(f"parameter {name}", "unchanged")
    return current


def ensure_outside_key() -> bool:
    """Put the OpenRouter key in the secret store when this deploy allows outside models. True when the
    deployment may use them: the switch was given and a key is stored. The key is never printed."""
    if os.environ.get("TB_OUTSIDE_MODELS", "").strip().lower() != "allowed":
        say("outside models", "not allowed (deploy with TB_OUTSIDE_MODELS=allowed to allow them)")
        return False
    store = session.client("secretsmanager")
    given = OUTSIDE_KEY_FILE.read_text(encoding="utf-8").strip() if OUTSIDE_KEY_FILE.is_file() else ""
    try:
        current = store.get_secret_value(SecretId=OUTSIDE_SECRET)["SecretString"].strip()
    except store.exceptions.ResourceNotFoundException:
        current = None
    if not given and not current:
        say("outside models", f"not allowed: no key in infra/.build/{OUTSIDE_KEY_FILE.name} or the secret store")
        return False
    if current is None:
        store.create_secret(Name=OUTSIDE_SECRET, SecretString=given, Tags=tag_list,
                            Description="The OpenRouter key TraceBright's agent uses for models outside AWS")
        say(f"secret {OUTSIDE_SECRET}", "created")
    elif given and given != current:
        store.put_secret_value(SecretId=OUTSIDE_SECRET, SecretString=given)
        say(f"secret {OUTSIDE_SECRET}", "updated")
    else:
        say(f"secret {OUTSIDE_SECRET}", "unchanged")
    papers = "sent" if os.environ.get("TB_OUTSIDE_MDRS_DOCS", "").strip().lower() == "send" else "left out"
    say("outside models", f"allowed; MDRS working papers are {papers}")
    return True


def ensure_pool() -> dict:
    """The sign-in pool the Lambda uses to call the runtime. Returns pool id and client id."""
    cognito = session.client("cognito-idp")
    pools = [p for page in cognito.get_paginator("list_user_pools").paginate(MaxResults=60)
             for p in page["UserPools"] if p["Name"] == POOL_NAME]
    created = not pools
    if created:
        pool_id = cognito.create_user_pool(
            PoolName=POOL_NAME, UserPoolTags=TAGS, Policies={"PasswordPolicy": {"MinimumLength": 16}},
            AdminCreateUserConfig={"AllowAdminCreateUserOnly": True})["UserPool"]["Id"]
    else:
        pool_id = pools[0]["Id"]
    clients = [c for c in cognito.list_user_pool_clients(UserPoolId=pool_id, MaxResults=60)["UserPoolClients"]
               if c["ClientName"] == POOL_CLIENT]
    if clients:
        client_id = clients[0]["ClientId"]
    else:
        client_id = cognito.create_user_pool_client(
            UserPoolId=pool_id, ClientName=POOL_CLIENT, GenerateSecret=False,
            ExplicitAuthFlows=["ALLOW_USER_PASSWORD_AUTH", "ALLOW_REFRESH_TOKEN_AUTH"])["UserPoolClient"]["ClientId"]
    try:
        cognito.admin_get_user(UserPoolId=pool_id, Username=SERVICE_USER)
        user_exists = True
    except cognito.exceptions.UserNotFoundException:
        cognito.admin_create_user(UserPoolId=pool_id, Username=SERVICE_USER, MessageAction="SUPPRESS")
        user_exists = False
    stored = None
    try:
        stored = session.client("ssm").get_parameter(Name=PASSWORD_PARAM, WithDecryption=True)["Parameter"]["Value"]
    except session.client("ssm").exceptions.ParameterNotFound:
        pass
    if not user_exists or stored is None:
        password = secrets.token_urlsafe(24)
        cognito.admin_set_user_password(UserPoolId=pool_id, Username=SERVICE_USER, Password=password, Permanent=True)
        ensure_parameter(PASSWORD_PARAM, password, replace=True)
    else:
        say(f"parameter {PASSWORD_PARAM}", "unchanged")
    say(f"sign-in pool {POOL_NAME}", "created" if created else "unchanged")
    return {"pool_id": pool_id, "client_id": client_id,
            "discovery_url": f"https://cognito-idp.{REGION}.amazonaws.com/{pool_id}/.well-known/openid-configuration"}


# ---- AgentCore runtime ------------------------------------------------------------------------
def find_runtime() -> dict | None:
    control = session.client("bedrock-agentcore-control")
    for page in control.get_paginator("list_agent_runtimes").paginate():
        for runtime in page["agentRuntimes"]:
            if runtime["agentRuntimeName"] == AGENT_NAME:
                return runtime
    return None


def wanted_runtime(key: str, role_arn: str, pool: dict | None) -> dict:
    wanted = {
        "agentRuntimeArtifact": {"codeConfiguration": {
            "code": {"s3": {"bucket": BUCKET, "prefix": key}}, "runtime": RUNTIME_PYTHON, "entryPoint": ["main.py"]}},
        "roleArn": role_arn,
        "networkConfiguration": {"networkMode": "PUBLIC"},
        "lifecycleConfiguration": dict(LIFECYCLE),
        "environmentVariables": {**shared_environment(),
                                 **({"TB_OUTSIDE_KEY_SECRET": OUTSIDE_SECRET} if outside["allowed"] else {})},
    }
    if RUNTIME_AUTH == "jwt" and pool:
        wanted["authorizerConfiguration"] = {"customJWTAuthorizer": {
            "discoveryUrl": pool["discovery_url"], "allowedClients": [pool["client_id"]]}}
    return wanted


def runtime_matches(current: dict, wanted: dict) -> bool:
    for field, value in wanted.items():
        have = current.get(field)
        if field == "agentRuntimeArtifact":
            have_code = have["codeConfiguration"]
            want_code = value["codeConfiguration"]
            if (have_code["code"]["s3"]["prefix"], have_code["runtime"], have_code["entryPoint"]) != (
                    want_code["code"]["s3"]["prefix"], want_code["runtime"], want_code["entryPoint"]):
                return False
        elif field == "networkConfiguration":
            if have["networkMode"] != value["networkMode"]:
                return False
        elif have != value:
            return False
    return "authorizerConfiguration" in wanted or "authorizerConfiguration" not in current


def wait_runtime_ready(runtime_id: str) -> dict:
    control = session.client("bedrock-agentcore-control")

    def check():
        runtime = control.get_agent_runtime(agentRuntimeId=runtime_id)
        if runtime["status"] in ("CREATE_FAILED", "UPDATE_FAILED"):
            raise RuntimeError(f"runtime {runtime['status']}: {runtime.get('failureReason')}")
        return runtime if runtime["status"] == "READY" else None

    return waiter(check, "runtime ready", pause=2)


def ensure_runtime(key: str, role_arn: str, pool: dict | None) -> dict:
    control = session.client("bedrock-agentcore-control")
    wanted = wanted_runtime(key, role_arn, pool)
    found = find_runtime()
    if found is None:
        created = retry_until_role_ready(
            lambda: control.create_agent_runtime(agentRuntimeName=AGENT_NAME, tags=TAGS, **wanted), "role")
        runtime = wait_runtime_ready(created["agentRuntimeId"])
        say(f"runtime {AGENT_NAME}", "created")
        return runtime
    current = wait_runtime_ready(found["agentRuntimeId"])
    if runtime_matches(current, wanted):
        say(f"runtime {AGENT_NAME}", "unchanged")
        return current
    control.update_agent_runtime(agentRuntimeId=current["agentRuntimeId"], **wanted)
    runtime = wait_runtime_ready(current["agentRuntimeId"])
    say(f"runtime {AGENT_NAME}", f"updated to version {runtime['agentRuntimeVersion']}")
    return runtime


# ---- Lambda -----------------------------------------------------------------------------------
def lambda_environment(runtime_arn: str, pool: dict | None, code_version: str = "") -> dict:
    """`code_version` names the agent code now on the runtime. A session keeps the code it started with, so the
    function starts runs on a session named after the version: new code gets a new session at once."""
    env = {**shared_environment(), "TB_RUNTIME_ARN": runtime_arn, "TB_RUNTIME_AUTH": RUNTIME_AUTH,
           "TB_KEY_PARAM": KEY_PARAM, "TB_REGION": REGION}
    if code_version:
        env["TB_CODE_VERSION"] = code_version
    env["PYDANTIC_DISABLE_PLUGINS"] = "__all__"  # none are used, and looking for them slows a cold start
    for name in ("TB_RUNS_PER_DAY", "TB_RUNS_AT_ONCE",  # the API's own limits (api/services.py) unless given here
                 "TB_LIBRARY_UPLOAD"):  # staff may add documents unless this is "off" (api/added_routes.py)
        if os.environ.get(name):
            env[name] = os.environ[name]
    if pool:
        env.update({"TB_PASSWORD_PARAM": PASSWORD_PARAM, "TB_CLIENT_ID": pool["client_id"], "TB_SERVICE_USER": SERVICE_USER})
    return env


def ensure_function(zip_path: Path, key: str, role_arn: str, env: dict) -> str:
    lam = session.client("lambda")
    code_hash = package.lambda_code_sha256(zip_path)
    config = dict(Runtime="python3.12", Role=role_arn, Handler="api.handler.handler", Timeout=LAMBDA_TIMEOUT,
                  MemorySize=LAMBDA_MEMORY, Environment={"Variables": env}, Architectures=["arm64"])
    try:
        current = lam.get_function(FunctionName=FUNCTION)["Configuration"]
    except lam.exceptions.ResourceNotFoundException:
        retry_until_role_ready(lambda: lam.create_function(
            FunctionName=FUNCTION, Code={"S3Bucket": BUCKET, "S3Key": key}, Tags=TAGS, **config), "cannot be assumed")
        lam.get_waiter("function_active_v2").wait(FunctionName=FUNCTION)
        say(f"function {FUNCTION}", "created")
    else:
        state = "unchanged"
        if current["CodeSha256"] != code_hash:
            lam.update_function_code(FunctionName=FUNCTION, S3Bucket=BUCKET, S3Key=key)
            lam.get_waiter("function_updated_v2").wait(FunctionName=FUNCTION)
            state = "code updated"
        same = (current["Role"] == role_arn and current["Handler"] == config["Handler"]
                and current["Timeout"] == LAMBDA_TIMEOUT and current["MemorySize"] == LAMBDA_MEMORY
                and current.get("Environment", {}).get("Variables") == env)
        if not same:
            lam.update_function_configuration(FunctionName=FUNCTION, **{k: v for k, v in config.items() if k != "Architectures"})
            lam.get_waiter("function_updated_v2").wait(FunctionName=FUNCTION)
            state = "settings updated" if state == "unchanged" else "code and settings updated"
        say(f"function {FUNCTION}", state)
    ensure_concurrency(lam)
    return ensure_function_url()


def ensure_concurrency(lam=None) -> None:
    lam = lam or session.client("lambda")
    if lam.get_function_concurrency(FunctionName=FUNCTION).get("ReservedConcurrentExecutions") == LAMBDA_CONCURRENCY:
        say("function reserved concurrency", "unchanged")
        return
    lam.put_function_concurrency(FunctionName=FUNCTION, ReservedConcurrentExecutions=LAMBDA_CONCURRENCY)
    say("function reserved concurrency", f"set to {LAMBDA_CONCURRENCY}")


def ensure_function_url() -> str:
    lam = session.client("lambda")
    # The access key is a header of its own, so the browser asks before each new address (a preflight); it may keep
    # that answer a day (browsers keep it for at most two hours). The page may read an answer's ETag.
    cors = {"AllowOrigins": ALLOWED_ORIGINS, "AllowHeaders": ["content-type", "x-access-key"],
            "AllowMethods": ["*"], "ExposeHeaders": ["etag"], "MaxAge": 86400}
    try:
        url = lam.get_function_url_config(FunctionName=FUNCTION)
        state = "unchanged"
        current = url.get("Cors", {})
        if url["AuthType"] != "NONE" or any(current.get(name) != value for name, value in cors.items()):
            url = lam.update_function_url_config(FunctionName=FUNCTION, AuthType="NONE", Cors=cors)
            state = "updated"
    except lam.exceptions.ResourceNotFoundException:
        url = lam.create_function_url_config(FunctionName=FUNCTION, AuthType="NONE", Cors=cors)
        state = "created"
    try:
        statements = {s["Sid"] for s in json.loads(lam.get_policy(FunctionName=FUNCTION)["Policy"])["Statement"]}
    except lam.exceptions.ResourceNotFoundException:
        statements = set()
    if "url-invoke-url" not in statements:
        lam.add_permission(FunctionName=FUNCTION, StatementId="url-invoke-url", Action="lambda:InvokeFunctionUrl",
                           Principal="*", FunctionUrlAuthType="NONE")
        state = "created" if state == "created" else "updated"
    if "url-invoke-function" not in statements:
        lam.add_permission(FunctionName=FUNCTION, StatementId="url-invoke-function", Action="lambda:InvokeFunction",
                           Principal="*", InvokedViaFunctionUrl=True)
        state = "created" if state == "created" else "updated"
    say("function web address", state)
    return url["FunctionUrl"]


def warm_library(url: str, access_key: str) -> None:
    """Ask for the Library list once, so the API builds and saves it now and no visitor waits for it."""
    import urllib.request
    call = urllib.request.Request(url.rstrip("/") + "/library", headers={"x-access-key": access_key})
    started = time.monotonic()
    for attempt in range(3):  # a function that was just updated may refuse the first call
        try:
            with urllib.request.urlopen(call, timeout=120) as answer:
                answer.read()
            say("library list", f"built in {time.monotonic() - started:.1f} s")
            return
        except Exception as error:
            last = error
            time.sleep(3)
    say("library list", f"not built ({type(last).__name__}); the first visitor builds it")


# ---- Whole deploy -----------------------------------------------------------------------------
def deploy(source_root: Path, refresh_deps: bool = False, skip_page: bool = False) -> dict:
    print(f"Deploying '{PREFIX}' to {REGION}\n")
    ensure_bucket()
    access_key = ensure_parameter(KEY_PARAM)
    BUILD_DIR.mkdir(exist_ok=True)
    KEY_FILE.write_text(access_key + "\n")
    KEY_FILE.chmod(0o600)
    pool = ensure_pool() if RUNTIME_AUTH == "jwt" else None
    outside["allowed"] = ensure_outside_key()
    agent_role = ensure_role(AGENT_ROLE, agent_trust(), agent_policy(knowledge_base_id()))
    agent_zip, agent_hash = package.build("agent", source_root, BUILD_DIR, refresh_deps)
    agent_key = upload_code(agent_zip, AGENT_CODE_PREFIX)
    say(f"agent package {agent_hash}", f"{agent_zip.stat().st_size / 1e6:.1f} MB")
    runtime = ensure_runtime(agent_key, agent_role, pool)
    api_role = ensure_role(API_ROLE, api_trust(), api_policy(runtime["agentRuntimeArn"]))
    api_zip, api_hash = package.build("api", source_root, BUILD_DIR, refresh_deps)
    api_key = upload_code(api_zip, API_CODE_PREFIX)
    say(f"api package {api_hash}", f"{api_zip.stat().st_size / 1e6:.1f} MB")
    code_version = f"{agent_hash[:8]}v{runtime.get('agentRuntimeVersion', '')}"
    url = ensure_function(api_zip, api_key, api_role,
                          lambda_environment(runtime["agentRuntimeArn"], pool, code_version))
    warm_library(url, access_key)
    page = None if skip_page else web_hosting.publish(session, WEB_APP, TAGS, url, say)
    result = {"bucket": BUCKET, "runtime_id": runtime["agentRuntimeId"], "runtime_arn": runtime["agentRuntimeArn"],
              "function_url": url, "web_page": page, "access_key_parameter": KEY_PARAM}
    BUILD_DIR.mkdir(exist_ok=True)
    (BUILD_DIR / "deployed.json").write_text(json.dumps(result, indent=1))
    print(f"\nWeb page:    {page or '(not published)'}\nAPI address: {url}\n"
          f"Access key:  in infra/.build/{KEY_FILE.name}, or aws ssm get-parameter --name {KEY_PARAM} "
          f"--with-decryption --query Parameter.Value --output text --profile {PROFILE} --region {REGION}")
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--source-root", type=Path, default=DEFAULT_SOURCE_ROOT, help="folder holding core/, agents/, api/")
    parser.add_argument("--refresh-deps", action="store_true", help="fetch the dependencies again")
    parser.add_argument("--skip-page", action="store_true", help="do not build and publish the web page")
    args = parser.parse_args()
    deploy(args.source_root.resolve(), args.refresh_deps, args.skip_page)


if __name__ == "__main__":
    main()
