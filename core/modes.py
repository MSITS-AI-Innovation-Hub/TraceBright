"""The two ways a draft can be made, Professional and Expert, and what each uses.

A mode names a model for each role: the lead plans, the researchers read the sources, the writers write. There
are two sets of setups: the newer models through OpenRouter, used by default wherever the deployment allows
them, and models on the agency's AWS account, used when staff switch AWS models on in Settings. Each provider
offers the same two modes, Professional first and the default. The ids (professional, expert) are what the API
and saved runs keep; the ids of the modes before them (quality, balanced, low_cost) are still taken and mapped
(ALIASES). Everything staff read about a mode comes from the small tables below: change a name, a line, a setup
or a measured figure here and nowhere else.
"""
from typing import Iterable, Mapping

from core.settings import AWS, OPENROUTER, short_name

OPUS_45 = "us.anthropic.claude-opus-4-5-20251101-v1:0"
SONNET_45 = "us.anthropic.claude-sonnet-4-5-20250929-v1:0"
HAIKU_45 = "us.anthropic.claude-haiku-4-5-20251001-v1:0"
OPUS_55 = "anthropic/claude-opus-5.5"
SONNET_55 = "anthropic/claude-sonnet-5.5"
HAIKU_55 = "anthropic/claude-haiku-5.5"

DEFAULT_MODE = "professional"  # the default for both providers (the owner's choice, 2026-11-28)

# What staff see: the name of each mode and its one use, in the order the page lists them.
NAMES = {"professional": "Professional", "expert": "Expert"}
LINES = {"professional": "Everyday use", "expert": "Complex procedures"}
# The ids of the modes before these two, still taken from POST /runs so that nothing breaks.
ALIASES = {"quality": "expert", "balanced": "professional", "low_cost": "professional"}


def _setup(lead: str, researcher: str, writer: str) -> dict:
    return {"lead": lead, "researcher": researcher, "writer": writer}


# The model for each role, by where the draft is written. GET /modes shows these three and nothing else.
SETUPS = {
    AWS: {
        # Opus 4.5 plans, Haiku 4.5 researches, Sonnet 4.5 writes (the AWS Cost mode before 2026-11-28).
        "professional": _setup(OPUS_45, HAIKU_45, SONNET_45),
        # Opus 4.5 plans and writes, Sonnet 4.5 researches (the AWS Quality mode before 2026-11-28).
        "expert": _setup(OPUS_45, SONNET_45, OPUS_45),
    },
    OPENROUTER: {
        # Haiku 5.5 in every step (the named recipe haiku-checked).
        "professional": _setup(HAIKU_55, HAIKU_55, HAIKU_55),
        # Sonnet 5.5 plans and writes, Haiku 5.5 researches, Sonnet 5.5 edits and checks claims (mix-sonnet-writes).
        "expert": _setup(SONNET_55, HAIKU_55, SONNET_55),
    },
}

# What a mode's recipe holds beyond its three models: effort for each role and optional steps. Kept apart from
# SETUPS so that GET /modes goes on showing a model for each role and nothing else.
QUICK = {"lead_effort": "low", "researcher_effort": "low", "writer_effort": "low", "editor": True}
# The quicker recipe with the claim check, the editor and the claim check thinking a little more (medium).
CHECKED = {**QUICK, "claim_check": True, "editor_effort": "medium"}
# The parts the mixed candidates share: the lead at medium, researchers at low, and Sonnet 5.5 in the editor's seat
# (which the claim check shares), both at medium.
MIXED = {"lead_effort": "medium", "researcher_effort": "low", "editor": True, "claim_check": True,
         "editor_model": SONNET_55, "editor_effort": "medium"}
# The sections whose writers have the hardest work, by the engine's writer groups (agents/writer.py GROUPS):
# Roles and standards (4 roles, 5 accountability and standards), Procedure (7), Escalation and reporting (8, 9).
# The simple groups are Title, purpose and review types (1, 2, 6), Training and records (10, 11) and For staff
# review (12). Section 3 is built by code. Roles (4) is simple, but one writer writes it with section 5, so that
# writer counts as hard.
HARD_SECTIONS = (4, 5, 7, 8, 9)

# Recipes with a name. POST /runs takes the name in `recipe`. A candidate lives here until it has been compared
# with the default; the setup it replaced stays here, one name away. The two outside modes are two of them.
RECIPES: dict[str, dict] = {
    # Professional through OpenRouter. Haiku 5.5 in every role at low effort, an editor, and each part checked
    # alone against the passages it cites, the editor and the check at medium: on the 17 procedures quicker and
    # cheaper than Haiku 5.5 as it comes, and level with AWS Quality on readers and counted defects (round 3).
    "haiku-checked": {**_setup(HAIKU_55, HAIKU_55, HAIKU_55), **CHECKED},
    # The outside setup of round 2, without the claim check.
    "haiku-quick": {**_setup(HAIKU_55, HAIKU_55, HAIKU_55), **QUICK},
    # Claude Haiku 5.5 in every role as it comes, with no editor: the outside setup until 2026-11-28.
    "haiku-plain": {**_setup(HAIKU_55, HAIKU_55, HAIKU_55), "editor": False},
    # Candidates for the stronger mode with outside models (round 4): the cheapest capable model in each step.
    # Sonnet 5.5 plans, edits and checks claims; Haiku 5.5 researches; the writers differ. Not offered.
    "mix-opus-writes": {**_setup(SONNET_55, HAIKU_55, OPUS_55), **MIXED, "writer_effort": "medium"},
    # Opus 5.5 writes the hard groups, Sonnet 5.5 the simple ones (HARD_SECTIONS). Not offered.
    "mix-split": {**_setup(SONNET_55, HAIKU_55, SONNET_55), **MIXED, "writer_effort": "low",
                  "writer_models": dict.fromkeys(HARD_SECTIONS, OPUS_55), "writer_efforts": dict.fromkeys(HARD_SECTIONS, "medium")},
    # Expert through OpenRouter: on its round 4 draft 27 of 27 laws and no counted defects, for 0.53 USD.
    "mix-sonnet-writes": {**_setup(SONNET_55, HAIKU_55, SONNET_55), **MIXED, "writer_effort": "low"},
}

# Each outside mode is a named recipe; the AWS modes are their three models alone (AWS takes no effort setting).
MODE_RECIPES = {(OPENROUTER, "professional"): "haiku-checked", (OPENROUTER, "expert"): "mix-sonnet-writes"}

# When a model of a draft made in a mode stops, and the deployment hands over (TB_HAND_OVER=on), the draft carries
# on with these before any other model.
CARRY_ON = (OPUS_45, SONNET_45, HAIKU_45)

# What was measured for each mode in the deployed app on the two graded test requests (eval/RESULTS.md): the usual
# cost of a draft in US dollars and the usual time in seconds.
MEASURED = {
    # Round 3: two fresh AWS Quality drafts (q3), 1.51 USD and 121 s; earlier drafts 127 s.
    (AWS, "expert"): {"about_cost_usd": 1.50, "about_seconds": 127},
    # Measured for Professional on 2026-11-28 (ap1, runtime version 46): run1 0.75 USD and 90 s, run2 0.94 USD and 92 s.
    # The same setup as the AWS Cost mode, which cost 0.71 and 0.77 on runtime version 33, before rounds 2 to 4.
    (AWS, "professional"): {"about_cost_usd": 0.85, "about_seconds": 91},
    # Round 3: 19 drafts of haiku-checked, all ready, median 113 s and 7 cents.
    (OPENROUTER, "professional"): {"about_cost_usd": 0.07, "about_seconds": 113},
    # Round 4: one run2 draft of mix-sonnet-writes (msw1), 0.53 USD and 84 s.
    (OPENROUTER, "expert"): {"about_cost_usd": 0.53, "about_seconds": 84},
}

# One short line beside the setting, by the deployment's rule on MDRS's working papers.
OUTSIDE_NOTE = {
    "leave_out": "Newer models run at OpenRouter, outside the agency's AWS account; MDRS working papers are not sent.",
    "send": "Newer models run at OpenRouter, outside the agency's AWS account, and see the request and its sources.",
}

# What a draft says when it is written by outside models. Nothing when the whole library was used: where a draft
# was written is in its details (usage, by role and model), not in a notice. One quiet line when MDRS's working
# papers were left out, because then the draft itself is different and staff need to know why.
OUTSIDE_NOTICE = {
    "leave_out": "MDRS's own working papers and the lessons from earlier edits were left out of this draft, "
                 "because it is written by models outside the agency's AWS account. It does not use MDRS practice.",
    "send": None,
}


def canonical(mode) -> str | None:
    """The mode an id names: its own id, or the mode an older id maps to. None for anything else."""
    if not isinstance(mode, str):
        return None
    return mode if mode in NAMES else ALIASES.get(mode)


def known(mode) -> bool:
    return canonical(mode) is not None


def _provider(outside: bool) -> str:
    return OPENROUTER if outside else AWS


def offered(outside: bool = False) -> list[str]:
    """The modes in force for this provider, in the order the page lists them: always both."""
    return [mode for mode in NAMES if mode in SETUPS[_provider(outside)]]


def mode_for(asked: str | None, outside: bool = False) -> str:
    """The mode a draft is made in: the one asked for (an older id mapped), else Professional."""
    chosen = canonical(asked)
    return chosen if chosen in offered(outside) else DEFAULT_MODE


def setup_for(mode: str | None, outside: bool = False) -> dict:
    """The model each role uses in this mode: through OpenRouter when outside models are on, else on AWS."""
    return dict(SETUPS[_provider(outside)][mode_for(mode, outside)])


def recipe_for(mode: str | None, outside: bool = False) -> dict:
    """The whole recipe of a mode: its three models and whatever else it sets (its named recipe)."""
    provider, chosen = _provider(outside), mode_for(mode, outside)
    named = MODE_RECIPES.get((provider, chosen))
    return {**(RECIPES[named] if named else {}), **setup_for(chosen, outside)}


def aws_setup(mode: str | None) -> dict:
    """The mode's setup on AWS: what a role moves to when OpenRouter fails, where the deployment hands over."""
    return setup_for(mode, outside=False)


def listing(outside: bool = False) -> list[dict]:
    """The modes in force now, as GET /modes gives them."""
    provider = _provider(outside)
    rows = []
    for mode in offered(outside):
        measured = MEASURED.get((provider, mode), {})
        rows.append({"id": mode, "name": NAMES[mode], "line": LINES[mode], "default": mode == DEFAULT_MODE,
                     "setup": setup_for(mode, outside),
                     "about_cost_usd": measured.get("about_cost_usd"), "about_seconds": measured.get("about_seconds")})
    return rows


# ---- the models a draft names ----------------------------------------------------------------------------------

NAME_ORDER = ("writer", "lead", "researcher", "editor")  # the writers' model first, then the others in this order


def model_names(by_role: Mapping[str, str | Iterable[str] | None]) -> list[str]:
    """The short names of a draft's models ("Sonnet 5.5", "Haiku 5.5"), each once: the writers' first, then the
    lead's, the researchers' and the editor's. `by_role` maps a role, or a writer's seat ("writer:7"), to a model
    id or several. The one place these names are made: the status, the draft and the Word file all use it."""
    def rank(role: str) -> tuple[int, bool]:  # a writer group's own seat comes after the writers' own model
        base = role.partition(":")[0]
        return (NAME_ORDER.index(base) if base in NAME_ORDER else len(NAME_ORDER), role != base)

    names: list[str] = []
    for role in sorted(by_role, key=rank):
        value = by_role[role]
        for model in [value] if isinstance(value, str) else list(value or []):
            name = short_name(model) if isinstance(model, str) and model else None
            if name and name not in names:
                names.append(name)
    return names


def asked_names(setup: Mapping | None, model: str | None) -> list[str]:
    """The names of the models a draft asks for before it starts: its recipe's models by role, a role left out
    using the draft's own model, and the editor (when the recipe has one) its own model or the writers'."""
    setup = setup or {}
    roles: dict[str, object] = {role: setup.get(role) or model for role in ("writer", "lead", "researcher")}
    roles.update({f"writer:{number}": named for number, named in (setup.get("writer_models") or {}).items()})
    if setup.get("editor") or setup.get("claim_check"):
        roles["editor"] = setup.get("editor_model") or roles["writer"]
    return model_names(roles)


def recorded_names(model: str | None, models: Iterable[str] = (), usage: Mapping | None = None) -> list[str]:
    """The names for a draft or status saved before `model_names` was kept: the models that answered for each
    role where the run's usage kept them, else the model that wrote the draft and then every other it records."""
    by_role = usage.get("by_role") if isinstance(usage, Mapping) else None
    if isinstance(by_role, Mapping):
        answered = {role: list(row["models"]) for role, row in by_role.items()
                    if isinstance(row, Mapping) and isinstance(row.get("models"), Mapping) and row["models"]}
        if answered:
            return model_names(answered)
    return model_names({"writer": model, "lead": list(models or [])})


def mode_name(mode) -> str | None:
    """The name of a mode a draft was made in, or None for none and for the ids of the modes before these two
    (their setups were not the same, so a draft made in one is not named by the new mode)."""
    return NAMES.get(mode) if isinstance(mode, str) else None
