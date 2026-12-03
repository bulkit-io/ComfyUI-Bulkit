"""Credential resolution and local storage for the Bulkit ComfyUI nodes.

ComfyUI embeds every widget value into saved workflow JSON and PNG metadata, so API keys
must never have to live in a node widget. Credentials resolve in this order:

1. An explicit, non-empty ``api_key`` argument (headless / serverless overrides only).
2. The ``BULKIT_API_KEY`` environment variable (plus optional ``BULKIT_BASE_URL``).
3. The local credentials file ``~/.config/bulkit-comfyui/credentials.json`` (directory
   overridable with ``BULKIT_COMFY_CONFIG_DIR``), written with ``0o600`` permissions.

Raw keys are never logged; use :func:`mask_api_key` whenever a key has to be displayed.
"""

from __future__ import annotations

import contextlib
import json
import logging
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, cast

__all__ = [
    "CONFIG_DIR_ENV",
    "CREDENTIALS_FILE_NAME",
    "ResolvedCredentials",
    "clear_credentials",
    "get_config_dir",
    "get_credential_status",
    "get_credentials_path",
    "is_test_api_key",
    "mask_api_key",
    "resolve_credentials",
    "save_credentials",
]

logger = logging.getLogger(__name__)

CONFIG_DIR_ENV = "BULKIT_COMFY_CONFIG_DIR"
API_KEY_ENV = "BULKIT_API_KEY"
BASE_URL_ENV = "BULKIT_BASE_URL"
CREDENTIALS_FILE_NAME = "credentials.json"

_DIR_MODE = 0o700
_FILE_MODE = 0o600
_KNOWN_PREFIXES = ("bk_live_", "bk_test_")
_TEST_PREFIX = "bk_test_"

CredentialSource = Literal["explicit", "env", "file"]


@dataclass(frozen=True)
class ResolvedCredentials:
    api_key: str
    base_url: str | None
    source: Literal["explicit", "env", "file"]
    is_test_mode: bool

    def __repr__(self) -> str:
        # Never let the raw key reach logs, tracebacks or debugger output.
        return (
            f"ResolvedCredentials(api_key={mask_api_key(self.api_key)!r}, "
            f"base_url={self.base_url!r}, source={self.source!r}, "
            f"is_test_mode={self.is_test_mode!r})"
        )

    __str__ = __repr__


def _clean(value: str | None) -> str | None:
    if value is None:
        return None
    stripped = value.strip()
    return stripped or None


def get_config_dir() -> Path:
    """Directory holding the credentials file (``BULKIT_COMFY_CONFIG_DIR`` overrides)."""
    override = _clean(os.environ.get(CONFIG_DIR_ENV))
    if override:
        return Path(override).expanduser()
    return Path.home() / ".config" / "bulkit-comfyui"


def get_credentials_path() -> Path:
    """Absolute path of the local credentials file (it may not exist yet)."""
    return get_config_dir() / CREDENTIALS_FILE_NAME


def mask_api_key(api_key: str) -> str:
    """Return a display-safe version of ``api_key``: known prefix + ``...`` + last 4 chars.

    Keys too short to mask meaningfully collapse to ``***`` so nothing secret is revealed.
    """
    key = (api_key or "").strip()
    if not key:
        return ""
    prefix = next((p for p in _KNOWN_PREFIXES if key.startswith(p)), "")
    secret = key[len(prefix) :]
    # Require enough hidden material that showing 4 chars never reveals most of the key.
    if len(secret) < 12:
        return f"{prefix}***"
    return f"{prefix}...{secret[-4:]}"


def is_test_api_key(api_key: str) -> bool:
    """``True`` for Bulkit test-mode keys (``bk_test_...``), which never publish for real."""
    return (api_key or "").strip().startswith(_TEST_PREFIX)


def _read_credentials_file() -> dict[str, Any] | None:
    path = get_credentials_path()
    try:
        raw = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    except OSError as exc:
        logger.warning("Bulkit: could not read credentials file %s: %s", path, exc.strerror)
        return None
    try:
        data: object = json.loads(raw)
    except json.JSONDecodeError:
        logger.warning(
            "Bulkit: credentials file %s is not valid JSON; ignoring it. "
            "Re-save your API key from ComfyUI Settings > Bulkit.",
            path,
        )
        return None
    if not isinstance(data, dict):
        logger.warning("Bulkit: credentials file %s has an unexpected shape; ignoring it.", path)
        return None
    return cast("dict[str, Any]", data)


def _file_credentials() -> tuple[str, str | None] | None:
    data = _read_credentials_file()
    if data is None:
        return None
    api_key = data.get("api_key")
    if not isinstance(api_key, str) or not api_key.strip():
        return None
    base_url = data.get("base_url")
    return api_key.strip(), _clean(base_url) if isinstance(base_url, str) else None


def resolve_credentials(
    api_key: str | None = None,
    base_url: str | None = None,
) -> ResolvedCredentials:
    """Resolve the API key to use: explicit argument > environment > credentials file.

    An explicit non-empty ``base_url`` always wins; otherwise the base URL comes from the
    same source as the key (``BULKIT_BASE_URL`` for env, the stored value for the file).

    Raises:
        ValueError: when no credentials are configured anywhere, with setup instructions.
    """
    explicit_base = _clean(base_url)

    explicit_key = _clean(api_key)
    if explicit_key:
        return ResolvedCredentials(
            api_key=explicit_key,
            base_url=explicit_base or _clean(os.environ.get(BASE_URL_ENV)),
            source="explicit",
            is_test_mode=is_test_api_key(explicit_key),
        )

    env_key = _clean(os.environ.get(API_KEY_ENV))
    if env_key:
        return ResolvedCredentials(
            api_key=env_key,
            base_url=explicit_base or _clean(os.environ.get(BASE_URL_ENV)),
            source="env",
            is_test_mode=is_test_api_key(env_key),
        )

    stored = _file_credentials()
    if stored is not None:
        file_key, file_base = stored
        return ResolvedCredentials(
            api_key=file_key,
            base_url=explicit_base or file_base,
            source="file",
            is_test_mode=is_test_api_key(file_key),
        )

    raise ValueError(
        "No Bulkit API key configured. Either open ComfyUI Settings > Bulkit and save your "
        f"API key (stored locally in {get_credentials_path()} with 0600 permissions), or set "
        f"the {API_KEY_ENV} environment variable before starting ComfyUI. Create a key at "
        "https://bulkit.io (Settings > API keys); use a bk_test_ key to try things safely."
    )


def _ensure_private_dir(directory: Path) -> None:
    directory.mkdir(mode=_DIR_MODE, parents=True, exist_ok=True)
    if os.name == "posix":
        # mkdir's mode is filtered by the umask and ignored for existing dirs: enforce it.
        os.chmod(directory, _DIR_MODE)


def save_credentials(api_key: str, base_url: str | None = None) -> Path:
    """Persist credentials to the local file with ``0o600`` permissions; return its path.

    The file is written to a private temp file in the same directory and atomically moved
    into place with :func:`os.replace`, so a crash mid-write never corrupts stored keys.
    """
    key = _clean(api_key)
    if not key:
        raise ValueError("API key must not be empty.")
    if any(ch.isspace() for ch in key):
        raise ValueError("API key must not contain whitespace.")

    payload: dict[str, Any] = {"api_key": key}
    clean_base = _clean(base_url)
    if clean_base:
        payload["base_url"] = clean_base

    path = get_credentials_path()
    _ensure_private_dir(path.parent)

    # mkstemp creates the file with 0o600 from the start, so the key is never world-readable.
    fd, tmp_name = tempfile.mkstemp(prefix=".credentials-", suffix=".tmp", dir=path.parent)
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        if os.name == "posix":
            os.chmod(tmp_path, _FILE_MODE)
        os.replace(tmp_path, path)
    except BaseException:
        with contextlib.suppress(OSError):
            tmp_path.unlink()
        raise
    if os.name == "posix":
        os.chmod(path, _FILE_MODE)

    logger.info("Bulkit: saved API key %s to %s", mask_api_key(key), path)
    return path


def clear_credentials() -> bool:
    """Delete the local credentials file. Returns ``True`` if a file was removed."""
    path = get_credentials_path()
    try:
        path.unlink()
    except FileNotFoundError:
        return False
    logger.info("Bulkit: removed stored credentials at %s", path)
    return True


def get_credential_status() -> dict[str, Any]:
    """Describe the configured credentials without ever exposing the raw key."""
    env_key = _clean(os.environ.get(API_KEY_ENV))
    if env_key:
        return {
            "configured": True,
            "source": "env",
            "masked_key": mask_api_key(env_key),
            "is_test_mode": is_test_api_key(env_key),
            "base_url": _clean(os.environ.get(BASE_URL_ENV)),
        }
    stored = _file_credentials()
    if stored is not None:
        file_key, file_base = stored
        return {
            "configured": True,
            "source": "file",
            "masked_key": mask_api_key(file_key),
            "is_test_mode": is_test_api_key(file_key),
            "base_url": file_base,
        }
    return {
        "configured": False,
        "source": None,
        "masked_key": None,
        "is_test_mode": False,
        "base_url": None,
    }
