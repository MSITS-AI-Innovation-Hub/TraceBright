"""Failure codes and the one plain message each of them shows to staff."""

_MESSAGES = {
    "no_sources_found": "TraceBright found no law, rule or MDRS document that matches this request. "
                        "Try naming the program or the type of review.",
    "source_unreachable": "{site} did not respond. TraceBright used the copy saved on {date}.",
    "site_not_allowed": "{site} is not on the list of official sites, so TraceBright did not open it.",
    "researcher_timeout": "The research on {angle} ran out of time. What it had found is included.",
    "thin_coverage": "TraceBright found little on {angle}. Check this part of the draft with extra care.",
    "model_error": "The AI model did not answer after several tries. Nothing is lost: try again in a few minutes.",
    "model_limit": "{model} has reached this account's daily limit. Nothing is lost: pick another model, or try "
                   "again tomorrow.",
    "model_not_available": "{model} is not answering on this account right now. Pick another model.",
    # A draft stops with one of these when a model fails and no other model takes over (agents/ladder.py).
    "model_failed": "{model} did not answer, even on a second try. Try again in a few minutes.",
    "daily_limit": "This model's daily limit is reached. Switch models in Settings.",
    "credit_out": "OpenRouter credit has run out. Switch models in Settings.",
    "key_refused": "OpenRouter did not accept its key. Switch models in Settings.",
    "outside_closed": "OpenRouter cannot be used here just now. Switch models in Settings.",
    "papers_held": "This draft would send MDRS working papers to OpenRouter, which is not allowed. Switch models "
                   "in Settings.",
    "draft_invalid": "The draft did not come out in the required format, even after a second try. "
                     "The research is saved. Try again.",
    "plan_invalid": "TraceBright could not plan the research for this request, even after a second try. "
                    "Try rewording the request, for example by naming the program and the type of review.",
    "unexpected": "Something went wrong that TraceBright did not expect. What was done so far is saved. Try again.",
    "stalled": "This draft stopped making progress and was closed. Try again.",
    "quote_not_found": "The quoted words were not found in this section. "
                       "Check the source before relying on this step.",
    "quote_in_other_section": "The quoted words were not found in this section. They appear in {section}.",
    "section_not_found": "This section is not in the TraceBright library.",
    "quote_too_short": "The quoted words are too few to check.",
    "not_read_this_run": "This source was cited without being read during this run.",
    "number_not_in_quote": "The step says \"{number}\", but the quoted source text does not.",
}

_DEFAULTS = {
    "site": "An official site",
    "date": "an earlier date",
    "angle": "one topic",
    "model": "That model",
    "section": "another section",
    "number": "a number",
}

CODES = frozenset(_MESSAGES)

CITATION_CODES = frozenset({
    "quote_not_found", "quote_in_other_section", "section_not_found",
    "quote_too_short", "not_read_this_run", "number_not_in_quote",
})


class _Details(dict):
    def __missing__(self, key):
        return _DEFAULTS.get(key, "")


def message_for(code: str, **details: str) -> str:
    """The plain message for a failure code. Unknown codes get a general message, never the code itself."""
    template = _MESSAGES.get(code)
    if template is None:
        return "Something went wrong that TraceBright did not expect. What was done so far is saved."
    return template.format_map(_Details(details))
