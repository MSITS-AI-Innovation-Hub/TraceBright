"""Settings that more than one part reads."""
import os
import re
from dataclasses import dataclass

from pydantic import BaseModel


AWS = "aws"
OPENROUTER = "openrouter"  # the one service outside the agency's AWS account a draft may be written through


class ModelChoice(BaseModel):
    model_id: str
    label: str
    rank: int  # lower is better
    provider: str = AWS  # where the model is called: "aws" (Bedrock), or "openrouter"


# Best first. The web page offers only the ones that answer on the account.
MODELS = [
    ModelChoice(model_id="us.anthropic.claude-opus-5-5", label="Claude Opus 5.5", rank=1),
    ModelChoice(model_id="us.anthropic.claude-sonnet-5-5", label="Claude Sonnet 5.5", rank=2),
    ModelChoice(model_id="us.anthropic.claude-opus-4-6-v1", label="Claude Opus 4.6", rank=3),
    ModelChoice(model_id="us.anthropic.claude-sonnet-4-6", label="Claude Sonnet 4.6", rank=4),
    # Enabled on the account on 2026-11-25, each with a daily limit of its own: more steps for a run to carry on
    # with when the model it started on is refused for the day (agents/ladder.py).
    ModelChoice(model_id="us.anthropic.claude-opus-4-5-20251101-v1:0", label="Claude Opus 4.5", rank=5),
    ModelChoice(model_id="us.anthropic.claude-sonnet-4-5-20250929-v1:0", label="Claude Sonnet 4.5", rank=6),
    ModelChoice(model_id="us.anthropic.claude-haiku-4-5-20251001-v1:0", label="Claude Haiku 4.5", rank=7),
    # Outside the AWS account, through OpenRouter (agents/openrouter.py). Offered only where the deployment
    # allows outside models and staff have not switched AWS models on (core/modes.py). They carry the plain model
    # name; `provider` says where they run. They rank after every AWS model so none is ever the model a run falls
    # back on where the deployment hands over (TB_HAND_OVER=on).
    ModelChoice(model_id="anthropic/claude-opus-5.5", label="Claude Opus 5.5", rank=11, provider=OPENROUTER),
    ModelChoice(model_id="anthropic/claude-sonnet-5.5", label="Claude Sonnet 5.5", rank=12, provider=OPENROUTER),
    ModelChoice(model_id="anthropic/claude-haiku-5.5", label="Claude Haiku 5.5", rank=13, provider=OPENROUTER),
]
AWS_MODELS = [m for m in MODELS if m.provider == AWS]          # called through Bedrock on the agency's account
OUTSIDE_MODELS = [m for m in MODELS if m.provider != AWS]


def is_outside(model_id: str | None) -> bool:
    """Whether this model is called outside the agency's AWS account."""
    return any(m.model_id == model_id for m in OUTSIDE_MODELS)


def provider_of(model_id: str | None) -> str:
    """Where a model is called: "aws" unless it is one of the outside models."""
    return next((m.provider for m in MODELS if m.model_id == model_id), AWS)


def label_of(model_id: str) -> str:
    """A model's name as staff read it; an id TraceBright does not keep is shown as it is."""
    return next((m.label for m in MODELS if m.model_id == model_id), model_id)


_MODEL_ID = re.compile(r"claude-(opus|sonnet|haiku)-(\d+)(?:[-.](\d))?(?:-\d{8})?(?:-v\d+(?::\d+)?)?$")


def short_name(model_id: str) -> str:
    """A model's short name, as a draft lists its models: the label without "Claude " ("Haiku 5.5"). An id
    TraceBright does not keep is named from the id itself ("Sonnet 9.1"), or shown as it is."""
    if any(m.model_id == model_id for m in MODELS):
        return label_of(model_id).removeprefix("Claude ")
    found = _MODEL_ID.search(model_id or "")
    if not found:
        return model_id
    family, major, minor = found.groups()
    return f"{family.capitalize()} {major}" + (f".{minor}" if minor else "")


def hand_over(env=os.environ) -> bool:
    """Whether a role whose model fails moves to another model (TB_HAND_OVER=on, set at deploy). Off unless set:
    a failed call is made once more on the same model, and then the draft stops with a short reason
    (agents/ladder.py). On restores the old ladder of models, and carrying on across providers."""
    return env.get("TB_HAND_OVER", "").strip().lower() == "on"

# The model a run uses unless the user picks another. Sonnet 4.6 met every definition-of-done target in the
# cloud (2026-11-27), while Opus 4.6 ran into the Hub account's daily token limit, once in the middle of a run.
# Opus stays on the list for anyone who wants it.
DEFAULT_MODEL = "us.anthropic.claude-sonnet-4-6"

# The model that reads sources and quotes them (the researchers). "same" means the run's own model.
# The lead and the writers always use the model the run was started with, and the draft records that one.
READER_MODEL = "same"

REGION = "us-east-1"

MIN_ANGLES = 2
MAX_ANGLES = 6
RESEARCHER_MINUTES = 2      # most finish in under half a minute: code reads their sections for them first
RESEARCHER_TOOL_CALLS = 15
MIN_FINDINGS_PER_ANGLE = 3
SEARCH_BUDGET_PER_RUN = 12
STALLED_AFTER_MINUTES = 10

QUOTE_MIN_CHARS = 20
QUOTE_MAX_CHARS = 1200


def default_first(choices: list[ModelChoice]) -> list[ModelChoice]:
    """The same models, with the default model first when it is among them."""
    return sorted(choices, key=lambda m: (m.model_id != DEFAULT_MODEL, m.rank))


def best_model(answering: set[str]) -> ModelChoice | None:
    """The best model among those that answer, or None if none does."""
    for choice in sorted(MODELS, key=lambda m: m.rank):
        if choice.model_id in answering:
            return choice
    return None


@dataclass(frozen=True)
class FanOut:
    """How widely a run fans out. The order of priorities is quality and reliability, then cost, then time:
    these are the knobs that move cost against time, and they never change what code checks. Each can be set
    for a deploy (or one process) with the environment variable named beside it."""
    researcher_sections: int = 0  # TB_RESEARCHER_SECTIONS: sections one researcher reads before a reading is shared out
    #                               between two or three; 0 never shares out (fewer, broader researchers: cheapest). 7 is
    #                               the fast setting: about 15 researchers, research in half the time, about a fifth dearer
    researcher_parts: int = 3     # TB_RESEARCHER_PARTS: the most researchers one reading is shared between
    writers: int = 6              # TB_WRITERS: 6 writers (five groups of sections and section 12) or 4 (three groups and section 12)
    writers_first: int = 1        # TB_WRITERS_FIRST: writers that start before the rest, so the rest read the shared prompt
    #                               from the cache at a tenth of the price; 0 starts all at once (fastest, dearest)


SECTIONS_MOST = 40  # a setup may ask for 0 to this many sections a researcher
PARTS_MOST = 8      # and for a reading to be shared between this many researchers at most


def fan_out_for(setup=None, env=os.environ) -> FanOut:
    """The fan-out of one run: the settings, with whatever the run's own setup asks for in their place."""
    usual = fan_out(env)
    if setup is None:
        return usual
    asked = setup if isinstance(setup, dict) else setup.model_dump()
    return FanOut(
        researcher_sections=usual.researcher_sections if asked.get("researcher_sections") is None else asked["researcher_sections"],
        researcher_parts=asked.get("researcher_parts") or usual.researcher_parts,
        writers=asked.get("writers") or usual.writers,
        writers_first=usual.writers_first if asked.get("writers_first") is None else asked["writers_first"])


EFFORTS = ("low", "medium", "high")  # how hard a model may be told to think, where it can be told


def fan_out(env=os.environ) -> FanOut:
    def number(name: str, default: int) -> int:
        try:
            return max(0, int(env.get(name, default)))
        except (TypeError, ValueError):
            return default

    return FanOut(researcher_sections=number("TB_RESEARCHER_SECTIONS", FanOut.researcher_sections),
                  researcher_parts=max(1, number("TB_RESEARCHER_PARTS", FanOut.researcher_parts)),
                  writers=4 if number("TB_WRITERS", FanOut.writers) == 4 else 6,
                  writers_first=number("TB_WRITERS_FIRST", FanOut.writers_first))
