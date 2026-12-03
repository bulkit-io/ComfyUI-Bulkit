"""Thin helpers around the official ``bulkit`` Python SDK.

Everything network-related (transport, retries, multipart uploads, error parsing) is done
by the SDK; this module only resolves credentials, builds clients, turns SDK exceptions
into actionable messages for ComfyUI users, and derives deterministic idempotency keys.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal

from .auth import ResolvedCredentials, is_test_api_key, mask_api_key, resolve_credentials

if TYPE_CHECKING:
    from bulkit import Bulkit

__all__ = [
    "BulkitClientConfig",
    "build_client",
    "derive_idempotency_key",
    "format_bulkit_error",
    "resolve_client_config",
]

_MAX_PREFIX_LENGTH = 48
_PREFIX_SANITIZER = re.compile(r"[^A-Za-z0-9_-]+")


@dataclass(frozen=True, repr=False)
class BulkitClientConfig:
    api_key: str
    base_url: str | None = None
    source: Literal["explicit", "env", "file"] = "env"
    is_test_mode: bool = False

    def __repr__(self) -> str:
        # This object travels through ComfyUI's execution graph as BULKIT_CLIENT; its repr
        # can surface in logs and tracebacks, so the raw key must never appear in it.
        return (
            f"BulkitClientConfig(api_key={mask_api_key(self.api_key)!r}, "
            f"base_url={self.base_url!r}, source={self.source!r}, "
            f"is_test_mode={self.is_test_mode!r})"
        )

    __str__ = __repr__

    @property
    def masked_key(self) -> str:
        return mask_api_key(self.api_key)

    @classmethod
    def from_credentials(cls, credentials: ResolvedCredentials) -> BulkitClientConfig:
        return cls(
            api_key=credentials.api_key,
            base_url=credentials.base_url,
            source=credentials.source,
            is_test_mode=credentials.is_test_mode,
        )


def resolve_client_config(
    config: BulkitClientConfig | None = None,
    *,
    api_key: str | None = None,
    base_url: str | None = None,
) -> BulkitClientConfig:
    """Return ``config`` (with an optional ``base_url`` override) or resolve a fresh one."""
    if config is not None:
        override_base = (base_url or "").strip() or None
        override_key = (api_key or "").strip() or None
        if override_key is None and override_base is None:
            return config
        key = override_key or config.api_key
        return BulkitClientConfig(
            api_key=key,
            base_url=override_base or config.base_url,
            source="explicit" if override_key else config.source,
            is_test_mode=is_test_api_key(key),
        )
    return BulkitClientConfig.from_credentials(resolve_credentials(api_key, base_url))


def build_client(
    config: BulkitClientConfig | None = None,
    *,
    api_key: str | None = None,
    base_url: str | None = None,
) -> Bulkit:
    """Build a synchronous :class:`bulkit.Bulkit` client.

    With ``config`` the client uses that configuration; otherwise credentials resolve via
    :func:`bulkit_comfy.auth.resolve_credentials` (explicit > env > credentials file).

    Raises:
        ValueError: when no API key is configured anywhere.
    """
    from bulkit import Bulkit

    resolved = resolve_client_config(config, api_key=api_key, base_url=base_url)
    return Bulkit(api_key=resolved.api_key, base_url=resolved.base_url)


def _field_errors(exc: Any) -> list[str]:
    details = getattr(exc, "details", None) or []
    lines: list[str] = []
    for detail in details:
        field = getattr(detail, "field", None)
        message = getattr(detail, "message", None)
        if field and message:
            lines.append(f"{field}: {message}")
        elif message:
            lines.append(str(message))
    return lines


def format_bulkit_error(exc: Exception) -> str:
    """Turn an exception from the Bulkit SDK into a clear, actionable message.

    Includes the API error code, offending field, per-field validation errors and the
    ``request_id`` (quote it to Bulkit support) whenever the API provided them. Never
    includes headers or response bodies, which could echo credentials.
    """
    import bulkit

    if isinstance(exc, bulkit.APIError):
        hints: list[tuple[type[bulkit.APIError], str]] = [
            (
                bulkit.AuthenticationError,
                "Bulkit rejected the API key. Check it in ComfyUI Settings > Bulkit or the "
                "BULKIT_API_KEY environment variable; it may be revoked or mistyped.",
            ),
            (
                bulkit.QuotaExceededError,
                "Your Bulkit plan's allowance for this period is used up. Upgrade or wait "
                "for the next billing period at https://bulkit.io.",
            ),
            (
                bulkit.PermissionDeniedError,
                "This API key lacks permission for that action. Create a key with the "
                "required scope in Bulkit settings.",
            ),
            (bulkit.NotFoundError, "Not found. Check the ID belongs to this Bulkit workspace."),
            (
                bulkit.ConflictError,
                "Conflict: the resource's state forbids this, or an identical request is "
                "still in progress. Wait a moment and retry.",
            ),
            (
                bulkit.PayloadTooLargeError,
                "File too large. Images must be at most 10 MB (try JPEG/WEBP or lower "
                "quality); videos up to 100 MB upload directly, larger MP4/MOV use multipart.",
            ),
            (
                bulkit.UnsupportedMediaTypeError,
                "Unsupported file type. Use PNG, JPEG or WEBP images, or MP4/MOV video.",
            ),
            (
                bulkit.UnprocessableEntityError,
                "Bulkit refused the request (a platform rule was not met, or the "
                "idempotency key was reused with a different payload).",
            ),
            (
                bulkit.BadRequestError,
                "Bulkit rejected the request as invalid. Check the node inputs.",
            ),
            (
                bulkit.RateLimitError,
                "Rate limited by Bulkit. Slow down and retry shortly.",
            ),
            (
                bulkit.InternalServerError,
                "Bulkit had a temporary server problem. Retry in a moment; requests with "
                "the same idempotency key will not double-post.",
            ),
        ]
        headline = next(
            (text for cls, text in hints if isinstance(exc, cls)),
            "The Bulkit API returned an error.",
        )
        parts = [f"Bulkit API error {exc.status_code}"]
        if exc.code:
            parts[0] += f" [{exc.code}]"
        parts[0] += f": {exc.message}"
        parts.append(headline)
        if exc.field:
            parts.append(f"Field: {exc.field}")
        field_lines = _field_errors(exc)
        if field_lines:
            parts.append("Details:\n" + "\n".join(f"  - {line}" for line in field_lines))
        if isinstance(exc, bulkit.RateLimitError) and exc.retry_after is not None:
            parts.append(f"Retry after: {exc.retry_after:g}s")
        if exc.request_id:
            parts.append(f"Request ID: {exc.request_id}")
        return "\n".join(parts)

    if isinstance(exc, bulkit.APIConnectionTimeoutError):
        return (
            "Bulkit request timed out. Check your network connection and retry; large "
            "uploads may need a faster connection."
        )
    if isinstance(exc, bulkit.APIConnectionError):
        return (
            f"Could not reach the Bulkit API ({exc.message}). Check your network connection "
            "and BULKIT_BASE_URL / base URL setting."
        )
    if isinstance(exc, bulkit.APIResponseValidationError):
        return (
            f"Bulkit returned an unexpected response (HTTP {exc.status_code}). Try updating "
            "the bulkit package: pip install -U bulkit"
        )
    if isinstance(exc, bulkit.BulkitError):
        return f"Bulkit error: {exc}"
    if isinstance(exc, ValueError):
        return str(exc)
    return f"{type(exc).__name__}: {exc}"


def _canonical_json(payload: Any) -> str:
    return json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        default=_json_default,
    )


def _json_default(value: Any) -> Any:
    if isinstance(value, (set, frozenset)):
        return sorted(str(v) for v in value)  # pyright: ignore[reportUnknownVariableType]
    if isinstance(value, bytes):
        return hashlib.sha256(value).hexdigest()
    model_dump = getattr(value, "model_dump", None)
    if callable(model_dump):
        return model_dump(mode="json")
    return repr(value)


def derive_idempotency_key(prefix: str, payload: Any) -> str:
    """Derive a stable ``Idempotency-Key`` from ``prefix`` and a JSON-able ``payload``.

    The same payload always yields the same key, so ComfyUI re-runs and SDK retries replay
    the original request instead of creating duplicates. Keys are at most ~113 characters,
    well under both the 255-character API limit and the 246-character multipart limit.
    """
    clean_prefix = _PREFIX_SANITIZER.sub("-", prefix or "").strip("-")[:_MAX_PREFIX_LENGTH]
    digest = hashlib.sha256(_canonical_json(payload).encode("utf-8")).hexdigest()
    return f"{clean_prefix or 'bulkit'}-{digest}"
