"""govinfo.gov: search its collections and read one document. The key lives in Parameter Store; the agent never sees it."""
import json
import re

from strands import tool

from core.runs import RunContext
from toolsets._shared import aws
from toolsets._shared.capture import ToolError, fetch_official, page_text, save_capture, to_text, tool_result
from toolsets._shared.lookup import guarded
from toolsets._shared.text import squash

API = "https://api.govinfo.gov"
KEY_NAME = "/tracebright/govinfo-key"
NOT_SET_UP = ("govinfo is not set up: no govinfo key is stored for TraceBright, so this source is not available. "
              "Use another source for now.")
CODE = re.compile(r"^[A-Za-z0-9]+$")
ID = re.compile(r"^[A-Za-z0-9._-]+$")
USCODE = re.compile(r"^USCODE-(\d{4})-title(\d+)-.*-sec([A-Za-z0-9-]+)$")


def make_tools(run: RunContext, searcher=None) -> list:
    cache: dict[str, str] = {}

    def key() -> str | None:
        if "key" not in cache:
            value = aws.ssm_parameter(KEY_NAME)
            if value:
                cache["key"] = value
        return cache.get("key")

    @tool
    @guarded
    def govinfo_search(query: str, collection: str | None = None) -> str:
        """Search govinfo.gov, the Government Publishing Office, by words. Results are not citable until read with govinfo_document.

        Args:
            query: Words to look for.
            collection: Optional. A govinfo collection code such as USCODE, CFR, FR or GAOREPORTS.
        """
        if collection and not CODE.match(collection):
            return "The collection must be a short code such as USCODE or FR."
        api_key = key()
        if not api_key:
            return NOT_SET_UP
        text = f"{query[:200]} collection:({collection.upper()})" if collection else query[:200]
        body = json.dumps({"query": text, "pageSize": 8, "offsetMark": "*",
                           "sorts": [{"field": "score", "sortOrder": "DESC"}]}).encode("utf-8")
        fetched = fetch_official(f"{API}/search", data=body,
                                 headers={"X-Api-Key": api_key, "Content-Type": "application/json"})
        results = json.loads(fetched.text).get("results", [])
        if not results:
            return "No govinfo documents matched. Try different words or another collection."
        lines = [f"{len(results)} govinfo documents shown. Read one with govinfo_document before citing it."]
        for number, item in enumerate(results, 1):
            granule = f", granule_id: {item['granuleId']}" if item.get("granuleId") else ""
            lines.append(f"{number}. {squash(item.get('title', ''))} ({item.get('collectionCode', '')}, "
                         f"issued {item.get('dateIssued', '')}) [package_id: {item.get('packageId', '')}{granule}]")
        return "\n".join(lines)

    @tool
    @guarded
    def govinfo_document(package_id: str, granule_id: str | None = None, start: int = 0) -> str:
        """Read the text of one govinfo document, for example a U.S. Code section, by its package id and granule id from govinfo_search.

        Args:
            package_id: The govinfo package id, for example USCODE-2024-title29.
            granule_id: Optional. The part of the package to read, for example USCODE-2024-title29-chap16-subchapV-sec794.
            start: Optional. Character to start from, when an earlier answer said the text continues.
        """
        if not ID.match(package_id) or (granule_id and not ID.match(granule_id)):
            return "The package id and granule id may hold letters, digits, dots and hyphens only."
        api_key = key()
        if not api_key:
            return NOT_SET_UP
        headers = {"X-Api-Key": api_key}
        base = f"{API}/packages/{package_id}" + (f"/granules/{granule_id}" if granule_id else "")
        try:
            summary = json.loads(fetch_official(f"{base}/summary", headers=headers).text)
            fetched = fetch_official(f"{base}/htm", headers=headers)
        except ToolError as error:
            if error.code == "not_found":
                return "govinfo has no readable text for that package and granule. Check the ids from govinfo_search."
            raise
        text = page_text(fetched)[1]
        matched = USCODE.match(granule_id or "")
        title = squash(summary.get("title", "")) or package_id
        citation = f"{matched.group(2)} U.S.C. {matched.group(3)}" if matched else f"{title} ({granule_id or package_id})"
        captured = save_capture(
            run, fetched, "govinfo", citation, title, text=text,
            url=summary.get("detailsLink") or f"https://www.govinfo.gov/app/details/{package_id}",
            kind="law" if matched else "guidance", jurisdiction="federal",
            status="in_force" if matched else "unknown",
            status_note=f"From govinfo, {summary.get('collectionName', 'collection')} package {package_id}, "
                        f"issued {summary.get('dateIssued', 'unknown date')}. Later changes may not be included.")
        return to_text(tool_result(captured, run, start=start))

    return [govinfo_search, govinfo_document]
