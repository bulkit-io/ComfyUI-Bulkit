"""ComfyUI V1 node classes for Bulkit.

The node classes stay thin: credential resolution lives in :mod:`bulkit_comfy.auth` and
:mod:`bulkit_comfy.client`, and tensor / video handling in :mod:`bulkit_comfy.media`.
"""

from __future__ import annotations

import contextlib
import importlib
import json
import logging
import re
import time
from collections.abc import Iterator, Sequence
from datetime import datetime
from typing import TYPE_CHECKING, Any, cast

from .client import (
    BulkitClientConfig,
    build_client,
    derive_idempotency_key,
    format_bulkit_error,
    resolve_client_config,
)
from .media import (
    IMAGE_FORMATS,
    encode_images,
    extract_vhs_path,
    file_sha256,
    hash_images,
    media_entry,
    resolve_video_file,
    upload_bytes,
    upload_file,
)

if TYPE_CHECKING:
    from bulkit import Bulkit, Post

__all__ = [
    "NODE_CLASS_MAPPINGS",
    "NODE_DISPLAY_NAME_MAPPINGS",
    "NON_TERMINAL_STATUSES",
    "PLATFORM_IDS",
    "BulkitClient",
    "BulkitCreatePost",
    "BulkitGetPostStatus",
    "BulkitListChannels",
    "BulkitUploadImage",
    "BulkitUploadVideo",
]

logger = logging.getLogger(__name__)

CATEGORY = "Bulkit"
PLATFORM_IDS = (
    "x",
    "linkedin",
    "linkedin_page",
    "instagram",
    "facebook",
    "threads",
    "tiktok",
    "youtube",
    "vimeo",
    "pinterest",
    "bluesky",
    "reddit",
)
INTENTS = ("draft", "schedule", "now")
NON_TERMINAL_STATUSES = frozenset({"publishing", "queued", "pending"})
DEFAULT_IMAGE_QUALITY = 92

_LIST_SPLIT = re.compile(r"[,\n\r;]+")

# Indirection so tests can fake time without patching the global ``time`` module.
_sleep = time.sleep
_monotonic = time.monotonic


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------


@contextlib.contextmanager
def _bulkit_errors() -> Iterator[None]:
    """Re-raise SDK errors as ``RuntimeError`` with an actionable, key-free message."""
    from bulkit import BulkitError

    try:
        yield
    except BulkitError as exc:
        raise RuntimeError(format_bulkit_error(exc)) from exc


def _connect(client: BulkitClientConfig | None) -> tuple[Bulkit, BulkitClientConfig]:
    config = resolve_client_config(client)
    return build_client(config), config


def _split_list(value: str | None) -> list[str]:
    """Split comma / newline / semicolon separated IDs, dropping blanks and duplicates."""
    seen: dict[str, None] = {}
    for part in _LIST_SPLIT.split(value or ""):
        item = part.strip()
        if item:
            seen.setdefault(item, None)
    return list(seen)


def _coerce_media_ids(value: Any) -> list[dict[str, Any]]:
    """Normalise a ``BULKIT_MEDIA_IDS`` value (or a CSV / JSON string of IDs) to entries."""
    if value is None:
        return []
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return []
        if text.startswith("["):
            try:
                value = json.loads(text)
            except json.JSONDecodeError as exc:
                raise ValueError(f"media_ids is not valid JSON: {exc.msg}") from None
        else:
            value = _split_list(text)
    if isinstance(value, dict):
        value = [value]
    if not isinstance(value, list | tuple):
        raise ValueError(f"Unsupported BULKIT_MEDIA_IDS value of type {type(value).__name__}.")
    entries: list[dict[str, Any]] = []
    for raw in cast("Sequence[Any]", value):
        if isinstance(raw, str) and raw.strip():
            entries.append({"id": raw.strip(), "alt_text": None, "file_name": "", "mime_type": ""})
        elif isinstance(raw, dict):
            item = cast("dict[str, Any]", raw)
            media_id = item.get("id")
            if not isinstance(media_id, str) or not media_id.strip():
                raise ValueError("Every BULKIT_MEDIA_IDS entry needs a non-empty 'id'.")
            alt = item.get("alt_text")
            entries.append(
                {
                    "id": media_id.strip(),
                    "alt_text": (alt.strip() or None) if isinstance(alt, str) else None,
                    "file_name": str(item.get("file_name") or ""),
                    "mime_type": str(item.get("mime_type") or ""),
                }
            )
    return entries


def _check_interrupted() -> None:
    """Honour ComfyUI's Cancel button during long waits (no-op outside ComfyUI)."""
    try:
        model_management = importlib.import_module("comfy.model_management")
    except ImportError:
        return
    check = getattr(model_management, "throw_exception_if_processing_interrupted", None)
    if callable(check):
        check()


def _upload_image_batch(
    sdk: Bulkit,
    images: Any,
    *,
    fmt: str,
    quality: int,
    filename_prefix: str,
    alt_text: str | None,
    force_reupload: bool,
) -> list[dict[str, Any]]:
    encoded = encode_images(images, fmt, quality, filename_prefix)
    entries: list[dict[str, Any]] = []
    for image in encoded:
        key = (
            None
            if force_reupload
            else derive_idempotency_key(
                "comfy-img",
                {"sha256": image.sha256, "file_name": image.file_name, "mime": image.mime_type},
            )
        )
        with _bulkit_errors():
            item = upload_bytes(sdk, image, idempotency_key=key)
        entries.append(media_entry(item, alt_text))
    return entries


def _upload_video_source(
    sdk: Bulkit,
    *,
    video: Any = None,
    vhs_filenames: Any = None,
    file_path: str | None = None,
    alt_text: str | None,
    force_reupload: bool,
) -> dict[str, Any]:
    with resolve_video_file(video=video, vhs_filenames=vhs_filenames, file_path=file_path) as path:
        key = None
        if not force_reupload:
            key = derive_idempotency_key(
                "comfy-vid",
                {"sha256": file_sha256(path), "name": path.name, "size": path.stat().st_size},
            )
        with _bulkit_errors():
            item = upload_file(sdk, path, idempotency_key=key)
    return media_entry(item, alt_text)


def _hash_file_or_none(path_value: Any) -> str | None:
    try:
        if path_value is None:
            return None
        path = extract_vhs_path(path_value)
        return file_sha256(path)
    except (OSError, ValueError):
        return None


def _post_channel_summaries(post: Post) -> list[dict[str, Any]]:
    return [
        {
            "channel_id": channel.channel_id,
            "platform": channel.platform,
            "status": channel.status,
            "error": channel.error,
            "remote_url": channel.remote_url,
            "published_at": channel.published_at,
        }
        for channel in post.channels
    ]


def _parse_platform_options(
    raw: str | None, channel_ids: Sequence[str]
) -> dict[str, dict[str, str | list[str]]]:
    """Parse ``platform_options_json`` into per-channel ``options`` maps.

    Accepts either one flat object applied to every channel (``{"privacy": "public"}``)
    or an object keyed by channel ID (``{"ch_1": {"privacy": "public"}}``).
    """
    text = (raw or "").strip()
    if not text:
        return {}
    try:
        data: Any = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError(
            f"platform_options_json is not valid JSON ({exc.msg} at line {exc.lineno}, "
            f'column {exc.colno}). Example: {{"privacy": "public"}}'
        ) from None
    if not isinstance(data, dict):
        raise ValueError('platform_options_json must be a JSON object, e.g. {"key": "value"}.')
    options = cast("dict[str, Any]", data)
    if not options:
        return {}

    per_channel = all(key in channel_ids for key in options) and all(
        isinstance(v, dict) for v in options.values()
    )
    if per_channel:
        return {
            cid: _coerce_option_map(cast("dict[str, Any]", value), cid)
            for cid, value in options.items()
        }
    flat = _coerce_option_map(options, None)
    return {cid: dict(flat) for cid in channel_ids}


def _coerce_option_value(value: Any, where: str) -> str | list[str]:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, str | int | float):
        return str(value)
    if isinstance(value, list | tuple):
        items = cast("Sequence[Any]", value)
        if all(isinstance(v, str | int | float) and not isinstance(v, bool) for v in items):
            return [str(v) for v in items]
    raise ValueError(
        f"platform_options_json {where} must be a string or a list of strings; "
        f"got {type(value).__name__}."
    )


def _coerce_option_map(data: dict[str, Any], channel_id: str | None) -> dict[str, str | list[str]]:
    result: dict[str, str | list[str]] = {}
    for key, value in data.items():
        if value is None:
            continue
        where = f"option {key!r}" + (f" for channel {channel_id}" if channel_id else "")
        result[str(key)] = _coerce_option_value(value, where)
    return result


def _validate_scheduled_at(value: str) -> str:
    text = value.strip()
    if not text:
        raise ValueError(
            "intent is 'schedule' but scheduled_at is empty. Set an ISO 8601 time with a "
            "timezone, e.g. 2026-12-31T09:00:00Z or 2026-12-31T10:00:00+01:00."
        )
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00").replace("z", "+00:00"))
    except ValueError:
        raise ValueError(
            f"scheduled_at {text!r} is not a valid ISO 8601 datetime. Use e.g. "
            "2026-12-31T09:00:00Z."
        ) from None
    if parsed.tzinfo is None:
        raise ValueError(
            f"scheduled_at {text!r} has no timezone, which makes the publish time ambiguous. "
            "Append Z for UTC or an offset like +01:00."
        )
    return text


def _dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)


# ---------------------------------------------------------------------------
# Nodes
# ---------------------------------------------------------------------------


class BulkitClient:
    """Resolve Bulkit credentials once and share them with other Bulkit nodes."""

    CATEGORY = CATEGORY
    DESCRIPTION = (
        "Optional: provides Bulkit credentials to other Bulkit nodes. Leave api_key empty to "
        "use the key saved in ComfyUI Settings > Bulkit or the BULKIT_API_KEY env variable."
    )
    RETURN_TYPES = ("BULKIT_CLIENT",)
    RETURN_NAMES = ("client",)
    FUNCTION = "build"

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {
            "required": {},
            "optional": {
                "api_key": (
                    "STRING",
                    {
                        "default": "",
                        "tooltip": (
                            "Leave EMPTY. Anything typed here is saved inside the workflow "
                            "and PNG metadata, so it leaks when you share images. Save your "
                            "key in ComfyUI Settings > Bulkit or set BULKIT_API_KEY instead."
                        ),
                    },
                ),
                "base_url": (
                    "STRING",
                    {
                        "default": "",
                        "tooltip": "Optional custom API base URL. Leave empty for bulkit.io.",
                    },
                ),
            },
        }

    def build(self, api_key: str = "", base_url: str = "") -> tuple[BulkitClientConfig]:
        config = resolve_client_config(api_key=api_key or None, base_url=base_url or None)
        if config.source == "explicit":
            logger.warning(
                "Bulkit: using an API key typed into a node widget (%s). It is stored in the "
                "workflow; prefer ComfyUI Settings > Bulkit.",
                config.masked_key,
            )
        return (config,)


class BulkitListChannels:
    """List the workspace's connected social accounts."""

    CATEGORY = CATEGORY
    DESCRIPTION = "Lists connected Bulkit channels and outputs their IDs for Bulkit Create Post."
    RETURN_TYPES = ("STRING", "STRING")
    RETURN_NAMES = ("channel_ids", "channels_json")
    FUNCTION = "list_channels"

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {
            "required": {
                "platform_filter": (
                    ["all", *PLATFORM_IDS],
                    {"default": "all", "tooltip": "Only output channels on this platform."},
                ),
                "exclude_needs_reconnect": (
                    "BOOLEAN",
                    {
                        "default": True,
                        "tooltip": "Skip channels that must be reconnected in Bulkit first.",
                    },
                ),
            },
            "optional": {
                "client": ("BULKIT_CLIENT", {"tooltip": "Optional Bulkit Client node."}),
            },
        }

    def list_channels(
        self,
        platform_filter: str = "all",
        exclude_needs_reconnect: bool = True,
        client: BulkitClientConfig | None = None,
    ) -> tuple[str, str]:
        sdk, _ = _connect(client)
        with _bulkit_errors():
            channels = sdk.channels.list()
        selected: list[dict[str, Any]] = []
        for channel in channels:
            if platform_filter and platform_filter != "all" and channel.platform != platform_filter:
                continue
            if exclude_needs_reconnect and (channel.needs_reconnect or channel.revoked_at):
                continue
            selected.append(
                {
                    "id": channel.id,
                    "platform": channel.platform,
                    "name": channel.name,
                    "username": channel.username,
                    "needs_reconnect": channel.needs_reconnect,
                }
            )
        ids = ",".join(entry["id"] for entry in selected)
        return (ids, _dumps(selected))


class BulkitUploadImage:
    """Encode a ComfyUI IMAGE batch and upload each frame to the Bulkit media library."""

    CATEGORY = CATEGORY
    DESCRIPTION = (
        "Uploads every image in the batch to Bulkit and outputs their media IDs. Chain "
        "several of these through existing_media_ids to build a carousel."
    )
    RETURN_TYPES = ("BULKIT_MEDIA_IDS", "STRING", "IMAGE")
    RETURN_NAMES = ("media_ids", "media_ids_json", "images")
    FUNCTION = "upload"

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {
            "required": {
                "images": ("IMAGE", {"tooltip": "Images to upload (every frame of the batch)."}),
                "format": (
                    list(IMAGE_FORMATS),
                    {
                        "default": "PNG",
                        "tooltip": "PNG is lossless but large; JPEG/WEBP stay under 10 MB.",
                    },
                ),
                "quality": (
                    "INT",
                    {
                        "default": DEFAULT_IMAGE_QUALITY,
                        "min": 1,
                        "max": 100,
                        "step": 1,
                        "tooltip": "JPEG/WEBP quality (ignored for PNG).",
                    },
                ),
                "filename_prefix": (
                    "STRING",
                    {"default": "comfyui", "tooltip": "Prefix for uploaded file names."},
                ),
                "enabled": (
                    "BOOLEAN",
                    {
                        "default": True,
                        "tooltip": "When off, nothing uploads; existing_media_ids pass through.",
                    },
                ),
            },
            "optional": {
                "client": ("BULKIT_CLIENT", {"tooltip": "Optional Bulkit Client node."}),
                "alt_text": (
                    "STRING",
                    {
                        "default": "",
                        "multiline": True,
                        "tooltip": "Accessibility description applied to these images.",
                    },
                ),
                "existing_media_ids": (
                    "BULKIT_MEDIA_IDS",
                    {"tooltip": "Media from earlier upload nodes; new uploads are appended."},
                ),
                "force_reupload": (
                    "BOOLEAN",
                    {
                        "default": False,
                        "tooltip": "Upload again on every run even if the images are unchanged.",
                    },
                ),
            },
        }

    @classmethod
    def IS_CHANGED(
        cls,
        images: Any = None,
        format: str = "PNG",  # noqa: A002 - ComfyUI input name
        quality: int = DEFAULT_IMAGE_QUALITY,
        filename_prefix: str = "comfyui",
        enabled: bool = True,
        alt_text: str = "",
        force_reupload: bool = False,
        **_: Any,
    ) -> str | float:
        if force_reupload:
            return float("nan")
        options = (format, quality, filename_prefix, enabled, alt_text)
        if images is None:
            # Linked inputs may be unavailable here; upstream changes already invalidate us.
            return derive_idempotency_key("is-changed", options)
        return hash_images(images, *options)

    def upload(
        self,
        images: Any,
        format: str = "PNG",  # noqa: A002 - ComfyUI input name
        quality: int = DEFAULT_IMAGE_QUALITY,
        filename_prefix: str = "comfyui",
        enabled: bool = True,
        client: BulkitClientConfig | None = None,
        alt_text: str = "",
        existing_media_ids: Any = None,
        force_reupload: bool = False,
    ) -> tuple[list[dict[str, Any]], str, Any]:
        existing = _coerce_media_ids(existing_media_ids)
        if not enabled:
            return (existing, _dumps(existing), images)
        sdk, _ = _connect(client)
        uploaded = _upload_image_batch(
            sdk,
            images,
            fmt=format,
            quality=quality,
            filename_prefix=filename_prefix,
            alt_text=alt_text,
            force_reupload=force_reupload,
        )
        combined = existing + uploaded
        return (combined, _dumps(combined), images)


class BulkitUploadVideo:
    """Upload a video from a ComfyUI VIDEO, VideoHelperSuite output or file path."""

    CATEGORY = CATEGORY
    DESCRIPTION = (
        "Uploads one video to Bulkit. Files up to 100 MB upload directly; larger MP4/MOV "
        "files upload in parts automatically."
    )
    RETURN_TYPES = ("BULKIT_MEDIA_IDS", "STRING")
    RETURN_NAMES = ("media_ids", "media_ids_json")
    FUNCTION = "upload"

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {
            "required": {
                "enabled": (
                    "BOOLEAN",
                    {
                        "default": True,
                        "tooltip": "When off, nothing uploads; existing_media_ids pass through.",
                    },
                ),
            },
            "optional": {
                "client": ("BULKIT_CLIENT", {"tooltip": "Optional Bulkit Client node."}),
                "video": ("VIDEO", {"tooltip": "Native ComfyUI VIDEO (e.g. from Load Video)."}),
                "vhs_filenames": (
                    "VHS_FILENAMES",
                    {"tooltip": "Filenames output of VideoHelperSuite's Video Combine."},
                ),
                "file_path": (
                    "STRING",
                    {"default": "", "tooltip": "Absolute path of a video file on this machine."},
                ),
                "alt_text": (
                    "STRING",
                    {
                        "default": "",
                        "multiline": True,
                        "tooltip": "Accessibility description for the video.",
                    },
                ),
                "existing_media_ids": (
                    "BULKIT_MEDIA_IDS",
                    {"tooltip": "Media from earlier upload nodes; the video is appended."},
                ),
                "force_reupload": (
                    "BOOLEAN",
                    {
                        "default": False,
                        "tooltip": "Upload again on every run even if the file is unchanged.",
                    },
                ),
            },
        }

    @classmethod
    def IS_CHANGED(
        cls,
        enabled: bool = True,
        vhs_filenames: Any = None,
        file_path: str = "",
        alt_text: str = "",
        force_reupload: bool = False,
        **_: Any,
    ) -> str | float:
        if force_reupload:
            return float("nan")
        content = _hash_file_or_none(vhs_filenames) or _hash_file_or_none(
            file_path.strip() if file_path and file_path.strip() else None
        )
        return derive_idempotency_key("is-changed", [enabled, file_path, alt_text, content])

    def upload(
        self,
        enabled: bool = True,
        client: BulkitClientConfig | None = None,
        video: Any = None,
        vhs_filenames: Any = None,
        file_path: str = "",
        alt_text: str = "",
        existing_media_ids: Any = None,
        force_reupload: bool = False,
    ) -> tuple[list[dict[str, Any]], str]:
        existing = _coerce_media_ids(existing_media_ids)
        if not enabled:
            return (existing, _dumps(existing))
        sdk, _ = _connect(client)
        entry = _upload_video_source(
            sdk,
            video=video,
            vhs_filenames=vhs_filenames,
            file_path=file_path,
            alt_text=alt_text,
            force_reupload=force_reupload,
        )
        combined = [*existing, entry]
        return (combined, _dumps(combined))


class BulkitCreatePost:
    """Create a Bulkit post (draft by default) on one or more channels."""

    CATEGORY = CATEGORY
    OUTPUT_NODE = True
    DESCRIPTION = (
        "Creates one Bulkit post across the given channels. Defaults to a draft so nothing "
        "goes live until you choose 'schedule' or 'now'."
    )
    RETURN_TYPES = ("STRING", "STRING", "STRING")
    RETURN_NAMES = ("post_id", "status", "response_json")
    FUNCTION = "create_post"

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {
            "required": {
                "channel_ids": (
                    "STRING",
                    {
                        "default": "",
                        "tooltip": "Channel IDs, comma or newline separated (use Pick Channels).",
                    },
                ),
                "content": (
                    "STRING",
                    {"default": "", "multiline": True, "tooltip": "Post text for every channel."},
                ),
                "intent": (
                    list(INTENTS),
                    {
                        "default": "draft",
                        "tooltip": (
                            "draft: save for review (safe). schedule: publish at scheduled_at. "
                            "now: publish immediately to real accounts."
                        ),
                    },
                ),
                "enabled": (
                    "BOOLEAN",
                    {
                        "default": True,
                        "tooltip": "When off, the node does nothing and makes no network calls.",
                    },
                ),
            },
            "optional": {
                "client": ("BULKIT_CLIENT", {"tooltip": "Optional Bulkit Client node."}),
                "media_ids": (
                    "BULKIT_MEDIA_IDS",
                    {"tooltip": "Media from Bulkit Upload Image / Upload Video nodes."},
                ),
                "images": ("IMAGE", {"tooltip": "Shortcut: upload these images and attach them."}),
                "video": ("VIDEO", {"tooltip": "Shortcut: upload this video and attach it."}),
                "vhs_filenames": (
                    "VHS_FILENAMES",
                    {"tooltip": "Shortcut: upload VideoHelperSuite's output and attach it."},
                ),
                "scheduled_at": (
                    "STRING",
                    {
                        "default": "",
                        "tooltip": "ISO 8601 with timezone, e.g. 2026-12-31T09:00:00Z.",
                    },
                ),
                "title": (
                    "STRING",
                    {"default": "", "tooltip": "Title (YouTube, Pinterest, Reddit, ...)."},
                ),
                "post_type": (
                    "STRING",
                    {"default": "", "tooltip": "Optional post type, e.g. reel or story."},
                ),
                "platform_options_json": (
                    "STRING",
                    {
                        "default": "",
                        "multiline": True,
                        "tooltip": (
                            'Options for every channel, e.g. {"privacy": "public"}, or keyed '
                            'by channel ID: {"<channel_id>": {"privacy": "public"}}.'
                        ),
                    },
                ),
                "tag_ids": (
                    "STRING",
                    {
                        "default": "",
                        "tooltip": "Bulkit tag IDs (internal labels), comma separated.",
                    },
                ),
                "image_format": (
                    list(IMAGE_FORMATS),
                    {"default": "JPEG", "tooltip": "Encoding for images attached directly."},
                ),
                "idempotency_key": (
                    "STRING",
                    {
                        "default": "",
                        "tooltip": (
                            "Optional. Empty derives a key from the post contents so re-runs "
                            "and retries never double-post."
                        ),
                    },
                ),
            },
        }

    def create_post(
        self,
        channel_ids: str,
        content: str,
        intent: str = "draft",
        enabled: bool = True,
        client: BulkitClientConfig | None = None,
        media_ids: Any = None,
        images: Any = None,
        video: Any = None,
        vhs_filenames: Any = None,
        scheduled_at: str = "",
        title: str = "",
        post_type: str = "",
        platform_options_json: str = "",
        tag_ids: str = "",
        image_format: str = "JPEG",
        idempotency_key: str = "",
    ) -> dict[str, Any]:
        if not enabled:
            skipped = {"skipped": True}
            return {"ui": {"bulkit_post": [skipped]}, "result": ("", "skipped", _dumps(skipped))}

        # Validate everything locally before any network call (uploads included).
        if intent not in INTENTS:
            raise ValueError(f"intent must be one of {INTENTS}; got {intent!r}.")
        channels = _split_list(channel_ids)
        if not channels:
            raise ValueError(
                "channel_ids is empty. Use the Pick Channels button or connect Bulkit List "
                "Channels to choose where to post."
            )
        schedule_value = _validate_scheduled_at(scheduled_at or "") if intent == "schedule" else ""
        if intent != "schedule" and (scheduled_at or "").strip():
            logger.warning("Bulkit: scheduled_at is ignored because intent is %r.", intent)
        options_by_channel = _parse_platform_options(platform_options_json, channels)
        tags = _split_list(tag_ids)
        text = content or ""
        entries = _coerce_media_ids(media_ids)
        has_direct_media = images is not None or video is not None or vhs_filenames is not None
        if not text.strip() and not entries and not has_direct_media:
            raise ValueError("Post has no content and no media. Add text or attach media.")

        sdk, config = _connect(client)

        if images is not None:
            entries += _upload_image_batch(
                sdk,
                images,
                fmt=image_format,
                quality=DEFAULT_IMAGE_QUALITY,
                filename_prefix="comfyui",
                alt_text=None,
                force_reupload=False,
            )
        if video is not None:
            entries.append(
                _upload_video_source(sdk, video=video, alt_text=None, force_reupload=False)
            )
        if vhs_filenames is not None:
            entries.append(
                _upload_video_source(
                    sdk, vhs_filenames=vhs_filenames, alt_text=None, force_reupload=False
                )
            )

        block: dict[str, Any] = {}
        if text.strip():
            block["content"] = text
        if entries:
            block["media_ids"] = [entry["id"] for entry in entries]
            alt_map = {entry["id"]: entry["alt_text"] for entry in entries if entry.get("alt_text")}
            if alt_map:
                block["media_alt_text"] = alt_map

        channel_payloads: list[dict[str, Any]] = []
        for cid in channels:
            payload: dict[str, Any] = {"channel_id": cid, "blocks": [block]}
            if title.strip():
                payload["title"] = title.strip()
            if post_type.strip():
                payload["post_type"] = post_type.strip()
            if options_by_channel.get(cid):
                payload["options"] = options_by_channel[cid]
            channel_payloads.append(payload)

        request: dict[str, Any] = {"intent": intent, "channels": channel_payloads}
        if schedule_value:
            request["scheduled_at"] = schedule_value
        if tags:
            request["tag_ids"] = tags
        key = (idempotency_key or "").strip() or derive_idempotency_key("comfy-post", request)

        from bulkit import NOT_GIVEN

        with _bulkit_errors():
            post = sdk.posts.create(
                intent=cast("Any", intent),
                channels=cast("Any", channel_payloads),
                scheduled_at=schedule_value or NOT_GIVEN,
                tag_ids=tags or NOT_GIVEN,
                idempotency_key=key,
            )

        channel_summaries = _post_channel_summaries(post)
        warnings = [
            f"{c['platform'] or c['channel_id']}: {c['error']}"
            for c in channel_summaries
            if c["error"]
        ]
        if config.is_test_mode:
            warnings.insert(0, "TEST MODE: bk_test_ key, nothing is published for real.")
        summary = {
            "post_id": post.id,
            "status": post.status,
            "intent": intent,
            "scheduled_at": post.scheduled_at,
            "is_test_mode": config.is_test_mode,
            "media_count": len(entries),
            "channels": channel_summaries,
            "warnings": warnings,
            "idempotency_key": key,
        }
        response_json = _dumps(post.model_dump(mode="json"))
        return {"ui": {"bulkit_post": [summary]}, "result": (post.id, post.status, response_json)}


class BulkitGetPostStatus:
    """Fetch a post's status, optionally waiting until publishing finishes."""

    CATEGORY = CATEGORY
    OUTPUT_NODE = True
    DESCRIPTION = "Reads a Bulkit post's status and the published URLs on each channel."
    RETURN_TYPES = ("STRING", "STRING", "STRING")
    RETURN_NAMES = ("status", "remote_urls_json", "response_json")
    FUNCTION = "get_status"

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {
            "required": {
                "post_id": ("STRING", {"default": "", "tooltip": "ID from Bulkit Create Post."}),
                "wait_until_terminal": (
                    "BOOLEAN",
                    {
                        "default": False,
                        "tooltip": "Keep polling while the post is still publishing.",
                    },
                ),
                "timeout_seconds": (
                    "INT",
                    {
                        "default": 60,
                        "min": 5,
                        "max": 600,
                        "step": 1,
                        "tooltip": "Give up waiting after this many seconds.",
                    },
                ),
                "poll_interval_seconds": (
                    "FLOAT",
                    {
                        "default": 3.0,
                        "min": 1.0,
                        "max": 30.0,
                        "step": 0.5,
                        "tooltip": "Seconds between status checks.",
                    },
                ),
            },
            "optional": {
                "client": ("BULKIT_CLIENT", {"tooltip": "Optional Bulkit Client node."}),
            },
        }

    @classmethod
    def IS_CHANGED(cls, **_: Any) -> float:
        # Status is live remote state: always re-fetch.
        return float("nan")

    @staticmethod
    def _is_pending(post: Post) -> bool:
        if post.status in NON_TERMINAL_STATUSES:
            return True
        return any(channel.status in NON_TERMINAL_STATUSES for channel in post.channels)

    def get_status(
        self,
        post_id: str,
        wait_until_terminal: bool = False,
        timeout_seconds: int = 60,
        poll_interval_seconds: float = 3.0,
        client: BulkitClientConfig | None = None,
    ) -> dict[str, Any]:
        pid = (post_id or "").strip()
        if not pid:
            raise ValueError("post_id is empty. Connect it to Bulkit Create Post's post_id output.")
        timeout = max(0.0, float(timeout_seconds))
        interval = max(0.1, float(poll_interval_seconds))
        sdk, config = _connect(client)

        deadline = _monotonic() + timeout
        polls = 1
        with _bulkit_errors():
            post = sdk.posts.retrieve(pid)
        while wait_until_terminal and self._is_pending(post):
            remaining = deadline - _monotonic()
            if remaining <= 0:
                break
            _check_interrupted()
            _sleep(min(interval, remaining))
            with _bulkit_errors():
                post = sdk.posts.retrieve(pid)
            polls += 1
        timed_out = wait_until_terminal and self._is_pending(post)

        channels = _post_channel_summaries(post)
        for channel, raw in zip(channels, post.channels, strict=True):
            channel["block_urls"] = [b.remote_url for b in raw.blocks if b.remote_url]
        summary = {
            "post_id": post.id,
            "status": post.status,
            "timed_out": timed_out,
            "polls": polls,
            "is_test_mode": config.is_test_mode,
            "channels": channels,
        }
        response_json = _dumps(post.model_dump(mode="json"))
        return {
            "ui": {"bulkit_status": [summary]},
            "result": (post.status, _dumps(channels), response_json),
        }


NODE_CLASS_MAPPINGS: dict[str, type[Any]] = {
    "BulkitClient": BulkitClient,
    "BulkitListChannels": BulkitListChannels,
    "BulkitUploadImage": BulkitUploadImage,
    "BulkitUploadVideo": BulkitUploadVideo,
    "BulkitCreatePost": BulkitCreatePost,
    "BulkitGetPostStatus": BulkitGetPostStatus,
}

NODE_DISPLAY_NAME_MAPPINGS: dict[str, str] = {
    "BulkitClient": "Bulkit Client",
    "BulkitListChannels": "Bulkit List Channels",
    "BulkitUploadImage": "Bulkit Upload Image",
    "BulkitUploadVideo": "Bulkit Upload Video",
    "BulkitCreatePost": "Bulkit Create Post",
    "BulkitGetPostStatus": "Bulkit Get Post Status",
}
