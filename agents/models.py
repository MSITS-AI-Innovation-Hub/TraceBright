"""Bedrock models: which ones answer on the account, and one model object per agent."""
import os
import threading
from concurrent.futures import ThreadPoolExecutor

from core.runs import seat_role, seats
from core.settings import AWS_MODELS, MODELS, READER_MODEL, REGION, ModelChoice, best_model, default_first, is_outside

MAX_OUTPUT_TOKENS = 32000
READ_TIMEOUT_SECONDS = 300

_answering: dict[str, bool] = {}
_lock = threading.Lock()


def throttled(error: Exception) -> bool:
    code = getattr(error, "response", {}).get("Error", {}).get("Code", "") if hasattr(error, "response") else ""
    return code in ("ThrottlingException", "TooManyRequestsException") or "Throttl" in type(error).__name__


def answers(model_id: str, client=None) -> bool:
    """Whether a model answers a one-token request on this account. Remembered for the process."""
    with _lock:
        if model_id in _answering:
            return _answering[model_id]
    if client is None:
        import boto3
        client = boto3.client("bedrock-runtime", region_name=REGION)
    try:
        client.converse(modelId=model_id, messages=[{"role": "user", "content": [{"text": "Hi"}]}],
                        inferenceConfig={"maxTokens": 1})
        ok = True
    except Exception as error:
        ok = throttled(error)  # the model is there; the account is only busy for a moment
    with _lock:
        _answering[model_id] = ok
    return ok


def choose_model(requested: str | None, client=None) -> ModelChoice | None:
    """The requested model if it answers, else None. With no request, the best model that answers."""
    if requested:
        if not answers(requested, client):
            return None
        known = {m.model_id: m for m in MODELS}
        return known.get(requested) or ModelChoice(model_id=requested, label=requested, rank=99)
    for choice in sorted(AWS_MODELS, key=lambda m: m.rank):
        if answers(choice.model_id, client):
            return best_model({choice.model_id})
    return None


def reader_for(model_id: str, env=os.environ) -> str:
    """The model that reads sources and quotes them for a run written by `model_id`: the reading model from
    settings (or TB_READER_MODEL) when it answers, else the run's own model. Code checks every quote whatever
    model made it, so a faster reader costs no trust."""
    wanted = env.get("TB_READER_MODEL", READER_MODEL)
    if not wanted or wanted in ("same", model_id) or is_outside(model_id):
        return model_id
    return wanted if answers(wanted) else model_id


_session = None
_session_lock = threading.Lock()


def shared_session():
    """One AWS session for every model of this process, so its credentials are fetched once.

    Each agent used to make its own session. When two runs started thirty researchers in the same second,
    thirty sessions asked the runtime for credentials at once, ten got none, and those researchers failed
    without a single model call."""
    global _session
    with _session_lock:
        if _session is None:
            import boto3
            _session = boto3.Session(region_name=REGION)
            _session.get_credentials()  # fetched now, kept and refreshed by the session
        return _session


def fallback_order(model_id: str, first: tuple[str, ...] | list[str] = ()) -> list[str]:
    """The models a run started on `model_id` may use, in order: its own, then `first` (the models a mode names
    to carry on with), then the others that answer on this account in the order the page offers them (the
    default model first, then best first). Only AWS models are ever fallen back on."""
    first = [other for other in dict.fromkeys(first) if other != model_id and not is_outside(other)]
    others = first + [m.model_id for m in default_first(AWS_MODELS) if m.model_id != model_id and m.model_id not in first]
    with ThreadPoolExecutor(max_workers=len(others) or 1) as pool:
        answering = list(pool.map(answers, others))
    return [model_id, *(other for other, ok in zip(others, answering) if ok)]


def bedrock_factory(model_id: str, reader: str | None = None, limited: set[str] | frozenset[str] = frozenset(),
                    setup: dict | None = None, after: dict | None = None, first: tuple[str, ...] | list[str] = (),
                    door=None, hand_over: bool = False):
    """A model factory for the pipeline: a new model for each agent, all on one ladder (agents/ladder.py). Without
    hand-over each role uses its own model only, and the draft stops when one fails twice or its account is out.
    With hand-over (TB_HAND_OVER=on) a run whose model is refused for the day carries on with the next one, and
    `limited` are models already known to be at their limit: the run starts past them.
    `setup` may name a model for the lead, the researchers or the writers of this one run (core/runs.py
    Setup); a role it does not name uses the run's model, and the researchers the reading model. `models` on
    the factory says which model each role was asked to use.
    `after` names, by role, the model a role moves to when its own is out, and `first` the models the ladder
    tries before any other (a mode's own, core/modes.py).
    A model on AWS is a BedrockModel on the one AWS session. A model outside AWS is made by `door`
    (agents/openrouter.py); with no open door it is closed: the draft stops before it starts, or with hand-over
    its role starts on the AWS model after it."""
    from botocore.config import Config
    from strands.models import BedrockModel
    from strands.models.model import CacheConfig
    from agents.ladder import with_fallback
    setup = setup or {}
    wanted = {"lead": setup.get("lead") or model_id,
              "researcher": setup.get("researcher") or reader or reader_for(model_id),
              "writer": setup.get("writer") or model_id}
    if setup.get("editor_model"):  # the editor's seat, which the claim check shares (agents/editor.py, claims.py)
        wanted["editor"] = setup["editor_model"]
    for seat, named in seats(setup).items():  # a writer group with a model of its own (core/runs.py writer_seat)
        if named["model"]:
            wanted[seat] = named["model"]
    session = shared_session()
    outside = {model for model in wanted.values() if is_outside(model)}
    closed = frozenset(outside if door is None or not door.open else door.closed)

    def make(use: str, role: str, label: str):
        if is_outside(use):
            return door.make(use, role, label)
        with _session_lock:  # a session makes one client at a time
            return BedrockModel(
                model_id=use, boto_session=session,
                # Writers place their own cache points, so that all six read one shared entry (agents/writer.py).
                # The lead takes one turn, so writing its prompt to the cache would only cost a quarter more.
                max_tokens=MAX_OUTPUT_TOKENS,
                cache_config=None if seat_role(role) in ("writer", "lead") else CacheConfig(strategy="auto"),
                boto_client_config=Config(read_timeout=READ_TIMEOUT_SECONDS, retries={"max_attempts": 1}),
            )

    if hand_over:
        after = {role: model for role, model in (after or {}).items() if model and not is_outside(model)}
        order = fallback_order(model_id, [*after.values(), *first])
        factory = with_fallback(order, make, limited, wanted, hand_over=True, after=after, closed=closed)
    else:  # no other model is asked whether it answers: none will take over
        factory = with_fallback([model_id], make, wanted=wanted, closed=closed)
    factory.models = wanted
    if door is not None and door.open and door.spend is not None:
        factory.provider_cost = lambda: round(door.spend.usd, 6)
    return factory


def factory_for(request, model_id: str, door=None, limited: set[str] | frozenset[str] = frozenset(), factory=None,
                env=os.environ):
    """The model factory of one run, from its request: a model for each role when the request names them, and
    the door to models outside AWS when it asked for any (agents/openrouter.door_for).

    No role moves to another model unless the deployment says so (TB_HAND_OVER=on, core/settings.hand_over).
    Then a draft made in a mode, or through the door, carries on with that mode's AWS models, role by role, and
    with the models of the modes before any other, and a draft set up by hand keeps the usual order. A `factory`
    other than bedrock_factory (tests) is called with the model alone."""
    from core import modes
    from core.settings import hand_over
    factory = factory or bedrock_factory
    if getattr(factory, "__name__", "") != "bedrock_factory":
        return factory(model_id)
    setup = request.setup.asked() if request.setup else None
    if not hand_over(env):
        return factory(model_id, setup=setup, door=door)
    carry_on = modes.aws_setup(request.mode) if request.mode or door is not None else None
    return factory(model_id, limited=limited, setup=setup, after=carry_on, first=modes.CARRY_ON if carry_on else (),
                   door=door, hand_over=True)
