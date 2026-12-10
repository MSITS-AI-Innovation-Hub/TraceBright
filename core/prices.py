"""What a run costs, estimated from its token counts at list prices. One table, used by every run when it
ends and by the scoring script, so the two never disagree.

US dollars per million tokens: input, output, cache read, cache write (5 minutes). Anthropic's list prices,
assumed equal on Bedrock for the us. cross-region profiles. The Bedrock bill was not checked against them, so
every figure made from this table is an estimate and says so (`COST_BASIS`)."""

COST_BASIS = "list prices"
KINDS = ("input", "output", "cache_read", "cache_write")
PRICES = {
    "us.anthropic.claude-opus-4-6-v1": (5.00, 25.00, 0.50, 6.25),
    "us.anthropic.claude-sonnet-4-6": (3.00, 15.00, 0.30, 3.75),
    "us.anthropic.claude-opus-4-5-20251101-v1:0": (5.00, 25.00, 0.50, 6.25),
    "us.anthropic.claude-sonnet-4-5-20250929-v1:0": (3.00, 15.00, 0.30, 3.75),
    "us.anthropic.claude-haiku-4-5-20251001-v1:0": (1.00, 5.00, 0.10, 1.25),
    # Through OpenRouter, for the local test path (agents/openrouter.py); cache writes cost 1.25 times input.
    # Haiku 5.5 costs five times as much on a prompt over 100,000 tokens; no prompt of a draft is that long.
    "anthropic/claude-haiku-5.5": (0.10, 0.50, 0.01, 0.125),
    "anthropic/claude-sonnet-5.5": (2.00, 10.00, 0.10, 2.50),
    "anthropic/claude-opus-5.5": (4.00, 20.00, 0.20, 5.00),
}


def cost(tokens: dict, model_id: str | None) -> float | None:
    """The estimated cost of these tokens on this model, or None when the model has no listed price."""
    prices = PRICES.get(model_id or "")
    if prices is None:
        return None
    return sum(tokens.get(kind, 0) * price for kind, price in zip(KINDS, prices)) / 1e6


def total(parts: list[float | None]) -> float | None:
    """The sum of several costs, or None when any of them is not known."""
    return None if any(part is None for part in parts) else round(sum(parts), 4)
