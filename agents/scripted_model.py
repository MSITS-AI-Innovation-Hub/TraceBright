"""A model that follows a script instead of calling Bedrock. Used by tests and dry runs.

A script is a list of turns. Each turn is one of:
  - Call(name, input) or a list of Calls: the model asks for these tools
  - a str: the model answers with plain text and stops
  - an Exception instance: the model call fails with it
  - Wait(seconds): the model takes this long, then goes on to the next turn
  - a callable(messages) -> one of the above: decide from what the agent has seen so far
When the script runs out the model answers "Done." and stops.
"""
import asyncio
import itertools
import json
import re
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable

from strands.models.model import Model

_ids = itertools.count(1)


@dataclass
class Call:
    name: str
    input: dict = field(default_factory=dict)


@dataclass
class Wait:
    seconds: float


Turn = Call | list | str | Exception | Wait | Callable


def prompt_text(messages: list) -> str:
    """The text of the first prompt an agent was given, whether it came as one block or several."""
    return "\n\n".join(block["text"] for block in messages[0].get("content", []) if "text" in block) if messages else ""


def last_tool_results(messages: list) -> list[str]:
    """The text of the tool results in the latest user message."""
    if not messages or messages[-1].get("role") != "user":
        return []
    texts = []
    for block in messages[-1].get("content", []):
        result = block.get("toolResult")
        if result:
            texts.append(" ".join(part.get("text", "") for part in result.get("content", [])))
    return texts


def group_numbers(messages: list) -> tuple[int, ...]:
    """The template sections a writer was told are its own, read from its first prompt."""
    prompt = prompt_text(messages)
    line = next((row for row in prompt.splitlines() if row.startswith("You write ")), "")
    return tuple(int(n) for n in re.findall(r"section (\d+) \(", line.split(". ")[0]))


def _for_group(call: "Call", numbers: tuple[int, ...]) -> "Call":
    """One group's part of a whole-draft call: its sections, its blocks, and the flags on its blocks. Flags on
    no block go to the writer of section 12."""
    def own(block_id) -> bool:
        return str(block_id or "").partition(".")[0] in {str(n) for n in numbers}

    def own_flags(flags):
        """Flags on this writer's blocks. Flags on no block, or on a block nobody writes (section 3), go to
        the writer of section 12."""
        written = {"1", "2", "4", "5", "6", "7", "8", "9", "10", "11"}
        return [f for f in flags or [] if own(f.get("block_id"))
                or (12 in numbers and str(f.get("block_id") or "").partition(".")[0] not in written)]

    data = call.input
    if call.name == "submit_draft":
        sent = {"sections": [s for s in data.get("sections", []) if s.get("number") in numbers],
                "flags": own_flags(data.get("flags"))}
        if 1 in numbers and "title" in data:
            sent["title"] = data["title"]
        return Call("submit_sections", sent)
    if call.name in ("revise_blocks", "fix_draft"):
        return Call("fix_blocks", {"blocks": [b for b in data.get("blocks", []) if own(b.get("block_id"))],
                                   "flags": own_flags(data.get("flags"))})
    return call


def for_groups(turn: "Turn") -> "Turn":
    """A writer's turn scripted for the whole draft (submit_draft, revise_blocks, fix_draft), given to each
    group's writer as its own part. Scripts that already use submit_sections and fix_blocks pass through."""
    def adapted(messages):
        result = turn
        while callable(result) and not isinstance(result, (Call, Wait, Exception)):
            result = result(messages)
        numbers = group_numbers(messages)
        if isinstance(result, Call):
            return _for_group(result, numbers)
        if isinstance(result, list):
            return [_for_group(item, numbers) if isinstance(item, Call) else item for item in result]
        return result
    return adapted


class ScriptedModel(Model):
    def __init__(self, turns: list[Turn], model_id: str = "scripted"):
        self.turns = list(turns)
        self.config = {"model_id": model_id}
        self.calls = 0
        self.seen: list[list] = []
        self.started_at: list[float] = []
        self._lock = threading.Lock()

    def update_config(self, **model_config: Any) -> None:
        self.config.update(model_config)

    def get_config(self) -> Any:
        return self.config

    async def structured_output(self, output_model, prompt, system_prompt=None, **kwargs):
        raise NotImplementedError("the scripted model has no structured output")
        yield  # pragma: no cover

    def _next_turn(self, messages):
        with self._lock:
            self.calls += 1
            self.seen.append(messages)
            turn = self.turns.pop(0) if self.turns else "Done."
        return turn

    @staticmethod
    async def _wait(seconds, cancel_signal):
        end = asyncio.get_running_loop().time() + seconds
        while asyncio.get_running_loop().time() < end:
            if cancel_signal is not None and cancel_signal.is_set():
                return
            await asyncio.sleep(0.02)

    async def stream(self, messages, tool_specs=None, system_prompt=None, **kwargs):
        self.started_at.append(time.monotonic())
        turn = self._next_turn(messages)
        while True:
            if callable(turn) and not isinstance(turn, (Call, Wait, Exception)):
                turn = turn(messages)
                continue
            if isinstance(turn, Wait):
                await self._wait(turn.seconds, kwargs.get("cancel_signal"))
                turn = self._next_turn(messages)
                continue
            break
        if isinstance(turn, Exception):
            raise turn
        yield {"messageStart": {"role": "assistant"}}
        if isinstance(turn, str):
            yield {"contentBlockStart": {"start": {}}}
            yield {"contentBlockDelta": {"delta": {"text": turn}}}
            yield {"contentBlockStop": {}}
            stop = "end_turn"
        else:
            calls = turn if isinstance(turn, list) else [turn]
            for call in calls:
                tool_id = f"tool-{next(_ids)}"
                yield {"contentBlockStart": {"start": {"toolUse": {"toolUseId": tool_id, "name": call.name}}}}
                yield {"contentBlockDelta": {"delta": {"toolUse": {"input": json.dumps(call.input)}}}}
                yield {"contentBlockStop": {}}
            stop = "tool_use"
        yield {"messageStop": {"stopReason": stop}}
        yield {"metadata": {"usage": {"inputTokens": 100, "outputTokens": 10, "totalTokens": 110},
                            "metrics": {"latencyMs": 1}}}
