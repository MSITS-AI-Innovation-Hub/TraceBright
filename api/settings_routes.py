"""The modes a draft can be made in, and the one setting staff can change: whether drafts are written by the
newer models through OpenRouter (`on`, the default) or by the models on the agency's AWS account. The page shows
it as a switch for AWS models, whose state is the opposite of `on`.

GET /modes     {modes: [{id, name, line, default, setup, about_cost_usd, about_seconds}], outside: {allowed, on,
               provider, note}}: the two modes of the provider in force, with the model each role uses (core/modes.py).
GET /settings  {outside_models: {allowed, on}}
PUT /settings  {outside_models: true|false}; no confirmation is asked in either direction.

Outside models are `allowed` only where the deployment was given the switch and a key (TB_OUTSIDE_MODELS, set by
infra/deploy.py). Where they are not, nothing here can switch them on, no setting is read or written, and every
draft is made on AWS. Where they are, they are on unless staff have switched AWS models on: the choice is one
small file in the data files (settings/app.json), so every instance of the API and every staff member sees the
same answer, and a stored choice wins over the default.
"""
import logging

from core import modes
from core.runs import now as stamp

from api.services import Failure, Services

log = logging.getLogger(__name__)

SETTINGS_KEY = "settings/app.json"
PROVIDER = "OpenRouter"
NOT_ALLOWED = ("Outside models are not set up for this copy of TraceBright, so they cannot be switched on. Drafts "
               "are written on the agency's AWS account.")


def outside_rules(env) -> tuple[bool, str]:
    """What the deployment says: whether it may use models outside AWS (TB_OUTSIDE_MODELS=allowed), and whether
    MDRS's working papers may go to them (TB_OUTSIDE_MDRS_DOCS=send; anything else leaves them out)."""
    return (env.get("TB_OUTSIDE_MODELS", "").strip().lower() == "allowed",
            "send" if env.get("TB_OUTSIDE_MDRS_DOCS", "").strip().lower() == "send" else "leave_out")


DEFAULT_ON = True  # where the deployment allows them, the newer models are used unless staff switch AWS models on


def outside_models(services: Services) -> dict:
    """{allowed, on}: whether this deployment may use outside models, and whether they are on now (by default
    they are, wherever allowed; a stored choice wins)."""
    if not services.outside_allowed:
        return {"allowed": False, "on": False}
    try:
        saved = services.files.read(SETTINGS_KEY)
    except Exception:
        log.warning("%s could not be read; the default is taken", SETTINGS_KEY, exc_info=True)
        saved = None
    stored = saved.get("outside_models") if isinstance(saved, dict) else None
    return {"allowed": True, "on": stored if isinstance(stored, bool) else DEFAULT_ON}


def outside_on(services: Services) -> bool:
    return outside_models(services)["on"]


def get_settings(services: Services, request) -> dict:
    return {"outside_models": outside_models(services)}


def put_settings(services: Services, request) -> dict:
    body = request.json()
    wanted = body.get("outside_models") if isinstance(body, dict) else None
    if not isinstance(wanted, bool):
        raise Failure(400, "Say whether outside models are on or off: outside_models is true or false.")
    if wanted and not services.outside_allowed:
        raise Failure(409, NOT_ALLOWED)
    if services.outside_allowed:
        services.files.write(SETTINGS_KEY, {"outside_models": wanted, "changed": stamp()})
    return get_settings(services, request)


def get_modes(services: Services, request) -> dict:
    outside = outside_models(services)
    return {"modes": modes.listing(outside["on"]),
            "outside": {**outside, "provider": PROVIDER, "note": modes.OUTSIDE_NOTE[services.outside_papers]}}
