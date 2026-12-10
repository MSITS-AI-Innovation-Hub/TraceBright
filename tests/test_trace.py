from strands import Agent, tool

from agents.scripted_model import Call, ScriptedModel
from agents.trace import Trace, TraceLog, summary


@tool
def read_section(citation_or_ref: str) -> str:
    """Read one section.

    Args:
        citation_or_ref: The section.
    """
    return "x" * 500


def test_the_trace_times_every_model_call_and_tool_call_with_its_tokens_and_result_size():
    log = TraceLog()
    model = ScriptedModel([Call("read_section", {"citation_or_ref": "34 CFR 361.47"}), "Done."])
    agent = Agent(model=model, tools=[read_section], hooks=[Trace(log, "researcher", "Case records")],
                  callback_handler=None)
    agent("Go.")
    models = [e for e in log.events if e["kind"] == "model"]
    tools = [e for e in log.events if e["kind"] == "tool"]
    assert len(models) == 2
    assert all(e["output"] == 10 and e["agent"] == "Case records" and e["role"] == "researcher" for e in models)
    assert tools == [dict(tools[0], name="read_section", chars=500, arg="34 CFR 361.47")]
    assert all(e["seconds"] >= 0 and e["start"] >= 0 for e in log.events)


def test_the_summary_adds_up_turns_tokens_and_tool_results_by_agent():
    events = [
        {"kind": "model", "role": "researcher", "agent": "A", "start": 0, "seconds": 10, "input": 1, "output": 100,
         "cache_read": 1000, "cache_write": 500},
        {"kind": "tool", "role": "researcher", "agent": "A", "start": 10, "seconds": 2, "name": "read_section",
         "chars": 6000, "arg": "x"},
        {"kind": "model", "role": "researcher", "agent": "A", "start": 12, "seconds": 20, "input": 1, "output": 300,
         "cache_read": 3000, "cache_write": 1500},
    ]
    row = summary(events)["agents"]["A"]
    assert row["turns"] == 2 and row["model_seconds"] == 30 and row["tool_seconds"] == 2
    assert row["output"] == 400 and row["cache_read"] == 4000 and row["tool_chars"] == 6000
    assert row["first"] == 0 and row["last"] == 32
    assert row["tools"] == {"read_section": 1}


def test_a_tool_call_carries_the_agents_remaining_time_to_web_fetches():
    import time as clock
    from agents.runner import Guard, Limits
    from toolsets._shared import capture
    seen = []

    @tool
    def fetch(url: str) -> str:
        """Fetch.

        Args:
            url: The address.
        """
        seen.append(capture._tool_deadline.get())
        return "ok"

    deadline = clock.monotonic() + 100
    model = ScriptedModel([Call("fetch", {"url": "x"}), "Done."])
    agent = Agent(model=model, tools=[fetch], hooks=[Guard(Limits(60, 5), ("submit",), deadline=deadline)],
                  callback_handler=None)
    agent("Go.")
    assert seen == [deadline]
    assert capture._tool_deadline.get() is None
