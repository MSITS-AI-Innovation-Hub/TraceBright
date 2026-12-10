"""Delete everything deploy.py created, newest first, then check that nothing is left.

    AWS_PROFILE=tracebright .venv/bin/python infra/teardown.py [--yes] [--keep-data]

It lists what it will delete and asks you to type the name prefix. The data bucket holds the
library and every run, so --keep-data leaves it (and the code in it is deleted either way).
"""
import argparse
import sys
import time
from pathlib import Path

from botocore.exceptions import ClientError

sys.path.insert(0, str(Path(__file__).parent))
import deploy  # noqa: E402
import web_hosting  # noqa: E402
from deploy import session  # noqa: E402


def say(what: str, state: str) -> None:
    deploy.say(what, state)


def attempt(label: str, call) -> bool:
    try:
        call()
        say(label, "deleted")
        return True
    except ClientError as error:
        code = error.response["Error"]["Code"]
        if code in ("ResourceNotFoundException", "NoSuchEntity", "NoSuchBucket", "ParameterNotFound", "404"):
            say(label, "not there")
            return True
        say(label, f"FAILED: {error.response['Error']['Message'][:120]}")
        return False


def delete_function() -> bool:
    lam = session.client("lambda")
    ok = attempt(f"function web address", lambda: lam.delete_function_url_config(FunctionName=deploy.FUNCTION))
    ok &= attempt(f"function {deploy.FUNCTION}", lambda: lam.delete_function(FunctionName=deploy.FUNCTION))
    logs = session.client("logs")
    ok &= attempt("function log group", lambda: logs.delete_log_group(logGroupName=f"/aws/lambda/{deploy.FUNCTION}"))
    return ok


def delete_runtime() -> bool:
    control = session.client("bedrock-agentcore-control")
    found = deploy.find_runtime()
    if not found:
        say(f"runtime {deploy.AGENT_NAME}", "not there")
        return True
    runtime_id = found["agentRuntimeId"]
    for page in control.get_paginator("list_agent_runtime_endpoints").paginate(agentRuntimeId=runtime_id):
        for endpoint in page["runtimeEndpoints"]:
            if endpoint["name"] != "DEFAULT":  # DEFAULT goes with the runtime
                attempt(f"endpoint {endpoint['name']}", lambda: control.delete_agent_runtime_endpoint(
                    agentRuntimeId=runtime_id, endpointName=endpoint["name"]))
    if not attempt(f"runtime {deploy.AGENT_NAME}", lambda: control.delete_agent_runtime(agentRuntimeId=runtime_id)):
        return False

    def gone():
        return True if deploy.find_runtime() is None else None

    deploy.waiter(gone, "runtime delete", seconds=600, pause=5)
    say("runtime gone", "confirmed")
    logs = session.client("logs")
    group_prefix = f"/aws/bedrock-agentcore/runtimes/{deploy.AGENT_NAME}-"
    for page in logs.get_paginator("describe_log_groups").paginate(logGroupNamePrefix=group_prefix):
        for group in page["logGroups"]:
            attempt(f"log group {group['logGroupName'][-30:]}", lambda: logs.delete_log_group(logGroupName=group["logGroupName"]))
    return True


def delete_pool() -> bool:
    cognito = session.client("cognito-idp")
    pools = [p for page in cognito.get_paginator("list_user_pools").paginate(MaxResults=60)
             for p in page["UserPools"] if p["Name"] == deploy.POOL_NAME]
    if not pools:
        say(f"sign-in pool {deploy.POOL_NAME}", "not there")
        return True
    return attempt(f"sign-in pool {deploy.POOL_NAME}", lambda: cognito.delete_user_pool(UserPoolId=pools[0]["Id"]))


def delete_parameters() -> bool:
    ssm = session.client("ssm")
    return all([attempt(f"parameter {name}", lambda name=name: ssm.delete_parameter(Name=name))
                for name in (deploy.KEY_PARAM, deploy.PASSWORD_PARAM)])


def delete_secret() -> bool:
    """The OpenRouter key, when a deploy stored one. Deleted at once, with no waiting period."""
    store = session.client("secretsmanager")
    return attempt(f"secret {deploy.OUTSIDE_SECRET}", lambda: store.delete_secret(
        SecretId=deploy.OUTSIDE_SECRET, ForceDeleteWithoutRecovery=True))


def delete_role(name: str) -> bool:
    iam = session.client("iam")
    try:
        for policy in iam.list_role_policies(RoleName=name)["PolicyNames"]:
            iam.delete_role_policy(RoleName=name, PolicyName=policy)
        for policy in iam.list_attached_role_policies(RoleName=name)["AttachedPolicies"]:
            iam.detach_role_policy(RoleName=name, PolicyArn=policy["PolicyArn"])
    except iam.exceptions.NoSuchEntityException:
        say(f"role {name}", "not there")
        return True
    return attempt(f"role {name}", lambda: iam.delete_role(RoleName=name))


def bucket_objects(bucket: str) -> int:
    s3 = session.client("s3")
    return sum(len(page.get("Versions", [])) for page in s3.get_paginator("list_object_versions").paginate(Bucket=bucket))


def empty_and_delete_bucket(only_prefixes: list[str] | None = None) -> bool:
    s3 = session.client("s3")
    try:
        s3.head_bucket(Bucket=deploy.BUCKET)
    except ClientError:
        say("data bucket", "not there")
        return True
    prefixes = only_prefixes or [""]
    for prefix in prefixes:
        for page in s3.get_paginator("list_object_versions").paginate(Bucket=deploy.BUCKET, Prefix=prefix):
            items = [{"Key": o["Key"], "VersionId": o["VersionId"]} for o in page.get("Versions", []) + page.get("DeleteMarkers", [])]
            if items:
                s3.delete_objects(Bucket=deploy.BUCKET, Delete={"Objects": items, "Quiet": True})
    if only_prefixes:
        say("code in data bucket", "deleted")
        return True
    return attempt("data bucket", lambda: s3.delete_bucket(Bucket=deploy.BUCKET))


def left_behind() -> list[str]:
    """Anything still carrying the project prefix, found by list calls."""
    p, u = deploy.PREFIX, deploy.UNDERSCORE
    found: list[str] = []
    lam, iam, s3 = session.client("lambda"), session.client("iam"), session.client("s3")
    found += [f"function {f['FunctionName']}" for page in lam.get_paginator("list_functions").paginate()
              for f in page["Functions"] if f["FunctionName"].startswith(p)]
    control = session.client("bedrock-agentcore-control")
    found += [f"runtime {r['agentRuntimeName']}" for page in control.get_paginator("list_agent_runtimes").paginate()
              for r in page["agentRuntimes"] if r["agentRuntimeName"].startswith(u)]
    found += [f"memory {m.get('id')}" for m in control.list_memories().get("memories", []) if str(m.get("id", "")).startswith(u)]
    found += [f"role {r['RoleName']}" for page in iam.get_paginator("list_roles").paginate()
              for r in page["Roles"] if r["RoleName"].startswith(u)]
    found += [f"bucket {b['Name']}" for b in s3.list_buckets()["Buckets"] if b["Name"].startswith(deploy.BUCKET_BASE)]
    found += [f"web app {a['name']}" for a in session.client("amplify").list_apps()["apps"] if a["name"].startswith(p)]
    cognito = session.client("cognito-idp")
    found += [f"pool {pool['Name']}" for page in cognito.get_paginator("list_user_pools").paginate(MaxResults=60)
              for pool in page["UserPools"] if pool["Name"].startswith(u)]
    ssm = session.client("ssm")
    found += [f"parameter {x['Name']}" for page in ssm.get_paginator("describe_parameters").paginate(
        ParameterFilters=[{"Key": "Path", "Option": "Recursive", "Values": [f"/{p}"]}]) for x in page["Parameters"]]
    found += [f"secret {x['Name']}" for page in session.client("secretsmanager").get_paginator("list_secrets").paginate(
        Filters=[{"Key": "name", "Values": [f"{p}/"]}]) for x in page["SecretList"]]
    logs = session.client("logs")
    found += [f"log group {g['logGroupName']}" for page in logs.get_paginator("describe_log_groups").paginate(
        logGroupNamePrefix=f"/aws/bedrock-agentcore/runtimes/{u}") for g in page["logGroups"]]
    return found


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--yes", action="store_true", help="do not ask for confirmation")
    parser.add_argument("--keep-data", action="store_true", help="keep the data bucket (library and runs)")
    args = parser.parse_args()

    existing = left_behind()
    print(f"Found with the prefix '{deploy.PREFIX}':")
    for item in existing or ["(nothing)"]:
        print("  ", item)
    if any(item.startswith("bucket") for item in existing) and not args.keep_data:
        print(f"The data bucket holds {bucket_objects(deploy.BUCKET)} stored object versions and will be deleted.")
    if existing and not args.yes:
        if input(f"Type '{deploy.PREFIX}' to delete these: ").strip() != deploy.PREFIX:
            print("Nothing deleted.")
            return 1
    started = time.time()
    results = [web_hosting.delete(session, deploy.WEB_APP, say), delete_function(), delete_runtime(), delete_pool(), delete_parameters(), delete_secret(),
               delete_role(deploy.API_ROLE), delete_role(deploy.AGENT_ROLE)]
    results.append(empty_and_delete_bucket([deploy.AGENT_CODE_PREFIX, deploy.API_CODE_PREFIX] if args.keep_data else None))
    remaining = left_behind()
    if args.keep_data:
        remaining = [r for r in remaining if not r.startswith("bucket")]
    print(f"\nChecked again after {time.time() - started:.0f} seconds.")
    if remaining or not all(results):
        print("Still there:", *(remaining or ["(a delete failed, see above)"]), sep="\n  ")
        return 2
    print(f"Nothing named '{deploy.PREFIX}' is left.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
