"""Shared fixtures: isolated credential storage and an in-memory fake Bulkit SDK client."""

from __future__ import annotations

import itertools
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from bulkit import Channel, MediaItem, Post

TEST_KEY = "bk_test_abcdefghijklmnopqrstuvwxyz1234"
LIVE_KEY = "bk_live_ZYXWVUTSRQPONMLKJIHGFEDCBA9876"


@pytest.fixture(autouse=True)
def isolated_config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """Never touch the real ~/.config or a developer's BULKIT_API_KEY."""
    config_dir = tmp_path / "bulkit-config"
    monkeypatch.setenv("BULKIT_COMFY_CONFIG_DIR", str(config_dir))
    monkeypatch.delenv("BULKIT_API_KEY", raising=False)
    monkeypatch.delenv("BULKIT_BASE_URL", raising=False)
    yield config_dir


def make_channel(channel_id: str, platform: str = "x", **overrides: Any) -> Channel:
    data: dict[str, Any] = {
        "id": channel_id,
        "platform": platform,
        "name": f"{platform} account",
        "username": f"user_{channel_id}",
        "needsReconnect": False,
        "revokedAt": None,
        "metricsStatus": "reporting",
        "manageStatus": "available",
        "continuationStatus": "available",
        "commentsStatus": "available",
        "connectedAt": "2026-01-01T00:00:00Z",
    }
    data.update(overrides)
    return Channel.model_validate(data)


def make_post(
    post_id: str = "post_1",
    status: str = "draft",
    channels: list[dict[str, Any]] | None = None,
) -> Post:
    channel_list = channels or [
        {
            "channelId": "ch_1",
            "platform": "x",
            "status": status,
            "error": None,
            "publishedAt": None,
            "remoteUrl": None,
            "blocks": [],
        }
    ]
    return Post.model_validate(
        {
            "id": post_id,
            "status": status,
            "scheduledAt": None,
            "publishedAt": None,
            "channels": channel_list,
            "tags": [],
            "createdAt": "2026-01-01T00:00:00Z",
            "updatedAt": "2026-01-01T00:00:00Z",
        }
    )


class FakeMedia:
    def __init__(self) -> None:
        self.upload_calls: list[dict[str, Any]] = []
        self.multipart_calls: list[dict[str, Any]] = []
        self._ids = itertools.count(1)

    def _item(self, file_name: str, mime_type: str) -> MediaItem:
        return MediaItem.model_validate(
            {
                "id": f"med_{next(self._ids)}",
                "url": "https://cdn.example/x",
                "fileName": file_name,
                "mimeType": mime_type,
                "size": 1,
                "altText": None,
                "createdAt": "2026-01-01T00:00:00Z",
            }
        )

    def upload(self, file: Any, **kwargs: Any) -> MediaItem:
        self.upload_calls.append({"file": file, **kwargs})
        return self._item(kwargs["file_name"], kwargs["mime_type"])

    def upload_multipart(self, file: Any, **kwargs: Any) -> MediaItem:
        self.multipart_calls.append({"file": file, **kwargs})
        return self._item(kwargs["file_name"], kwargs["mime_type"])


class FakeChannels:
    def __init__(self) -> None:
        self.items: list[Channel] = []
        self.calls = 0

    def list(self) -> list[Channel]:
        self.calls += 1
        return list(self.items)


class FakePosts:
    def __init__(self) -> None:
        self.create_calls: list[dict[str, Any]] = []
        self.retrieve_calls: list[str] = []
        self.create_result: Post = make_post()
        self.retrieve_results: list[Post] = []

    def create(self, **kwargs: Any) -> Post:
        self.create_calls.append(kwargs)
        return self.create_result

    def retrieve(self, post_id: str) -> Post:
        self.retrieve_calls.append(post_id)
        if len(self.retrieve_results) > 1:
            return self.retrieve_results.pop(0)
        return self.retrieve_results[0]


class FakeBulkit:
    def __init__(self) -> None:
        self.media = FakeMedia()
        self.channels = FakeChannels()
        self.posts = FakePosts()


@pytest.fixture
def fake_sdk(monkeypatch: pytest.MonkeyPatch) -> FakeBulkit:
    """Configure a test key and route every node's SDK client to an in-memory fake."""
    from bulkit_comfy import nodes

    monkeypatch.setenv("BULKIT_API_KEY", TEST_KEY)
    fake = FakeBulkit()
    built: list[Any] = []

    def _build(config: Any = None, **_: Any) -> FakeBulkit:
        built.append(config)
        return fake

    monkeypatch.setattr(nodes, "build_client", _build)
    fake.built_configs = built  # type: ignore[attr-defined]
    return fake


@pytest.fixture
def no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fail loudly if any node tries to build a client."""
    from bulkit_comfy import nodes

    def _boom(*_: Any, **__: Any) -> Any:
        raise AssertionError("network client must not be built")

    monkeypatch.setattr(nodes, "build_client", _boom)
    monkeypatch.setattr(nodes, "resolve_client_config", _boom)
