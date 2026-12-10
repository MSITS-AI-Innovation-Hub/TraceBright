"""The AWS side: the access key in Parameter Store, and starting a run on the AgentCore runtime.

This account blocks roles from calling AgentCore, so by default the function signs in to Cognito as a
service user and calls the runtime's HTTPS address with a Bearer token (see infra/README.md).
With TB_RUNTIME_AUTH=iam it calls the runtime with its own role instead.
"""
import json
import logging
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Callable, Mapping

from core.runs import RunRequest
from core.settings import REGION

from api.services import StartFailed

log = logging.getLogger(__name__)

KEY_SECONDS = 300
MIN_SESSION_CHARS = 33
START_FAILED = "TraceBright could not start the draft just now. Nothing was saved. Try again in a minute."


class CachedParameter:
    """A Parameter Store value, read again after a few minutes."""

    def __init__(self, ssm, name: str, seconds: int = KEY_SECONDS, clock: Callable[[], float] = time.monotonic):
        self.ssm, self.name, self.seconds, self.clock = ssm, name, seconds, clock
        self._value: str | None = None
        self._expires = 0.0

    def __call__(self) -> str:
        if self._value is None or self.clock() >= self._expires:
            self._value = self.ssm.get_parameter(Name=self.name, WithDecryption=True)["Parameter"]["Value"]
            self._expires = self.clock() + self.seconds
        return self._value


def session_id(run_id: str) -> str:
    """One runtime session per run. The runtime wants at least 33 characters."""
    return f"tracebright-{run_id}".ljust(MIN_SESSION_CHARS, "-")


class AgentRuntime:
    def __init__(self, env: Mapping[str, str], ssm, cognito=None, agentcore=None,
                 urlopen=urllib.request.urlopen, clock: Callable[[], float] = time.time):
        self.env = env
        self.ssm = ssm
        self.cognito = cognito
        self.agentcore = agentcore
        self.urlopen = urlopen
        self.clock = clock
        self._token: str | None = None
        self._token_expires = 0.0
        self._password = CachedParameter(ssm, env.get("TB_PASSWORD_PARAM", ""), seconds=3600)

    def _access_token(self) -> str:
        if self._token is None or self._token_expires < self.clock() + 60:
            if self.cognito is None:
                import boto3
                from botocore import UNSIGNED
                from botocore.config import Config
                self.cognito = boto3.client("cognito-idp", region_name=self.env.get("TB_REGION", REGION),
                                            config=Config(signature_version=UNSIGNED))
            result = self.cognito.initiate_auth(
                ClientId=self.env["TB_CLIENT_ID"], AuthFlow="USER_PASSWORD_AUTH",
                AuthParameters={"USERNAME": self.env["TB_SERVICE_USER"], "PASSWORD": self._password()},
            )["AuthenticationResult"]
            self._token = result["AccessToken"]  # the access token; the id token is refused
            self._token_expires = self.clock() + result["ExpiresIn"]
        return self._token

    def __call__(self, request: RunRequest) -> None:
        payload = json.dumps(request.model_dump(mode="json")).encode("utf-8")
        session = session_id(request.run_id)
        try:
            if self.env.get("TB_RUNTIME_AUTH", "jwt") == "iam":
                self._invoke_signed(payload, session)
            else:
                self._invoke_with_token(payload, session)
        except StartFailed:
            raise
        except Exception as error:
            body = error.read()[:500] if isinstance(error, urllib.error.HTTPError) else b""
            log.error("starting run %s failed: %r %s", request.run_id, error, body)
            raise StartFailed(START_FAILED) from error

    def _invoke_with_token(self, payload: bytes, session: str) -> None:
        region = self.env.get("TB_REGION", REGION)
        url = (f"https://bedrock-agentcore.{region}.amazonaws.com/runtimes/"
               + urllib.parse.quote(self.env["TB_RUNTIME_ARN"], safe="") + "/invocations?qualifier=DEFAULT")
        call = urllib.request.Request(url, data=payload, headers={
            "Authorization": "Bearer " + self._access_token(), "Content-Type": "application/json",
            "X-Amzn-Bedrock-AgentCore-Runtime-Session-Id": session})
        with self.urlopen(call, timeout=60) as answer:
            answer.read()

    def _invoke_signed(self, payload: bytes, session: str) -> None:
        if self.agentcore is None:
            import boto3
            self.agentcore = boto3.client("bedrock-agentcore", region_name=self.env.get("TB_REGION", REGION))
        self.agentcore.invoke_agent_runtime(
            agentRuntimeArn=self.env["TB_RUNTIME_ARN"], runtimeSessionId=session,
            payload=payload, qualifier="DEFAULT", contentType="application/json")
