"""End-to-end integration tests binding __init__, server_routes, auth, client and the SDK."""

from __future__ import annotations

import importlib.util
import json
import sys
import types
from pathlib import Path
from typing import Any

import httpx
import pytest
import respx
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

ROOT = Path(__file__).resolve().parent.parent


def _load_root_with_mock_server(
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[Any, web.RouteTableDef]:
    routes = web.RouteTableDef()
    fake_instance = types.SimpleNamespace(routes=routes)
    fake_server = types.ModuleType("server")
    fake_server.PromptServer = types.SimpleNamespace(instance=fake_instance)  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "server", fake_server)

    spec = importlib.util.spec_from_file_location(
        "comfyui_bulkit_integration",
        ROOT / "__init__.py",
        submodule_search_locations=[str(ROOT)],
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, module)
    spec.loader.exec_module(module)
    return module, routes


@pytest.mark.anyio
async def test_root_init_registers_routes_against_real_auth_client_and_sdk(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("BULKIT_COMFY_CONFIG_DIR", str(tmp_path))
    monkeypatch.delenv("BULKIT_API_KEY", raising=False)
    monkeypatch.delenv("BULKIT_BASE_URL", raising=False)

    module, routes = _load_root_with_mock_server(monkeypatch)
    assert module.WEB_DIRECTORY == "./web/js"
    assert len(module.NODE_CLASS_MAPPINGS) == 6

    app = web.Application()
    app.add_routes(routes)

    secret_key = "bk_test_integration_secret_9999"
    base_url = "https://api.bulkit.test"

    channel_payload = [
        {
            "id": "chn_ig_1",
            "platform": "instagram",
            "name": "Studio IG",
            "username": "studio_ig",
            "needsReconnect": False,
            "revokedAt": None,
            "metricsStatus": "available",
            "manageStatus": "available",
            "continuationStatus": "available",
            "commentsStatus": "available",
            "connectedAt": "2026-01-01T00:00:00Z",
        }
    ]

    with respx.mock(assert_all_called=False) as router:
        channels_route = router.get(f"{base_url}/public/v1/channels").mock(
            return_value=httpx.Response(200, json=channel_payload)
        )
        router.get(f"{base_url}/public/v1/tags").mock(
            return_value=httpx.Response(
                200,
                json=[{"id": "tag_1", "name": "launch", "color": "#22b573", "postCount": 3}],
            )
        )

        async with TestClient(TestServer(app)) as client:
            # 1. Initially unconfigured
            resp = await client.get("/bulkit/status")
            assert resp.status == 200
            status_body = await resp.json()
            assert status_body["configured"] is False
            assert secret_key not in json.dumps(status_body)

            # 2. Save + verify via real Bulkit SDK -> persists to 0o600 credentials.json
            resp = await client.post(
                "/bulkit/credentials",
                json={"api_key": secret_key, "base_url": base_url, "verify": True},
            )
            assert resp.status == 200
            save_text = await resp.text()
            assert secret_key not in save_text
            save_body = json.loads(save_text)
            assert save_body["ok"] is True
            assert save_body["configured"] is True
            assert save_body["source"] == "file"
            assert save_body["is_test_mode"] is True
            assert save_body["channel_count"] == 1
            assert (tmp_path / "credentials.json").exists()

            # 3. Fetch channels through real auth + client + SDK, then verify cache hit
            resp = await client.get("/bulkit/channels")
            assert resp.status == 200
            ch_body = await resp.json()
            assert ch_body["cached"] is False
            assert ch_body["is_test_mode"] is True
            assert ch_body["channels"][0]["id"] == "chn_ig_1"
            assert ch_body["channels"][0]["username"] == "studio_ig"
            assert secret_key not in json.dumps(ch_body)

            calls_after_first = channels_route.call_count
            resp = await client.get("/bulkit/channels")
            assert resp.status == 200
            assert (await resp.json())["cached"] is True
            assert channels_route.call_count == calls_after_first

            # 4. Tags endpoint works through real SDK
            resp = await client.get("/bulkit/tags")
            assert resp.status == 200
            tags_body = await resp.json()
            assert tags_body["tags"][0]["name"] == "launch"

            # 5. Clear credentials removes file and invalidates state
            resp = await client.delete("/bulkit/credentials")
            assert resp.status == 200
            clear_body = await resp.json()
            assert clear_body["ok"] is True
            assert clear_body["configured"] is False
            assert not (tmp_path / "credentials.json").exists()
