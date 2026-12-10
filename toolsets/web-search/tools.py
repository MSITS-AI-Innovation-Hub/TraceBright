"""Search official government sites on the web, and save a page so it can be cited."""
from strands import tool

from core.runs import RunContext
from toolsets._shared import aws
from toolsets._shared.capture import (ToolError, fetch_official, host_allowed, page_text, save_capture,
                                      search_domains, to_text, tool_result, unreachable, url_allowed)
from toolsets._shared.lookup import guarded
from toolsets._shared.text import squash

SNIPPET_CHARS = 500
MAX_RESULTS = 6
BUDGET_USED_UP = "The search budget for this run is used up. Use the library or another source instead."
SERVICE = "web-search"
NOT_AVAILABLE = "Web search is not available on this account; use the library and the official sources."
NOTICE = ("Web search is not available on this account, so this draft was researched from the library "
          "and the official sources only.")


def denied(error: Exception) -> bool:
    """The account refuses the call (a permission problem), as opposed to the service being down."""
    code = getattr(error, "response", {}).get("Error", {}).get("Code", "") if hasattr(error, "response") else ""
    text = f"{code} {type(error).__name__} {error}"
    return any(word in text for word in ("AccessDenied", "Unauthorized", "not authorized", "explicit deny"))


def make_tools(run: RunContext, searcher=None) -> list:
    @tool
    @guarded
    def web_search(query: str, sites: list[str] | None = None) -> str:
        """Search official government sites on the web. Each result is a short snippet and an address. Nothing found this way can be cited until it is opened with open_official_page.

        Args:
            query: What to look for, in plain words (up to 200 characters).
            sites: Optional. Limit the search to these domains, for example ["ssa.gov", "ecfr.gov"]. Only official sites are allowed.
        """
        for site in sites or []:
            if not host_allowed(site):
                raise ToolError("site_not_allowed", site=site)
        if SERVICE in run.switched_off:
            return NOT_AVAILABLE
        if not run.search_budget.take():
            return BUDGET_USED_UP
        include = [site.lower().rstrip(".") for site in sites] if sites else search_domains()
        try:
            response = aws.agentcore_client().invoke_web_search(
                webSearchId="web-search.v1", searchQuery=query[:200], maxResults=MAX_RESULTS,
                filters={"domainFilter": {"include": include}})
        except Exception as error:
            if denied(error):
                run.switch_off(SERVICE, NOTICE)
                return NOT_AVAILABLE
            raise unreachable("The web search service") from None
        rows = []
        for item in response.get("results", []):
            url = item.get("url", "")
            if not url_allowed(url):
                continue
            rows.append(f"{len(rows) + 1}. {squash(item.get('title', '')) or url}\n   {url}\n   "
                        f"{squash(item.get('text', ''))[:SNIPPET_CHARS]}")
        if not rows:
            return "The search found no official pages. Try different words."
        return "\n".join([f"{len(rows)} official pages found. These are not citable yet: "
                          "open one with open_official_page to save it."] + rows)

    @tool
    @guarded
    def open_official_page(url: str, start: int = 0) -> str:
        """Open one page or PDF on an official government site and save it, so that it can be cited. Only sites ending in .gov (and a short list of other official hosts) are allowed.

        Args:
            url: The full address, for example one returned by web_search.
            start: Optional. Character to start from, when an earlier answer said the text continues.
        """
        fetched = fetch_official(url)
        title, text = page_text(fetched)
        if not text:
            return "That page has no text TraceBright could read (it may be a scanned image or a script-only page)."
        label = title or fetched.file_name or fetched.host
        state = fetched.host.endswith((".ms.gov", ".ms.us"))
        captured = save_capture(
            run, fetched, "web-search", f"{label[:140]} ({fetched.host})", label[:200], text=text,
            kind="guidance", jurisdiction="mississippi" if state else "federal", status="unknown",
            status_note=f"Found on the web and saved on {fetched.retrieved} from {fetched.host}. "
                        "It is not part of the reviewed library; check that it is the current version.")
        return to_text(tool_result(captured, run, start=start,
                                   notice="Saved from the web. Cite it only with the status shown."))

    return [web_search, open_official_page]
