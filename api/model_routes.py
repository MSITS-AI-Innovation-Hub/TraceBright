from api import limits
from api.model_check import MENU_SECONDS, TTL_SECONDS
from api.services import Services
from core.settings import OUTSIDE_MODELS, default_first


def offered(services: Services, max_age: float = TTL_SECONDS) -> list:
    """The models that answer and are not held for their daily limit (api/limits.py): the default first, then best
    first. Starting a run asks with the default age (ten minutes)."""
    answering = services.models.available(max_age)
    return default_first(limits.without_limited(services.files, answering, services.now(), limits.recheck))


def list_models(services: Services, request) -> list[dict]:
    """The menu. It may show an answer up to an hour old; starting a run checks again if needed. Each row says
    where the model runs (`provider`). Models outside AWS are listed, after the others, only while outside
    models are on."""
    from api.settings_routes import outside_on
    rows = offered(services, MENU_SECONDS)
    if services.outside_allowed and outside_on(services):
        rows = [*rows, *sorted(OUTSIDE_MODELS, key=lambda m: m.rank)]
    return [{**m.model_dump(), "default": position == 0} for position, m in enumerate(rows)]
