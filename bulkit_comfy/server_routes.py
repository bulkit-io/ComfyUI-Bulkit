"""Optional ComfyUI routes. Dependencies bind only when a request needs them."""

# HTTP boundary: catch SDK/runtime errors so their potentially secret-bearing
# tracebacks and messages are never sent to the browser or aiohttp error log.
# ruff: noqa: BLE001

from __future__ import annotations

import asyncio
import importlib
import time
from typing import Any
from urllib.parse import urlsplit


def _jsonable(value: Any) -> Any:
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json")
    if isinstance(value, dict):
        return {k: _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    return value


def _field(value: Any, key: str, default: Any = None) -> Any:
    return value.get(key, default) if isinstance(value, dict) else getattr(value, key, default)


def _items(value: Any) -> list[Any]:
    if isinstance(value, (list, tuple)):
        return list(value)
    return list(_field(value, "data", _field(value, "items", [])))


def _redact(value: Any, secret: str | None) -> Any:
    if isinstance(value, dict):
        return {
            k: _redact(v, secret)
            for k, v in value.items()
            if k.lower() not in {"api_key", "apikey", "authorization"}
        }
    if isinstance(value, list):
        return [_redact(v, secret) for v in value]
    if isinstance(value, str) and secret:
        return value.replace(secret, "[redacted]")
    return value


def _same_origin(request: Any) -> bool:
    """Reject browser CSRF, including remote origins targeting loopback servers."""
    if request.headers.get("Sec-Fetch-Site", "").lower() == "cross-site":
        return False
    origin = request.headers.get("Origin")
    if not origin:
        return True  # CLI/headless requests have no browser origin.
    try:
        parsed = urlsplit(origin)
        target = urlsplit(f"{request.scheme}://{request.host}")
        return (
            parsed.scheme in {"http", "https"}
            and parsed.scheme == target.scheme
            and parsed.hostname == target.hostname
            and (parsed.port or (443 if parsed.scheme == "https" else 80))
            == (target.port or (443 if target.scheme == "https" else 80))
            and not parsed.username
            and not parsed.path
            and not parsed.query
            and not parsed.fragment
        )
    except ValueError:
        return False


class BulkitRouteHandlers:
    def __init__(self, auth_module: Any = None, client_factory: Any = None) -> None:
        self._auth_module = auth_module
        self._client_factory = client_factory
        self._cache: dict[str, Any] | None = None
        self._cache_time = 0.0
        self._cache_identity: Any = None
        self._generation = 0

    @property
    def auth(self) -> Any:
        package = __package__ or "bulkit_comfy"
        return self._auth_module or importlib.import_module(f"{package}.auth")

    def client(self, **kwargs: Any) -> Any:
        factory = self._client_factory
        if factory is None:
            package = __package__ or "bulkit_comfy"
            factory = importlib.import_module(f"{package}.client").build_client
        return factory(**kwargs)

    def sdk_call(self, operation: Any, **kwargs: Any) -> Any:
        """Construct, use and close each synchronous SDK client in one thread."""
        client = self.client(**kwargs)
        try:
            return operation(client)
        finally:
            close = getattr(client, "close", None)
            if callable(close):
                close()

    def invalidate(self) -> None:
        self._cache = None
        self._generation += 1

    def response(self, data: Any, status: int = 200) -> Any:
        from aiohttp import web

        secret = None
        try:
            secret = self.auth.resolve_credentials().api_key
        except Exception:
            secret = None  # Unconfigured/headless responses must still work.
        return web.json_response(
            _redact(_jsonable(data), secret),
            status=status,
            headers={"Cache-Control": "no-store"},
        )

    def error(self, exc: Exception) -> Any:
        # SDK exceptions can contain request bodies, URLs, or keys. Never echo them.
        name = type(exc).__name__
        code = getattr(exc, "status_code", None)
        if name == "AuthenticationError" or code == 401:
            return self.response(
                {"error": "Bulkit authentication failed. Configure a valid API key."},
                401,
            )
        if isinstance(exc, ValueError):
            return self.response(
                {"error": "Bulkit credentials or request configuration is invalid."},
                400,
            )
        if isinstance(code, int) and 400 <= code <= 599:
            return self.response(
                {"error": "Bulkit API request failed. Check your connection and account."},
                code,
            )
        return self.response(
            {"error": "Bulkit request failed. Check your connection and configuration."},
            502,
        )

    async def status(self, request: Any) -> Any:
        try:
            return self.response(self.auth.get_credential_status())
        except Exception as exc:
            return self.error(exc)

    async def save(self, request: Any) -> Any:
        if not _same_origin(request):
            return self.response({"error": "Cross-site credential changes are forbidden."}, 403)
        try:
            body = await request.json()
            if not isinstance(body, dict):
                return self.response({"error": "Expected a JSON object."}, 400)
            key = body.get("api_key")
            base_url = body.get("base_url")
            verify = body.get("verify", True)
            if not isinstance(key, str) or not key.strip():
                return self.response({"error": "A non-empty API key is required."}, 400)
            if base_url is not None and not isinstance(base_url, str):
                return self.response({"error": "Base URL must be a string."}, 400)
            base_url = base_url.strip() or None if base_url is not None else None
            if not isinstance(verify, bool):
                return self.response({"error": "Verify must be a boolean."}, 400)
            count = None
            if verify:

                def check() -> int:
                    return self.sdk_call(
                        lambda client: len(_items(client.channels.list())),
                        api_key=key.strip(),
                        base_url=base_url,
                    )

                count = await asyncio.to_thread(check)
            self.auth.save_credentials(key.strip(), base_url=base_url)
            self.invalidate()
            return self.response(
                {
                    "ok": True,
                    **self.auth.get_credential_status(),
                    "channel_count": count,
                }
            )
        except (ValueError, TypeError):
            return self.response({"error": "Invalid JSON or credential configuration."}, 400)
        except Exception as exc:
            return self.error(exc)

    async def clear(self, request: Any) -> Any:
        if not _same_origin(request):
            return self.response({"error": "Cross-site credential changes are forbidden."}, 403)
        try:
            self.auth.clear_credentials()
            self.invalidate()
            return self.response({"ok": True, **self.auth.get_credential_status()})
        except Exception as exc:
            return self.error(exc)

    async def channels(self, request: Any) -> Any:
        try:
            status = self.auth.get_credential_status()
            if not status.get("configured"):
                return self.response({"error": "Configure a Bulkit API key in Settings."}, 401)
            # Identity never leaves memory; detects environment credential changes too.
            creds = self.auth.resolve_credentials()
            identity = (creds.api_key, creds.base_url)
            if (
                self._cache is not None
                and self._cache_identity == identity
                and time.monotonic() - self._cache_time < 30
                and request.query.get("refresh") != "1"
            ):
                return self.response({**self._cache, "cached": True})
            generation = self._generation

            def fetch() -> list[dict[str, Any]]:
                channels = self.sdk_call(lambda client: _items(client.channels.list()))
                result = []
                for channel in channels:
                    account = _field(channel, "account", {})
                    result.append(
                        {
                            "id": _field(channel, "id"),
                            "platform": _field(channel, "platform"),
                            "name": _field(channel, "name") or _field(account, "name", ""),
                            "username": _field(channel, "username") or _field(account, "username"),
                            "needs_reconnect": bool(_field(channel, "needs_reconnect", False)),
                        }
                    )
                return result

            data = {
                "channels": await asyncio.to_thread(fetch),
                "is_test_mode": status["is_test_mode"],
            }
            if generation == self._generation:
                self._cache, self._cache_time, self._cache_identity = (
                    data,
                    time.monotonic(),
                    identity,
                )
            return self.response({**data, "cached": False})
        except Exception as exc:
            return self.error(exc)

    async def capabilities(self, request: Any) -> Any:
        try:
            result = await asyncio.to_thread(
                lambda: self.sdk_call(
                    lambda client: client.channels.capabilities(request.match_info["channel_id"])
                )
            )
            return self.response(result)
        except Exception as exc:
            return self.error(exc)

    async def tags(self, request: Any) -> Any:
        try:
            result = await asyncio.to_thread(
                lambda: self.sdk_call(lambda client: _items(client.tags.list()))
            )
            return self.response({"tags": result})
        except Exception as exc:
            return self.error(exc)


def register_routes(prompt_server: Any | None = None) -> bool:
    if prompt_server is None:
        try:
            server = importlib.import_module("server")
            prompt_server = getattr(server.PromptServer, "instance", None)
        except (ImportError, AttributeError):
            return False
    if prompt_server is None:
        return False
    try:
        importlib.import_module("aiohttp.web")
    except ImportError:
        return False
    if getattr(prompt_server, "_bulkit_routes_registered", False):
        return True
    handlers = BulkitRouteHandlers()
    for method, path, handler in (
        ("get", "/bulkit/status", handlers.status),
        ("post", "/bulkit/credentials", handlers.save),
        ("delete", "/bulkit/credentials", handlers.clear),
        ("get", "/bulkit/channels", handlers.channels),
        ("get", "/bulkit/channels/{channel_id}/capabilities", handlers.capabilities),
        ("get", "/bulkit/tags", handlers.tags),
    ):
        getattr(prompt_server.routes, method)(path)(handler)
    prompt_server._bulkit_routes_registered = True
    return True
