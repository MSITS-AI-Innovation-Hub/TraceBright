"""Which AWS services the agent's role may use, checked from inside the runtime at the start of each run.

This account's organisation policy blocks some AgentCore calls from roles (infra/README.md). A run must work
either way, so what is not usable is switched off for the run and named in a notice staff see.
"""
import logging

from agents.stores import Settings

log = logging.getLogger(__name__)

DENIED_WORDS = ("AccessDenied", "Unauthorized", "not authorized", "explicit deny")
KB_NOTICE = ("Search by meaning (the Knowledge Base) could not be used on this run, so the library was searched "
             "by keywords only. Sections worded differently from the request may have been missed.")


def _outcome(call) -> str:
    try:
        call()
        return "ok"
    except Exception as error:
        code = getattr(error, "response", {}).get("Error", {}).get("Code", "") if hasattr(error, "response") else ""
        text = f"{code} {type(error).__name__} {error}"
        if any(word in text for word in DENIED_WORDS):
            return "denied"
        log.warning("access check failed: %s", text[:300])
        return f"failed ({type(error).__name__})"


def _client(service: str):
    import boto3
    from core.settings import REGION
    return boto3.client(service, region_name=REGION)


def check_access(settings: Settings, kb_client=None, web_client=None, memory_client=None) -> dict[str, str]:
    """"ok", "denied", "not set" or "failed (...)" for the Knowledge Base, web search and AgentCore Memory."""
    result = {}
    if settings.kb_id:
        kb = kb_client or _client("bedrock-agent-runtime")
        result["knowledge_base"] = _outcome(lambda: kb.retrieve(
            knowledgeBaseId=settings.kb_id, retrievalQuery={"text": "case review"},
            retrievalConfiguration={"vectorSearchConfiguration": {"numberOfResults": 1}}))
    else:
        result["knowledge_base"] = "not set"
    web = web_client or _client("bedrock-agentcore")
    result["web_search"] = _outcome(lambda: web.invoke_web_search(
        webSearchId="web-search.v1", searchQuery="vocational rehabilitation", maxResults=1,
        filters={"domainFilter": {"include": ["gov"]}}))
    memory = memory_client or _client("bedrock-agentcore-control")
    result["memory"] = _outcome(lambda: memory.list_memories(maxResults=1))
    log.info("access from the runtime: %s", result)
    return result
