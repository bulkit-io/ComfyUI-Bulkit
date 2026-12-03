from __future__ import annotations

import importlib.util
import json
import math
import subprocess
import sys
from pathlib import Path
from typing import Any

import bulkit
import httpx
import numpy as np
import pytest
import respx
from conftest import LIVE_KEY, TEST_KEY, FakeBulkit, make_channel, make_post

from bulkit_comfy import nodes
from bulkit_comfy.client import (
    BulkitClientConfig,
    build_client,
    derive_idempotency_key,
    format_bulkit_error,
)
from bulkit_comfy.nodes import (
    NODE_CLASS_MAPPINGS,
    NODE_DISPLAY_NAME_MAPPINGS,
    PLATFORM_IDS,
    BulkitClient,
    BulkitCreatePost,
    BulkitGetPostStatus,
    BulkitListChannels,
    BulkitUploadImage,
    BulkitUploadVideo,
)

ROOT = Path(__file__).resolve().parents[1]


# --- Contract (PLAN.md §3.3) --------------------------------------------------

EXPECTED = {
    "BulkitClient": (
        "Bulkit Client",
        False,
        [],
        ["api_key", "base_url"],
        ("BULKIT_CLIENT",),
        ("client",),
    ),
    "BulkitListChannels": (
        "Bulkit List Channels",
        False,
        ["platform_filter", "exclude_needs_reconnect"],
        ["client"],
        ("STRING", "STRING"),
        ("channel_ids", "channels_json"),
    ),
    "BulkitUploadImage": (
        "Bulkit Upload Image",
        False,
        ["images", "format", "quality", "filename_prefix", "enabled"],
        ["client", "alt_text", "existing_media_ids", "force_reupload"],
        ("BULKIT_MEDIA_IDS", "STRING", "IMAGE"),
        ("media_ids", "media_ids_json", "images"),
    ),
    "BulkitUploadVideo": (
        "Bulkit Upload Video",
        False,
        ["enabled"],
        [
            "client",
            "video",
            "vhs_filenames",
            "file_path",
            "alt_text",
            "existing_media_ids",
            "force_reupload",
        ],
        ("BULKIT_MEDIA_IDS", "STRING"),
        ("media_ids", "media_ids_json"),
    ),
    "BulkitCreatePost": (
        "Bulkit Create Post",
        True,
        ["channel_ids", "content", "intent", "enabled"],
        [
            "client",
            "media_ids",
            "images",
            "video",
            "vhs_filenames",
            "scheduled_at",
            "title",
            "post_type",
            "platform_options_json",
            "tag_ids",
            "image_format",
            "idempotency_key",
        ],
        ("STRING", "STRING", "STRING"),
        ("post_id", "status", "response_json"),
    ),
    "BulkitGetPostStatus": (
        "Bulkit Get Post Status",
        True,
        ["post_id", "wait_until_terminal", "timeout_seconds", "poll_interval_seconds"],
        ["client"],
        ("STRING", "STRING", "STRING"),
        ("status", "remote_urls_json", "response_json"),
    ),
}


@pytest.mark.parametrize("key", list(EXPECTED))
def test_node_contract(key: str) -> None:
    display, output_node, required, optional, rtypes, rnames = EXPECTED[key]
    cls = NODE_CLASS_MAPPINGS[key]
    assert NODE_DISPLAY_NAME_MAPPINGS[key] == display
    assert cls.CATEGORY == "Bulkit"
    assert getattr(cls, "OUTPUT_NODE", False) is output_node
    spec = cls.INPUT_TYPES()
    assert list(spec["required"]) == required
    assert list(spec.get("optional", {})) == optional
    assert rtypes == cls.RETURN_TYPES
    assert rnames == cls.RETURN_NAMES
    assert callable(getattr(cls(), cls.FUNCTION))


def test_widget_defaults() -> None:
    lc = BulkitListChannels.INPUT_TYPES()["required"]
    assert lc["platform_filter"][0] == ["all", *PLATFORM_IDS]
    assert len(PLATFORM_IDS) == 12
    assert lc["exclude_needs_reconnect"][1]["default"] is True

    ui = BulkitUploadImage.INPUT_TYPES()
    assert ui["required"]["format"][0] == ["PNG", "JPEG", "WEBP"]
    q = ui["required"]["quality"][1]
    assert (q["default"], q["min"], q["max"]) == (92, 1, 100)
    assert ui["required"]["filename_prefix"][1]["default"] == "comfyui"
    assert ui["required"]["enabled"][1]["default"] is True
    assert ui["optional"]["force_reupload"][1]["default"] is False

    cp = BulkitCreatePost.INPUT_TYPES()
    assert cp["required"]["intent"][0] == ["draft", "schedule", "now"]
    assert cp["required"]["intent"][1]["default"] == "draft"
    assert cp["required"]["content"][1]["multiline"] is True
    assert cp["optional"]["platform_options_json"][1]["multiline"] is True
    assert cp["optional"]["image_format"][0] == ["PNG", "JPEG", "WEBP"]

    gs = BulkitGetPostStatus.INPUT_TYPES()["required"]
    t, p = gs["timeout_seconds"][1], gs["poll_interval_seconds"][1]
    assert (t["default"], t["min"], t["max"]) == (60, 5, 600)
    assert (p["default"], p["min"], p["max"]) == (3.0, 1.0, 30.0)
    assert gs["wait_until_terminal"][1]["default"] is False


# --- Client config & errors -----------------------------------------------------


def test_client_config_repr_masks_key() -> None:
    config = BulkitClientConfig(api_key=LIVE_KEY, source="explicit")
    for text in (repr(config), str(config), f"{config}", repr([config])):
        assert LIVE_KEY not in text
        assert "bk_live_...9876" in text


def test_client_node_resolves_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BULKIT_API_KEY", TEST_KEY)
    (config,) = BulkitClient().build()
    assert config.source == "env"
    assert config.is_test_mode


def test_client_node_explicit_key_warns_without_leaking(
    caplog: pytest.LogCaptureFixture,
) -> None:
    (config,) = BulkitClient().build(api_key=LIVE_KEY, base_url="https://x.example")
    assert config.source == "explicit"
    assert config.base_url == "https://x.example"
    assert "workflow" in caplog.text
    assert LIVE_KEY not in caplog.text


def test_client_node_without_credentials() -> None:
    with pytest.raises(ValueError, match="No Bulkit API key"):
        BulkitClient().build()


def test_build_client_returns_sdk_client() -> None:
    client = build_client(BulkitClientConfig(api_key=TEST_KEY, base_url="https://b.example"))
    assert isinstance(client, bulkit.Bulkit)
    assert client.base_url == "https://b.example"
    assert client.is_test_mode
    assert TEST_KEY not in repr(client)


def test_derive_idempotency_key_is_stable_and_short() -> None:
    a = derive_idempotency_key("comfy-post", {"b": 1, "a": [1, 2]})
    b = derive_idempotency_key("comfy-post", {"a": [1, 2], "b": 1})
    c = derive_idempotency_key("comfy-post", {"a": [1, 2], "b": 2})
    assert a == b != c
    assert a.startswith("comfy-post-")
    long_prefix = derive_idempotency_key("x" * 500 + " ünïcode!", {"data": "y" * 10_000})
    assert len(long_prefix) < 200
    assert all(ch.isalnum() or ch in "-_" for ch in long_prefix)
    assert derive_idempotency_key("", None).startswith("bulkit-")


def _api_error(status: int, body: dict[str, Any], headers: dict[str, str] | None = None) -> Any:
    response = httpx.Response(status, json=body, headers=headers or {})
    return bulkit.APIError.from_response(response, body)


def test_format_unprocessable_entity_includes_fields_and_request_id() -> None:
    exc = _api_error(
        422,
        {
            "error": {
                "code": "option_required",
                "message": "Missing option",
                "field": "channels[0].options",
                "details": [{"field": "channels[0].options.privacy", "message": "Required"}],
                "requestId": "req_123",
            }
        },
    )
    assert isinstance(exc, bulkit.UnprocessableEntityError)
    text = format_bulkit_error(exc)
    assert "422 [option_required]: Missing option" in text
    assert "channels[0].options.privacy: Required" in text
    assert "Field: channels[0].options" in text
    assert "Request ID: req_123" in text


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        (401, "API key"),
        (402, "allowance"),
        (400, "invalid"),
        (409, "Conflict"),
        (413, "10 MB"),
        (503, "temporary"),
    ],
)
def test_format_status_hints(status: int, expected: str) -> None:
    exc = _api_error(status, {"error": {"code": "x", "message": "m"}}, {"x-request-id": "r9"})
    text = format_bulkit_error(exc)
    assert expected in text
    assert "Request ID: r9" in text


def test_format_rate_limit_includes_retry_after() -> None:
    exc = _api_error(
        429, {"error": {"code": "rate_limited", "message": "slow"}}, {"retry-after": "7"}
    )
    assert "Retry after: 7s" in format_bulkit_error(exc)


def test_format_connection_and_other_errors() -> None:
    assert "timed out" in format_bulkit_error(bulkit.APIConnectionTimeoutError())
    assert "Could not reach" in format_bulkit_error(bulkit.APIConnectionError())
    assert format_bulkit_error(ValueError("plain")) == "plain"
    assert format_bulkit_error(KeyError("k")).startswith("KeyError")


def test_sdk_errors_surface_as_runtime_errors(fake_sdk: FakeBulkit) -> None:
    def fail() -> Any:
        raise _api_error(401, {"error": {"code": "unauthorized", "message": "bad key"}})

    fake_sdk.channels.list = fail  # type: ignore[method-assign]
    with pytest.raises(RuntimeError, match="rejected the API key"):
        BulkitListChannels().list_channels()


# --- List channels ----------------------------------------------------------------


def test_list_channels_filters(fake_sdk: FakeBulkit) -> None:
    fake_sdk.channels.items = [
        make_channel("ch_x", "x"),
        make_channel("ch_ig", "instagram"),
        make_channel("ch_ig2", "instagram", needsReconnect=True),
        make_channel("ch_ig3", "instagram", revokedAt="2026-01-02T00:00:00Z"),
    ]
    ids, channels_json = BulkitListChannels().list_channels("instagram", True)
    assert ids == "ch_ig"
    assert json.loads(channels_json)[0]["platform"] == "instagram"

    ids, _ = BulkitListChannels().list_channels("all", False)
    assert ids == "ch_x,ch_ig,ch_ig2,ch_ig3"


# --- Upload image -----------------------------------------------------------------


def _images(n: int = 2) -> np.ndarray:
    return np.random.default_rng(1).random((n, 8, 8, 3), dtype=np.float32)


def test_upload_image_uploads_each_frame(fake_sdk: FakeBulkit) -> None:
    images = _images(2)
    media_ids, media_json, passthrough = BulkitUploadImage().upload(
        images, "JPEG", 80, "shot", True, alt_text="  A cat  "
    )
    assert passthrough is images
    assert [m["id"] for m in media_ids] == ["med_1", "med_2"]
    assert all(m["alt_text"] == "A cat" for m in media_ids)
    assert all(m["mime_type"] == "image/jpeg" for m in media_ids)
    assert json.loads(media_json) == media_ids
    keys = [c["idempotency_key"] for c in fake_sdk.media.upload_calls]
    assert all(k.startswith("comfy-img-") for k in keys) and keys[0] != keys[1]


def test_upload_image_carousel_chaining(fake_sdk: FakeBulkit) -> None:
    first, _, _ = BulkitUploadImage().upload(_images(1), "PNG", 92, "a", True, alt_text="one")
    second, _, _ = BulkitUploadImage().upload(
        _images(2), "PNG", 92, "b", True, existing_media_ids=first
    )
    assert [m["id"] for m in second] == ["med_1", "med_2", "med_3"]
    assert second[0]["alt_text"] == "one"
    assert second[1]["alt_text"] is None


def test_upload_image_disabled_is_noop(no_network: None) -> None:
    existing = [{"id": "med_9", "alt_text": None, "file_name": "", "mime_type": ""}]
    images = _images(1)
    out, out_json, passthrough = BulkitUploadImage().upload(
        images, "PNG", 92, "x", False, existing_media_ids=existing
    )
    assert out == existing
    assert json.loads(out_json) == existing
    assert passthrough is images


def test_upload_image_force_reupload_skips_idempotency(fake_sdk: FakeBulkit) -> None:
    BulkitUploadImage().upload(_images(1), "PNG", 92, "x", True, force_reupload=True)
    assert fake_sdk.media.upload_calls[0]["idempotency_key"] is bulkit.NOT_GIVEN


def test_upload_image_is_changed() -> None:
    images = _images(1)
    a = BulkitUploadImage.IS_CHANGED(images=images, format="PNG", quality=92)
    assert a == BulkitUploadImage.IS_CHANGED(images=images.copy(), format="PNG", quality=92)
    assert a != BulkitUploadImage.IS_CHANGED(images=images, format="WEBP", quality=92)
    assert a != BulkitUploadImage.IS_CHANGED(images=_images(2), format="PNG", quality=92)
    # Linked inputs may be absent when ComfyUI evaluates IS_CHANGED.
    no_images = BulkitUploadImage.IS_CHANGED(format="PNG", quality=92)
    assert no_images == BulkitUploadImage.IS_CHANGED(format="PNG", quality=92, client=None)
    forced = BulkitUploadImage.IS_CHANGED(images=images, force_reupload=True)
    assert isinstance(forced, float) and math.isnan(forced)


# --- Upload video -----------------------------------------------------------------


def test_upload_video_from_vhs(fake_sdk: FakeBulkit, tmp_path: Path) -> None:
    clip = tmp_path / "clip.mp4"
    clip.write_bytes(b"video")
    preview = tmp_path / "clip.png"
    preview.write_bytes(b"png")
    existing = [
        {"id": "med_img", "alt_text": "cover", "file_name": "a.png", "mime_type": "image/png"}
    ]
    media_ids, _ = BulkitUploadVideo().upload(
        True,
        vhs_filenames=(True, [str(preview), str(clip)]),
        alt_text="Reel",
        existing_media_ids=existing,
    )
    assert [m["id"] for m in media_ids] == ["med_img", "med_1"]
    assert media_ids[1]["alt_text"] == "Reel"
    call = fake_sdk.media.upload_calls[0]
    assert call["file"] == clip
    assert call["idempotency_key"].startswith("comfy-vid-")


def test_upload_video_requires_a_source(fake_sdk: FakeBulkit) -> None:
    with pytest.raises(ValueError, match="No video provided"):
        BulkitUploadVideo().upload(True)


def test_upload_video_disabled(no_network: None) -> None:
    assert BulkitUploadVideo().upload(False, file_path="/nope.mp4") == ([], "[]")


def test_upload_video_is_changed(tmp_path: Path) -> None:
    clip = tmp_path / "c.mp4"
    clip.write_bytes(b"one")
    first = BulkitUploadVideo.IS_CHANGED(file_path=str(clip))
    assert first == BulkitUploadVideo.IS_CHANGED(file_path=str(clip))
    clip.write_bytes(b"two")
    assert first != BulkitUploadVideo.IS_CHANGED(file_path=str(clip))
    forced = BulkitUploadVideo.IS_CHANGED(file_path=str(clip), force_reupload=True)
    assert isinstance(forced, float) and math.isnan(forced)


# --- Create post ------------------------------------------------------------------


def test_create_post_disabled_makes_no_calls(no_network: None) -> None:
    out = BulkitCreatePost().create_post("ch_1", "hello", "now", False, images=_images(1))
    assert out["result"] == ("", "skipped", '{"skipped": true}')
    assert out["ui"]["bulkit_post"] == [{"skipped": True}]


def test_create_post_defaults_to_draft(fake_sdk: FakeBulkit) -> None:
    import inspect

    assert inspect.signature(BulkitCreatePost.create_post).parameters["intent"].default == "draft"
    BulkitCreatePost().create_post("ch_1", "hi")
    assert fake_sdk.posts.create_calls[0]["intent"] == "draft"


def test_create_post_draft_payload(fake_sdk: FakeBulkit) -> None:
    media = [
        {"id": "med_a", "alt_text": "Alt A", "file_name": "a.png", "mime_type": "image/png"},
        {"id": "med_b", "alt_text": None, "file_name": "b.png", "mime_type": "image/png"},
    ]
    out = BulkitCreatePost().create_post(
        "ch_1, ch_2\nch_1\n",
        "Hello world",
        media_ids=media,
        title=" My title ",
        tag_ids="tag_1,tag_2",
        platform_options_json='{"privacy": "public", "notify": true, "tags": ["a", 1]}',
    )
    call = fake_sdk.posts.create_calls[0]
    assert call["intent"] == "draft"
    assert call["scheduled_at"] is bulkit.NOT_GIVEN
    assert call["tag_ids"] == ["tag_1", "tag_2"]
    assert [c["channel_id"] for c in call["channels"]] == ["ch_1", "ch_2"]
    channel = call["channels"][0]
    assert channel["title"] == "My title"
    assert "post_type" not in channel
    assert channel["options"] == {"privacy": "public", "notify": "true", "tags": ["a", "1"]}
    assert channel["blocks"] == [
        {
            "content": "Hello world",
            "media_ids": ["med_a", "med_b"],
            "media_alt_text": {"med_a": "Alt A"},
        }
    ]
    assert call["idempotency_key"].startswith("comfy-post-")
    post_id, status, response_json = out["result"]
    assert (post_id, status) == ("post_1", "draft")
    assert json.loads(response_json)["id"] == "post_1"
    summary = out["ui"]["bulkit_post"][0]
    assert summary["is_test_mode"] is True
    assert summary["warnings"][0].startswith("TEST MODE")


def test_create_post_idempotency_key_deterministic_and_explicit(fake_sdk: FakeBulkit) -> None:
    node = BulkitCreatePost()
    node.create_post("ch_1", "same")
    node.create_post("ch_1", "same")
    node.create_post("ch_1", "different")
    node.create_post("ch_1", "same", idempotency_key="  my-key  ")
    keys = [c["idempotency_key"] for c in fake_sdk.posts.create_calls]
    assert keys[0] == keys[1] != keys[2]
    assert keys[3] == "my-key"


def test_create_post_per_channel_options(fake_sdk: FakeBulkit) -> None:
    BulkitCreatePost().create_post(
        "ch_1,ch_2",
        "hi",
        platform_options_json='{"ch_2": {"privacy": "private"}}',
    )
    channels = fake_sdk.posts.create_calls[0]["channels"]
    assert "options" not in channels[0]
    assert channels[1]["options"] == {"privacy": "private"}


@pytest.mark.parametrize(
    ("options", "match"),
    [("{bad", "not valid JSON"), ("[1]", "JSON object"), ('{"a": {"b": 1}}', "string")],
)
def test_create_post_bad_options(no_network: None, options: str, match: str) -> None:
    with pytest.raises(ValueError, match=match):
        BulkitCreatePost().create_post("ch_1", "hi", platform_options_json=options)


@pytest.mark.parametrize(
    ("value", "match"),
    [
        ("", "scheduled_at is empty"),
        ("tomorrow", "not a valid ISO 8601"),
        ("2026-12-31T09:00:00", "no timezone"),
    ],
)
def test_create_post_schedule_validation(no_network: None, value: str, match: str) -> None:
    with pytest.raises(ValueError, match=match):
        BulkitCreatePost().create_post("ch_1", "hi", "schedule", scheduled_at=value)


def test_create_post_schedule_sends_time(fake_sdk: FakeBulkit) -> None:
    BulkitCreatePost().create_post("ch_1", "hi", "schedule", scheduled_at="2026-12-31T09:00:00Z")
    call = fake_sdk.posts.create_calls[0]
    assert call["intent"] == "schedule"
    assert call["scheduled_at"] == "2026-12-31T09:00:00Z"


def test_create_post_ignores_schedule_for_draft(fake_sdk: FakeBulkit) -> None:
    BulkitCreatePost().create_post("ch_1", "hi", "draft", scheduled_at="garbage")
    assert fake_sdk.posts.create_calls[0]["scheduled_at"] is bulkit.NOT_GIVEN


@pytest.mark.parametrize(
    ("channels", "content", "match"),
    [("", "hi", "channel_ids is empty"), ("ch_1", "  ", "no content and no media")],
)
def test_create_post_local_validation(
    no_network: None, channels: str, content: str, match: str
) -> None:
    with pytest.raises(ValueError, match=match):
        BulkitCreatePost().create_post(channels, content)


def test_create_post_invalid_intent(no_network: None) -> None:
    with pytest.raises(ValueError, match="intent"):
        BulkitCreatePost().create_post("ch_1", "hi", "publish")


def test_create_post_uploads_direct_media_in_order(fake_sdk: FakeBulkit, tmp_path: Path) -> None:
    clip = tmp_path / "v.mp4"
    clip.write_bytes(b"vid")
    existing = [{"id": "med_0", "alt_text": None, "file_name": "", "mime_type": ""}]
    BulkitCreatePost().create_post(
        "ch_1",
        "",
        media_ids=existing,
        images=_images(2),
        vhs_filenames=(True, [str(clip)]),
        image_format="WEBP",
    )
    block = fake_sdk.posts.create_calls[0]["channels"][0]["blocks"][0]
    assert "content" not in block
    assert block["media_ids"] == ["med_0", "med_1", "med_2", "med_3"]
    mimes = [c["mime_type"] for c in fake_sdk.media.upload_calls]
    assert mimes == ["image/webp", "image/webp", "video/mp4"]


def test_create_post_surfaces_partial_failures(fake_sdk: FakeBulkit) -> None:
    fake_sdk.posts.create_result = make_post(
        status="scheduled",
        channels=[
            {
                "channelId": "ch_1",
                "platform": "x",
                "status": "scheduled",
                "error": None,
                "publishedAt": None,
                "remoteUrl": None,
                "blocks": [],
            },
            {
                "channelId": "ch_2",
                "platform": "tiktok",
                "status": "failed",
                "error": "Video too short",
                "publishedAt": None,
                "remoteUrl": None,
                "blocks": [],
            },
        ],
    )
    out = BulkitCreatePost().create_post(
        "ch_1,ch_2", "hi", "schedule", scheduled_at="2026-12-31T09:00:00+01:00"
    )
    summary = out["ui"]["bulkit_post"][0]
    assert summary["channels"][1]["error"] == "Video too short"
    assert "tiktok: Video too short" in summary["warnings"]
    response = json.loads(out["result"][2])
    assert response["channels"][1]["status"] == "failed"


def test_create_post_real_sdk_http_payload(monkeypatch: pytest.MonkeyPatch) -> None:
    """End to end through the real SDK, with HTTP mocked by respx."""
    monkeypatch.setenv("BULKIT_API_KEY", LIVE_KEY)
    body = {
        "id": "post_http",
        "status": "draft",
        "scheduledAt": None,
        "publishedAt": None,
        "channels": [],
        "tags": [],
        "createdAt": "2026-01-01T00:00:00Z",
        "updatedAt": "2026-01-01T00:00:00Z",
    }
    with respx.mock(assert_all_called=True) as router:
        route = router.post("https://api.bulkit.io/public/v1/posts").respond(201, json=body)
        out = BulkitCreatePost().create_post(
            "ch_1",
            "Hi",
            media_ids=[{"id": "m1", "alt_text": "alt", "file_name": "", "mime_type": ""}],
            idempotency_key="explicit-key",
        )
    request = route.calls.last.request
    assert request.headers["Idempotency-Key"] == "explicit-key"
    assert request.headers["Authorization"] == f"Bearer {LIVE_KEY}"
    sent = json.loads(request.content)
    assert sent == {
        "intent": "draft",
        "channels": [
            {
                "channelId": "ch_1",
                "blocks": [{"content": "Hi", "mediaIds": ["m1"], "mediaAltText": {"m1": "alt"}}],
            }
        ],
    }
    assert out["result"][0] == "post_http"
    assert LIVE_KEY not in json.dumps(out)


# --- Get post status --------------------------------------------------------------


def _status_post(status: str, remote: str | None = None) -> Any:
    return make_post(
        status=status,
        channels=[
            {
                "channelId": "ch_1",
                "platform": "x",
                "status": status,
                "error": None,
                "publishedAt": None,
                "remoteUrl": remote,
                "blocks": [
                    {"content": "hi", "media": [], "mediaUserTags": {}, "remoteUrl": remote}
                ],
            }
        ],
    )


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps: list[float] = []

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> FakeClock:
    fake = FakeClock()
    monkeypatch.setattr(nodes, "_monotonic", fake.monotonic)
    monkeypatch.setattr(nodes, "_sleep", fake.sleep)
    return fake


def test_get_status_single_fetch(fake_sdk: FakeBulkit, clock: FakeClock) -> None:
    fake_sdk.posts.retrieve_results = [_status_post("publishing")]
    out = BulkitGetPostStatus().get_status(" post_1 ")
    assert out["result"][0] == "publishing"
    assert fake_sdk.posts.retrieve_calls == ["post_1"]
    assert clock.sleeps == []
    assert out["ui"]["bulkit_status"][0]["timed_out"] is False


def test_get_status_polls_until_terminal(fake_sdk: FakeBulkit, clock: FakeClock) -> None:
    fake_sdk.posts.retrieve_results = [
        _status_post("publishing"),
        _status_post("publishing"),
        _status_post("published", "https://x.com/p/1"),
    ]
    out = BulkitGetPostStatus().get_status("post_1", True, 60, 3.0)
    status, urls_json, response_json = out["result"]
    assert status == "published"
    assert len(fake_sdk.posts.retrieve_calls) == 3
    assert clock.sleeps == [3.0, 3.0]
    urls = json.loads(urls_json)
    assert urls[0]["remote_url"] == "https://x.com/p/1"
    assert urls[0]["block_urls"] == ["https://x.com/p/1"]
    assert json.loads(response_json)["status"] == "published"
    assert out["ui"]["bulkit_status"][0]["polls"] == 3


def test_get_status_times_out(fake_sdk: FakeBulkit, clock: FakeClock) -> None:
    fake_sdk.posts.retrieve_results = [_status_post("publishing")]
    out = BulkitGetPostStatus().get_status("post_1", True, 10, 4.0)
    assert out["result"][0] == "publishing"
    assert clock.sleeps == [4.0, 4.0, 2.0]
    assert out["ui"]["bulkit_status"][0]["timed_out"] is True


@pytest.mark.parametrize("status", ["draft", "scheduled", "failed", "partially_published"])
def test_get_status_terminal_statuses_do_not_poll(
    fake_sdk: FakeBulkit, clock: FakeClock, status: str
) -> None:
    fake_sdk.posts.retrieve_results = [_status_post(status)]
    BulkitGetPostStatus().get_status("post_1", True)
    assert clock.sleeps == []


def test_get_status_empty_id(no_network: None) -> None:
    with pytest.raises(ValueError, match="post_id is empty"):
        BulkitGetPostStatus().get_status("  ")


def test_get_status_always_changes() -> None:
    assert math.isnan(BulkitGetPostStatus.IS_CHANGED(post_id="x"))


# --- Package entry point ----------------------------------------------------------


def _load_root_package() -> Any:
    spec = importlib.util.spec_from_file_location(
        "comfyui_bulkit_under_test", ROOT / "__init__.py", submodule_search_locations=[str(ROOT)]
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    try:
        spec.loader.exec_module(module)
    finally:
        sys.modules.pop(spec.name, None)
    return module


def test_root_package_exports() -> None:
    module = _load_root_package()
    assert module.WEB_DIRECTORY == "./web/js"
    assert set(module.NODE_CLASS_MAPPINGS) == set(EXPECTED)
    assert module.NODE_DISPLAY_NAME_MAPPINGS == NODE_DISPLAY_NAME_MAPPINGS
    assert set(module.__all__) == {
        "NODE_CLASS_MAPPINGS",
        "NODE_DISPLAY_NAME_MAPPINGS",
        "WEB_DIRECTORY",
    }


def test_root_package_survives_route_registration_failure(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    import importlib as importlib_module

    real_import = importlib_module.import_module

    class BrokenRoutes:
        @staticmethod
        def register_routes() -> bool:
            raise RuntimeError("PromptServer not ready")

    def fake_import(name: str, package: str | None = None) -> Any:
        if name.endswith("server_routes"):
            return BrokenRoutes
        return real_import(name, package)

    monkeypatch.setattr(importlib_module, "import_module", fake_import)
    module = _load_root_package()
    assert len(module.NODE_CLASS_MAPPINGS) == 6
    assert "could not register" in caplog.text


def test_fresh_process_import_smoke() -> None:
    code = (
        "import importlib.util, sys, pathlib\n"
        f"root = pathlib.Path({str(ROOT)!r})\n"
        "spec = importlib.util.spec_from_file_location('comfyui_bulkit', root / '__init__.py',"
        " submodule_search_locations=[str(root)])\n"
        "m = importlib.util.module_from_spec(spec); sys.modules['comfyui_bulkit'] = m\n"
        "spec.loader.exec_module(m)\n"
        "assert 'torch' not in sys.modules\n"
        "print(len(m.NODE_CLASS_MAPPINGS), m.WEB_DIRECTORY)\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=True, cwd="/"
    )
    assert result.stdout.strip() == "6 ./web/js"
