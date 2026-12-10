"""Where a run's time and tokens go: every model call and tool call of every agent, saved as trace.json.

    python -m agents.trace runs/<run_id>     prints the summary of a saved trace
"""
import json
import sys
import threading
import time
from pathlib import Path

from strands.hooks import (AfterInvocationEvent, AfterModelCallEvent, AfterToolCallEvent, BeforeModelCallEvent,
                           BeforeToolCallEvent, HookProvider, HookRegistry)

FIELDS = {"input": "inputTokens", "output": "outputTokens", "total": "totalTokens",
          "cache_read": "cacheReadInputTokens", "cache_write": "cacheWriteInputTokens"}
ARGS = ("citation_or_ref", "query", "source_id", "section", "url")


class TraceLog:
    """The events of one run, from several agent threads. Times are seconds since the run started."""

    def __init__(self):
        self.started = time.monotonic()
        self.events: list[dict] = []
        self._lock = threading.Lock()

    def clock(self) -> float:
        return round(time.monotonic() - self.started, 2)

    def add(self, event: dict) -> None:
        with self._lock:
            self.events.append(event)

    def snapshot(self) -> list[dict]:
        with self._lock:
            return sorted((dict(e) for e in self.events), key=lambda e: e["start"])


def _used(agent) -> dict[str, int]:
    used = agent.event_loop_metrics.accumulated_usage
    return {key: used.get(name, 0) for key, name in FIELDS.items() if key != "total"}


def _arg(tool_input) -> str:
    if not isinstance(tool_input, dict):
        return ""
    for name in ARGS:
        if tool_input.get(name):
            return str(tool_input[name])[:120]
    return ""


def _text_chars(result: dict) -> int:
    return sum(len(part.get("text", "")) for part in (result or {}).get("content", []))


class Trace(HookProvider):
    """Records one agent's model calls (time and tokens) and tool calls (time and result size).
    Strands counts a call's tokens only after its hooks run, so they are settled at the next event."""

    def __init__(self, log: TraceLog, role: str, label: str):
        self.log = log
        self.role = role
        self.label = label
        self._model_start: float | None = None
        self._pending: dict | None = None
        self._seen: dict[str, int] | None = None
        self._tools: dict[str, float] = {}

    def register_hooks(self, registry: HookRegistry, **kwargs) -> None:
        registry.add_callback(BeforeModelCallEvent, self._before_model)
        registry.add_callback(AfterModelCallEvent, self._after_model)
        registry.add_callback(BeforeToolCallEvent, self._before_tool)
        registry.add_callback(AfterToolCallEvent, self._after_tool)
        registry.add_callback(AfterInvocationEvent, lambda event: self._settle(event.agent))

    def _settle(self, agent) -> None:
        now = _used(agent)
        if self._pending is not None:
            before = self._seen or dict.fromkeys(now, 0)
            self._pending.update({key: now[key] - before[key] for key in now})
            self.log.add(self._pending)
            self._pending = None
        self._seen = now

    def _before_model(self, event: BeforeModelCallEvent) -> None:
        self._settle(event.agent)
        self._model_start = self.log.clock()

    def _after_model(self, event: AfterModelCallEvent) -> None:
        start = self._model_start if self._model_start is not None else self.log.clock()
        stop = event.stop_response.stop_reason if event.stop_response else ("error" if event.exception else None)
        self._pending = {"kind": "model", "role": self.role, "agent": self.label, "start": start,
                         "seconds": round(self.log.clock() - start, 2), "stop": str(stop) if stop else None}

    def _before_tool(self, event: BeforeToolCallEvent) -> None:
        self._settle(event.agent)
        self._tools[event.tool_use["toolUseId"]] = self.log.clock()

    def _after_tool(self, event: AfterToolCallEvent) -> None:
        start = self._tools.pop(event.tool_use["toolUseId"], self.log.clock())
        row = {"kind": "tool", "role": self.role, "agent": self.label, "start": start,
               "seconds": round(self.log.clock() - start, 2), "name": event.tool_use["name"],
               "chars": _text_chars(event.result), "arg": _arg(event.tool_use.get("input"))}
        if (event.result or {}).get("status") == "error":  # a call code refused: its own words say why
            row["error"] = " ".join(part.get("text", "") for part in event.result.get("content", []))[:400]
        self.log.add(row)


def summary(events: list[dict]) -> dict:
    """Per agent: turns, model and tool seconds, tokens, tool result characters, tool counts, first and last time."""
    agents: dict[str, dict] = {}
    for e in events:
        row = agents.setdefault(e["agent"], {"role": e["role"], "turns": 0, "model_seconds": 0.0, "tool_seconds": 0.0,
                                             "input": 0, "output": 0, "cache_read": 0, "cache_write": 0,
                                             "tool_chars": 0, "tools": {}, "first": e["start"], "last": 0.0})
        row["first"] = min(row["first"], e["start"])
        row["last"] = max(row["last"], round(e["start"] + e["seconds"], 2))
        if e["kind"] == "model":
            row["turns"] += 1
            row["model_seconds"] = round(row["model_seconds"] + e["seconds"], 2)
            for key in ("input", "output", "cache_read", "cache_write"):
                row[key] += e.get(key, 0)
        else:
            row["tool_seconds"] = round(row["tool_seconds"] + e["seconds"], 2)
            row["tool_chars"] += e.get("chars", 0)
            row["tools"][e["name"]] = row["tools"].get(e["name"], 0) + 1
    return {"agents": agents}


def _print(folder: Path) -> None:
    events = json.loads((folder / "trace.json").read_text(encoding="utf-8"))
    print(f"{'agent':40} {'from':>6} {'to':>6} {'turns':>5} {'model s':>8} {'tool s':>7} {'out':>7} "
          f"{'c.read':>8} {'c.write':>8} {'tool chars':>10}")
    for name, r in summary(events)["agents"].items():
        print(f"{name[:40]:40} {r['first']:6.0f} {r['last']:6.0f} {r['turns']:5} {r['model_seconds']:8.0f} "
              f"{r['tool_seconds']:7.0f} {r['output']:7,} {r['cache_read']:8,} {r['cache_write']:8,} "
              f"{r['tool_chars']:10,}  {r['tools']}")


if __name__ == "__main__":
    for path in sys.argv[1:]:
        print(path)
        _print(Path(path))
