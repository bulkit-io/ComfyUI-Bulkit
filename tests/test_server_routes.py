"""Route contracts run against real aiohttp sockets, with no ComfyUI or SDK."""

from __future__ import annotations

import asyncio
import importlib.util
import json
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

# Loading the file directly also works before the parallel core implementation exists.
spec = importlib.util.spec_from_file_location(
    "bulkit_route_contracts",
    Path(__file__).parents[1] / "bulkit_comfy" / "server_routes.py",
)
assert spec and spec.loader
routes = importlib.util.module_from_spec(spec)
spec.loader.exec_module(routes)
SECRET = "bk_test_SUPER_SECRET_MUST_NEVER_BE_ECHOED"


class AuthenticationError(Exception):
    pass


class FakeAuth:
    def __init__(self):
        self.key = SECRET
        self.base_url = None
        self.saved = []

    def get_credential_status(self):
        return {
            "configured": bool(self.key),
            "source": "file" if self.key else None,
            "masked_key": "bk_test_…ECHOED" if self.key else None,
            "is_test_mode": bool(self.key and self.key.startswith("bk_test_")),
            "base_url": self.base_url,
        }

    def resolve_credentials(self):
        return SimpleNamespace(api_key=self.key, base_url=self.base_url)

    def save_credentials(self, key, base_url=None):
        self.saved.append((key, base_url))
        self.key, self.base_url = key, base_url

    def clear_credentials(self):
        self.key = None


class FakeSDK:
    def __init__(self):
        self.calls = 0
        self.factory_calls = []
        self.failure = None
        self.closes = 0
        self.main_thread = threading.get_ident()
        self.channels = SimpleNamespace(list=self.list_channels, capabilities=self.capabilities)
        self.tags = SimpleNamespace(list=self.list_tags)

    def factory(self, **kwargs):
        assert threading.get_ident() != self.main_thread
        self.factory_calls.append(kwargs)
        return self

    def close(self):
        assert threading.get_ident() != self.main_thread
        self.closes += 1

    def list_channels(self):
        assert threading.get_ident() != self.main_thread
        self.calls += 1
        if self.failure:
            raise self.failure
        return [
            SimpleNamespace(
                id="ch_1",
                platform="instagram",
                name="Studio",
                username="studio",
                needs_reconnect=True,
            ),
            {
                "id": "ch_2",
                "platform": "x",
                "name": "Team",
                "account": {"username": "team"},
            },
        ]

    def capabilities(self, channel_id):
        assert threading.get_ident() != self.main_thread
        if self.failure:
            raise self.failure
        return SimpleNamespace(model_dump=lambda **kwargs: {"options": [], "channel": channel_id})

    def list_tags(self):
        assert threading.get_ident() != self.main_thread
        if self.failure:
            raise self.failure
        return [{"id": "tag_1", "name": "AI art"}]


@pytest.fixture
def state():
    auth, sdk = FakeAuth(), FakeSDK()
    return SimpleNamespace(
        auth=auth, sdk=sdk, handlers=routes.BulkitRouteHandlers(auth, sdk.factory)
    )


async def serve(state, scenario):
    table = web.RouteTableDef()
    for method, path, name in (
        ("get", "/bulkit/status", "status"),
        ("post", "/bulkit/credentials", "save"),
        ("delete", "/bulkit/credentials", "clear"),
        ("get", "/bulkit/channels", "channels"),
        ("get", "/bulkit/channels/{channel_id}/capabilities", "capabilities"),
        ("get", "/bulkit/tags", "tags"),
    ):
        getattr(table, method)(path)(getattr(state.handlers, name))
    app = web.Application()
    app.add_routes(table)
    async with TestClient(TestServer(app)) as client:
        await scenario(client)


async def checked(response, status=200):
    assert response.status == status
    assert response.headers["Cache-Control"] == "no-store"
    body = await response.text()
    assert SECRET not in body
    assert SECRET not in str(response.headers)
    return json.loads(body)


def test_status_and_unconfigured(state):
    async def scenario(client):
        data = await checked(await client.get("/bulkit/status"))
        assert data["configured"] and data["source"] == "file"
        assert data["is_test_mode"]
        state.auth.key = None
        assert not (await checked(await client.get("/bulkit/status")))["configured"]
        await checked(await client.get("/bulkit/channels"), 401)

    asyncio.run(serve(state, scenario))


def test_save_verifies_before_saving_and_forwards_base_url(state):
    async def scenario(client):
        data = await checked(
            await client.post(
                "/bulkit/credentials",
                json={
                    "api_key": SECRET,
                    "base_url": "https://example.com/api",
                },
            )
        )
        assert data["ok"] and data["channel_count"] == 2
        assert state.sdk.calls == 1
        assert state.sdk.closes == 1
        assert state.sdk.factory_calls == [
            {"api_key": SECRET, "base_url": "https://example.com/api"}
        ]
        assert state.auth.saved == [(SECRET, "https://example.com/api")]

    asyncio.run(serve(state, scenario))


def test_save_verification_failure_does_not_save(state):
    async def scenario(client):
        state.sdk.failure = AuthenticationError(f"Rejected key {SECRET}")
        await checked(await client.post("/bulkit/credentials", json={"api_key": SECRET}), 401)
        assert state.auth.saved == []
        assert state.sdk.closes == 1

    asyncio.run(serve(state, scenario))


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"api_key": ""},
        {"api_key": "  "},
        {"api_key": 42},
        {"api_key": SECRET, "verify": "false"},
        {"api_key": SECRET, "base_url": 123},
        [],
        None,
    ],
)
def test_save_rejects_invalid_body(state, body):
    async def scenario(client):
        await checked(await client.post("/bulkit/credentials", json=body), 400)
        assert not state.auth.saved and not state.sdk.calls

    asyncio.run(serve(state, scenario))


def test_save_can_skip_verification(state):
    async def scenario(client):
        data = await checked(
            await client.post("/bulkit/credentials", json={"api_key": SECRET, "verify": False})
        )
        assert data["channel_count"] is None and not state.sdk.calls
        assert state.auth.saved == [(SECRET, None)]

    asyncio.run(serve(state, scenario))


def test_channels_cache_refresh_ttl_and_credential_invalidation(state, monkeypatch):
    async def scenario(client):
        first = await checked(await client.get("/bulkit/channels"))
        assert first["cached"] is False and first["is_test_mode"] is True
        assert first["channels"][0] == {
            "id": "ch_1",
            "platform": "instagram",
            "name": "Studio",
            "username": "studio",
            "needs_reconnect": True,
        }
        assert first["channels"][1]["username"] == "team"
        assert (await checked(await client.get("/bulkit/channels")))["cached"]
        assert state.sdk.calls == 1
        assert not (await checked(await client.get("/bulkit/channels?refresh=1")))["cached"]
        state.handlers._cache_time -= 31
        assert not (await checked(await client.get("/bulkit/channels")))["cached"]
        assert state.sdk.calls == 3
        await checked(
            await client.post("/bulkit/credentials", json={"api_key": SECRET, "verify": False})
        )
        assert not (await checked(await client.get("/bulkit/channels")))["cached"]
        assert state.sdk.calls == 4
        state.auth.key = "bk_test_rotated"
        assert not (await checked(await client.get("/bulkit/channels")))["cached"]
        assert state.sdk.calls == 5
        await checked(await client.delete("/bulkit/credentials"))
        assert state.handlers._cache is None
        assert not (await checked(await client.get("/bulkit/status")))["configured"]

    asyncio.run(serve(state, scenario))


def test_capabilities_and_tags(state):
    async def scenario(client):
        assert await checked(await client.get("/bulkit/channels/ch_1/capabilities")) == {
            "options": [],
            "channel": "ch_1",
        }
        assert await checked(await client.get("/bulkit/tags")) == {
            "tags": [{"id": "tag_1", "name": "AI art"}]
        }

    asyncio.run(serve(state, scenario))


@pytest.mark.parametrize("method", ["post", "delete"])
@pytest.mark.parametrize(
    "headers",
    [
        {"Origin": "https://evil.example"},
        {"Origin": "null"},
        {"Sec-Fetch-Site": "cross-site"},
        {"Origin": "http://localhost:9999"},
    ],
)
def test_cross_origin_mutations_rejected(state, method, headers):
    async def scenario(client):
        await checked(
            await getattr(client, method)(
                "/bulkit/credentials", headers=headers, json={"api_key": SECRET}
            ),
            403,
        )
        assert state.auth.key == SECRET and not state.auth.saved and not state.sdk.calls

    asyncio.run(serve(state, scenario))


@pytest.mark.parametrize("method", ["post", "delete"])
def test_same_origin_mutations_allowed(state, method):
    async def scenario(client):
        origin = str(client.make_url("/")).rstrip("/")
        await checked(
            await getattr(client, method)(
                "/bulkit/credentials",
                headers={"Origin": origin},
                json={"api_key": SECRET, "verify": False},
            )
        )

    asyncio.run(serve(state, scenario))


class StatusError(RuntimeError):
    status_code: int | None = None


@pytest.mark.parametrize(
    "path", ["/bulkit/channels", "/bulkit/tags", "/bulkit/channels/ch_1/capabilities"]
)
@pytest.mark.parametrize("status", [401, 429, 503, None])
def test_sdk_errors_are_sanitized(state, path, status):
    async def scenario(client):
        exc = StatusError(f"Dangerous upstream response containing {SECRET}")
        exc.status_code = status
        state.sdk.failure = exc
        await checked(await client.get(path), status or 502)

    asyncio.run(serve(state, scenario))


def test_registration_is_lazy_and_idempotent(state, monkeypatch):
    original = routes.importlib.import_module

    def fake_import(name):
        if name == "server":
            return SimpleNamespace(PromptServer=SimpleNamespace(instance=None))
        return original(name)

    monkeypatch.setattr(routes.importlib, "import_module", fake_import)
    assert routes.register_routes() is False
    monkeypatch.setattr(routes, "BulkitRouteHandlers", lambda: state.handlers)
    server = SimpleNamespace(routes=web.RouteTableDef())
    assert routes.register_routes(server)
    assert len(server.routes) == 6
    assert routes.register_routes(server)
    assert len(server.routes) == 6


def test_missing_optional_runtime_dependencies(monkeypatch):
    def unavailable(name):
        raise ImportError(name)

    monkeypatch.setattr(routes.importlib, "import_module", unavailable)
    assert routes.register_routes() is False
    assert routes.register_routes(SimpleNamespace(routes=web.RouteTableDef())) is False


def test_lazy_imports_follow_comfyui_package_namespace(monkeypatch):
    imports = []

    def fake_import(name):
        imports.append(name)
        return SimpleNamespace(build_client=lambda: "client")

    monkeypatch.setattr(routes, "__package__", "custom_nodes.ComfyUI-Bulkit.bulkit_comfy")
    monkeypatch.setattr(routes.importlib, "import_module", fake_import)
    handler = routes.BulkitRouteHandlers()
    assert handler.auth is not None
    assert handler.client() == "client"
    assert imports == [
        "custom_nodes.ComfyUI-Bulkit.bulkit_comfy.auth",
        "custom_nodes.ComfyUI-Bulkit.bulkit_comfy.client",
    ]


def test_successful_proxy_payload_redacts_accidental_secret(state):
    async def scenario(client):
        state.sdk.tags.list = lambda: [{"id": "t", "name": SECRET, "api_key": SECRET}]
        data = await checked(await client.get("/bulkit/tags"))
        assert data == {"tags": [{"id": "t", "name": "[redacted]"}]}

    asyncio.run(serve(state, scenario))


def test_workflow_json_links_slots_and_widget_contracts():
    """Keep shipped graph wiring aligned with PLAN.md, even without core nodes."""
    contracts = {
        "BulkitCreatePost": {
            "inputs": [
                ("client", "BULKIT_CLIENT"),
                ("media_ids", "BULKIT_MEDIA_IDS"),
                ("images", "IMAGE"),
                ("video", "VIDEO"),
                ("vhs_filenames", "VHS_FILENAMES"),
            ],
            "outputs": [
                ("post_id", "STRING"),
                ("status", "STRING"),
                ("response_json", "STRING"),
            ],
            "widgets": [
                "channel_ids",
                "content",
                "intent",
                "enabled",
                "scheduled_at",
                "title",
                "post_type",
                "platform_options_json",
                "tag_ids",
                "image_format",
                "idempotency_key",
            ],
        },
        "BulkitUploadImage": {
            "inputs": [
                ("images", "IMAGE"),
                ("client", "BULKIT_CLIENT"),
                ("existing_media_ids", "BULKIT_MEDIA_IDS"),
            ],
            "outputs": [
                ("media_ids", "BULKIT_MEDIA_IDS"),
                ("media_ids_json", "STRING"),
                ("images", "IMAGE"),
            ],
            "widgets": [
                "format",
                "quality",
                "filename_prefix",
                "enabled",
                "alt_text",
                "force_reupload",
            ],
        },
        "BulkitUploadVideo": {
            "inputs": [
                ("client", "BULKIT_CLIENT"),
                ("video", "VIDEO"),
                ("vhs_filenames", "VHS_FILENAMES"),
                ("existing_media_ids", "BULKIT_MEDIA_IDS"),
            ],
            "outputs": [
                ("media_ids", "BULKIT_MEDIA_IDS"),
                ("media_ids_json", "STRING"),
            ],
            "widgets": ["enabled", "file_path", "alt_text", "force_reupload"],
        },
        "BulkitGetPostStatus": {
            "inputs": [("post_id", "STRING"), ("client", "BULKIT_CLIENT")],
            "outputs": [
                ("status", "STRING"),
                ("remote_urls_json", "STRING"),
                ("response_json", "STRING"),
            ],
            "widgets": [
                "post_id",
                "wait_until_terminal",
                "timeout_seconds",
                "poll_interval_seconds",
            ],
        },
    }
    paths = sorted((Path(__file__).parents[1] / "examples").glob("*.json"))
    assert len(paths) == 3
    for path in paths:
        graph = json.loads(path.read_text())
        nodes = {node["id"]: node for node in graph["nodes"]}
        assert len(nodes) == len(graph["nodes"])
        links = {link[0]: link for link in graph["links"]}
        assert len(links) == len(graph["links"])
        assert graph["last_node_id"] == max(nodes)
        assert graph["last_link_id"] == max(links)
        for link_id, source, source_slot, target, target_slot, kind in links.values():
            output = nodes[source]["outputs"][source_slot]
            input_ = nodes[target]["inputs"][target_slot]
            assert output["type"] == input_["type"] == kind
            assert input_["link"] == link_id and link_id in output["links"]
        for node in nodes.values():
            for slot, output in enumerate(node["outputs"]):
                assert output["slot_index"] == slot
                for link_id in output["links"]:
                    assert links[link_id][1:3] == [node["id"], slot]
            for slot, input_ in enumerate(node["inputs"]):
                if input_["link"] is not None:
                    assert links[input_["link"]][3:5] == [node["id"], slot]
            if node["type"].startswith("Bulkit"):
                contract = contracts[node["type"]]
                assert [(i["name"], i["type"]) for i in node["inputs"]] == contract["inputs"]
                assert [(o["name"], o["type"]) for o in node["outputs"]] == contract["outputs"]
                assert len(node["widgets_values"]) == len(contract["widgets"])
                values = dict(zip(contract["widgets"], node["widgets_values"], strict=True))
                assert "api_key" not in values
                if "intent" in values:
                    assert values["intent"] in {"draft", "schedule"}
                    assert values["channel_ids"] == "" and values["enabled"] is True
                    if values["intent"] == "schedule":
                        assert values["scheduled_at"] == "2030-01-15T15:00:00Z"
                if "format" in values:
                    assert values["format"] in {"PNG", "JPEG", "WEBP"}
                    assert values["alt_text"]
