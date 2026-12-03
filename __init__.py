"""ComfyUI-Bulkit: upload ComfyUI renders to Bulkit and draft, schedule or publish posts.

ComfyUI imports this directory as a package and reads ``NODE_CLASS_MAPPINGS``,
``NODE_DISPLAY_NAME_MAPPINGS`` and ``WEB_DIRECTORY`` from it.
"""

from __future__ import annotations

import importlib
import logging

if __package__:
    from .bulkit_comfy.nodes import NODE_CLASS_MAPPINGS, NODE_DISPLAY_NAME_MAPPINGS
else:  # Imported as a bare module (e.g. pytest collecting the repo root): no parent package.
    from bulkit_comfy.nodes import NODE_CLASS_MAPPINGS, NODE_DISPLAY_NAME_MAPPINGS

WEB_DIRECTORY = "./web/js"

__all__ = ["NODE_CLASS_MAPPINGS", "NODE_DISPLAY_NAME_MAPPINGS", "WEB_DIRECTORY"]

_logger = logging.getLogger(__name__)


def _register_server_routes() -> None:
    """Register the /bulkit/* HTTP routes; never let a failure break node loading."""
    try:
        server_routes = importlib.import_module(".bulkit_comfy.server_routes", __package__)
    except ImportError as exc:
        # Outside ComfyUI (tests, headless imports) the `server` module is absent.
        _logger.debug("Bulkit: server routes unavailable (%s); nodes still load.", exc)
        return
    try:
        server_routes.register_routes()
    except Exception as exc:  # noqa: BLE001 - node loading must survive route failures
        _logger.warning(
            "Bulkit: could not register /bulkit/* routes (%s). Nodes still work; the "
            "Settings panel and channel picker are unavailable.",
            exc,
        )


if __package__:
    _register_server_routes()
