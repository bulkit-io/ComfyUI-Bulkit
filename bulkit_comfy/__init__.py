"""Core package for the ComfyUI-Bulkit custom node pack.

The submodules are deliberately framework-agnostic: :mod:`bulkit_comfy.auth`,
:mod:`bulkit_comfy.client` and :mod:`bulkit_comfy.media` never import ComfyUI, so they
can be reused by a future V3 ``comfy_entrypoint`` adapter, by the HTTP routes, and by tests.
"""

from __future__ import annotations

__version__ = "0.1.0"

__all__ = ["__version__"]
