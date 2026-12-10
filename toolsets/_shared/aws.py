"""The two AWS services the toolsets use: AgentCore Web Search and Parameter Store.

Tests replace the clients with `use_clients`, so no test reaches AWS.
"""
import os

REGION = os.environ.get("AWS_REGION", "us-east-1")
_agentcore = None
_ssm = None


def use_clients(agentcore=None, ssm=None) -> None:
    global _agentcore, _ssm
    _agentcore, _ssm = agentcore, ssm


def agentcore_client():
    global _agentcore
    if _agentcore is None:
        import boto3
        _agentcore = boto3.client("bedrock-agentcore", region_name=REGION)
    return _agentcore


def ssm_client():
    global _ssm
    if _ssm is None:
        import boto3
        _ssm = boto3.client("ssm", region_name=REGION)
    return _ssm


def ssm_parameter(name: str) -> str | None:
    """The value of a Parameter Store entry, or None when it does not exist or cannot be read."""
    try:
        return ssm_client().get_parameter(Name=name, WithDecryption=True)["Parameter"]["Value"]
    except Exception:
        return None
