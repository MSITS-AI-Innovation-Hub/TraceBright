"""GET /start: what the first screen and the side menu need, in one answer, so a page that opens asks once.

{modes, settings, models, procedures, runs}: each part exactly what its own route answers (GET /modes, /settings,
/models, /procedures and /runs), made by the same handlers. The models and the settings are made while the run list
and then the board are (the board reads the rows the run list has just kept). A part that cannot be made is null,
and the page asks its own route for it; the single routes stay. Like every read it carries an ETag."""
import dataclasses
import logging
from concurrent.futures import ThreadPoolExecutor

from api import model_routes, procedure_routes, settings_routes
from api.services import Services

log = logging.getLogger(__name__)

PARTS = ("modes", "settings", "models", "procedures", "runs")

_pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="start")


def _list_runs(services: Services, request):
    from api import run_routes  # imported on first use, as the router does
    return run_routes.list_runs(services, request)


def _part(name: str, make, services: Services, request):
    try:
        return make(services, request)
    except Exception as error:  # the page asks the part's own route instead, which says what went wrong
        log.warning("the %s part of /start could not be made: %r", name, error)
        return None


def start(services: Services, request) -> dict:
    plain = dataclasses.replace(request, query={})  # each part as its own route answers it with no query
    models = _pool.submit(_part, "models", model_routes.list_models, services, plain)
    modes = _pool.submit(_part, "modes", settings_routes.get_modes, services, plain)
    settings = _pool.submit(_part, "settings", settings_routes.get_settings, services, plain)
    runs = _part("runs", _list_runs, services, plain)
    procedures = _part("procedures", procedure_routes.list_procedures, services, plain)
    return {"modes": modes.result(), "settings": settings.result(), "models": models.result(),
            "procedures": procedures, "runs": runs}
