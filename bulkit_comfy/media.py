"""Media helpers: ComfyUI ``IMAGE`` encoding, video extraction and upload routing.

Heavy dependencies (``numpy``, ``PIL``) are imported lazily and ``torch`` is never
imported: tensors are converted through their own ``.detach().cpu().numpy()`` methods.
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import logging
import mimetypes
import os
import re
import tempfile
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

if TYPE_CHECKING:
    import numpy as np
    from bulkit import Bulkit, MediaItem

__all__ = [
    "IMAGE_FORMATS",
    "MAX_IMAGE_BYTES",
    "MAX_SIMPLE_UPLOAD_BYTES",
    "EncodedImage",
    "encode_image_frame",
    "encode_images",
    "extract_vhs_path",
    "file_sha256",
    "guess_mime_type",
    "hash_images",
    "media_entry",
    "resolve_video_file",
    "to_uint8_frames",
    "upload_bytes",
    "upload_file",
]

logger = logging.getLogger(__name__)

MAX_IMAGE_BYTES = 10 * 1024 * 1024
MAX_SIMPLE_UPLOAD_BYTES = 100 * 1024 * 1024
IMAGE_FORMATS = ("PNG", "JPEG", "WEBP")
VIDEO_EXTENSIONS = (".mp4", ".mov", ".gif", ".webm")
MULTIPART_EXTENSIONS = (".mp4", ".mov")

_EXTENSIONS = {"PNG": "png", "JPEG": "jpg", "WEBP": "webp"}
_IMAGE_MIME = {"PNG": "image/png", "JPEG": "image/jpeg", "WEBP": "image/webp"}
_MIME_OVERRIDES = {
    ".mp4": "video/mp4",
    ".m4v": "video/mp4",
    ".mov": "video/quicktime",
    ".webm": "video/webm",
    ".gif": "image/gif",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
}
_SAFE_NAME = re.compile(r"[^A-Za-z0-9._-]+")


# ---------------------------------------------------------------------------
# IMAGE tensors
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class EncodedImage:
    data: bytes
    file_name: str
    mime_type: str

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.data).hexdigest()


def _normalize_format(fmt: str) -> str:
    upper = (fmt or "").strip().upper()
    if upper == "JPG":
        upper = "JPEG"
    if upper not in IMAGE_FORMATS:
        raise ValueError(f"Unsupported image format {fmt!r}; choose one of {IMAGE_FORMATS}.")
    return upper


def _to_numpy(images: Any) -> np.ndarray:
    import numpy as np

    value = images
    if hasattr(value, "detach"):  # torch.Tensor without importing torch
        value = value.detach()
    if hasattr(value, "cpu"):
        value = value.cpu()
    if hasattr(value, "numpy") and not isinstance(value, np.ndarray):
        value = value.numpy()
    return np.asarray(value)


def to_uint8_frames(images: Any) -> list[np.ndarray]:
    """Convert a ComfyUI ``IMAGE`` (``[B,H,W,C]`` or ``[H,W,C]``) into uint8 HWC frames.

    Float input is treated as ``0..1``, NaNs become 0 and values are clamped before
    scaling to ``0..255``. ``uint8`` input passes through unchanged.
    """
    import numpy as np

    array = _to_numpy(images)
    if array.ndim == 2:
        array = array[None, :, :, None]
    elif array.ndim == 3:
        array = array[None, ...]
    if array.ndim != 4:
        raise ValueError(
            f"Expected an IMAGE tensor shaped [B, H, W, C] or [H, W, C]; got shape "
            f"{tuple(array.shape)}."
        )
    if array.shape[0] == 0:
        raise ValueError("The IMAGE batch is empty; nothing to upload.")
    channels = array.shape[-1]
    if channels not in (1, 3, 4):
        raise ValueError(
            f"Expected 1, 3 or 4 colour channels in the last dimension; got {channels}. "
            "ComfyUI IMAGE tensors are channels-last [B, H, W, C]."
        )

    if array.dtype == np.uint8:
        frames = array
    elif array.dtype == np.bool_:
        frames = array.astype(np.uint8) * 255
    else:
        floats = np.nan_to_num(array.astype(np.float32), nan=0.0, posinf=1.0, neginf=0.0)
        frames = np.round(np.clip(floats, 0.0, 1.0) * 255.0).astype(np.uint8)
    return [np.ascontiguousarray(frames[i]) for i in range(frames.shape[0])]


def encode_image_frame(frame: np.ndarray, fmt: str = "PNG", quality: int = 92) -> bytes:
    """Encode one ``uint8`` HWC frame as PNG / JPEG / WEBP bytes."""
    from PIL import Image

    fmt = _normalize_format(fmt)
    quality = max(1, min(100, int(quality)))
    # fromarray infers L / RGB / RGBA from the uint8 array's shape.
    image = Image.fromarray(frame[:, :, 0] if frame.shape[-1] == 1 else frame)

    buffer = io.BytesIO()
    if fmt == "JPEG":
        if image.mode == "RGBA":
            # JPEG has no alpha: composite on white rather than letting transparent areas
            # turn black.
            background = Image.new("RGB", image.size, (255, 255, 255))
            background.paste(image, mask=image.getchannel("A"))
            image = background
        elif image.mode != "RGB":
            image = image.convert("RGB")
        image.save(buffer, format="JPEG", quality=quality, optimize=True)
    elif fmt == "WEBP":
        image.save(buffer, format="WEBP", quality=quality, method=4)
    else:
        image.save(buffer, format="PNG", optimize=False, compress_level=6)
    return buffer.getvalue()


def _sanitize_prefix(prefix: str) -> str:
    cleaned = _SAFE_NAME.sub("_", (prefix or "").strip()).strip("._")
    return cleaned[:64] or "comfyui"


def encode_images(
    images: Any,
    fmt: str = "PNG",
    quality: int = 92,
    filename_prefix: str = "comfyui",
) -> list[EncodedImage]:
    """Encode every frame of an ``IMAGE`` batch, enforcing the 10 MB per-image limit."""
    fmt = _normalize_format(fmt)
    prefix = _sanitize_prefix(filename_prefix)
    ext = _EXTENSIONS[fmt]
    encoded: list[EncodedImage] = []
    for index, frame in enumerate(to_uint8_frames(images), start=1):
        data = encode_image_frame(frame, fmt, quality)
        if len(data) > MAX_IMAGE_BYTES:
            size_mb = len(data) / (1024 * 1024)
            hint = (
                "switch the format to JPEG or WEBP" if fmt == "PNG" else "lower the quality setting"
            )
            raise ValueError(
                f"Encoded image {index} is {size_mb:.1f} MB as {fmt}, above Bulkit's 10 MB "
                f"image limit. To fix it, {hint}, or downscale the image before uploading."
            )
        digest = hashlib.sha256(data).hexdigest()[:10]
        encoded.append(
            EncodedImage(
                data=data,
                file_name=f"{prefix}_{index:05d}_{digest}.{ext}",
                mime_type=_IMAGE_MIME[fmt],
            )
        )
    return encoded


def hash_images(images: Any, *extra: Any) -> str:
    """Content hash of an ``IMAGE`` batch plus any encoding options (for ``IS_CHANGED``)."""
    import numpy as np

    hasher = hashlib.sha256()
    array = _to_numpy(images)
    hasher.update(str(array.shape).encode())
    hasher.update(str(array.dtype).encode())
    hasher.update(np.ascontiguousarray(array).tobytes())
    for item in extra:
        hasher.update(b"\x00")
        hasher.update(repr(item).encode())
    return hasher.hexdigest()


# ---------------------------------------------------------------------------
# Video sources
# ---------------------------------------------------------------------------


def _clean_path(value: str | os.PathLike[str]) -> Path:
    text = os.fspath(value).strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in "\"'":
        text = text[1:-1].strip()
    return Path(text).expanduser()


def _existing_file(path: Path, what: str) -> Path:
    if not path.is_file():
        raise ValueError(f"{what} does not exist or is not a file: {path}")
    return path


def extract_vhs_path(vhs_filenames: Any) -> Path:
    """Pick the video file from a VideoHelperSuite ``VHS_FILENAMES`` value.

    ``VHS_FILENAMES`` is ``(save_output: bool, [path, ...])``; the list holds the PNG
    workflow preview first and the rendered video last. The last file with a video
    extension wins, falling back to the last file.
    """
    files: Any = vhs_filenames
    if isinstance(vhs_filenames, tuple | list):
        seq = cast("Sequence[Any]", vhs_filenames)
        if len(seq) == 2 and isinstance(seq[0], bool) and isinstance(seq[1], list | tuple):
            files = seq[1]
    if isinstance(files, str | os.PathLike):
        files = [files]
    if not isinstance(files, list | tuple):
        raise ValueError(
            "Unrecognised VHS_FILENAMES value; expected (save_output, [paths]) from "
            "VideoHelperSuite's Video Combine node."
        )
    paths = [
        _clean_path(cast("str", p))
        for p in cast("Sequence[Any]", files)
        if isinstance(p, str | os.PathLike)
    ]
    if not paths:
        raise ValueError("VHS_FILENAMES contains no files. Did Video Combine produce output?")
    videos = [p for p in paths if p.suffix.lower() in VIDEO_EXTENSIONS]
    chosen = videos[-1] if videos else paths[-1]
    return _existing_file(chosen, "VideoHelperSuite output file")


@contextlib.contextmanager
def _materialize_native_video(video: Any) -> Iterator[Path]:
    get_source = getattr(video, "get_stream_source", None)
    if callable(get_source):
        try:
            source = get_source()
        except Exception as exc:  # noqa: BLE001 - fall back to save_to below
            logger.debug("Bulkit: VIDEO.get_stream_source() failed: %s", exc)
            source = None
        if isinstance(source, str | os.PathLike):
            path = _clean_path(cast("str", source))
            if path.is_file():
                yield path
                return

    save_to = getattr(video, "save_to", None)
    if not callable(save_to):
        raise ValueError(
            "Unsupported VIDEO input: it exposes neither a file path via get_stream_source() "
            "nor save_to(path). Connect a ComfyUI VIDEO, VHS_FILENAMES or a file_path."
        )
    fd, tmp_name = tempfile.mkstemp(prefix="bulkit-video-", suffix=".mp4")
    os.close(fd)
    tmp_path = Path(tmp_name)
    try:
        save_to(str(tmp_path))
        if not tmp_path.is_file() or tmp_path.stat().st_size == 0:
            raise ValueError("The VIDEO input produced an empty file when saved.")
        yield tmp_path
    finally:
        with contextlib.suppress(OSError):
            tmp_path.unlink()


@contextlib.contextmanager
def resolve_video_file(
    video: Any = None,
    vhs_filenames: Any = None,
    file_path: str | None = None,
) -> Iterator[Path]:
    """Yield a local file for the first provided source: ``VIDEO``, VHS, then path.

    Temporary files created via ``VIDEO.save_to(...)`` are deleted when the context exits.
    """
    if video is not None:
        with _materialize_native_video(video) as path:
            yield path
        return
    if vhs_filenames is not None:
        yield extract_vhs_path(vhs_filenames)
        return
    if file_path and file_path.strip():
        yield _existing_file(_clean_path(file_path), "Video file")
        return
    raise ValueError(
        "No video provided. Connect a VIDEO input, a VideoHelperSuite VHS_FILENAMES output, "
        "or set file_path."
    )


def file_sha256(path: Path, chunk_size: int = 1024 * 1024) -> str:
    hasher = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(chunk_size):
            hasher.update(chunk)
    return hasher.hexdigest()


def guess_mime_type(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix in _MIME_OVERRIDES:
        return _MIME_OVERRIDES[suffix]
    guessed, _ = mimetypes.guess_type(path.name)
    return guessed or "application/octet-stream"


# ---------------------------------------------------------------------------
# Uploading
# ---------------------------------------------------------------------------


def media_entry(item: MediaItem, alt_text: str | None = None) -> dict[str, Any]:
    """Build one ``BULKIT_MEDIA_IDS`` entry from an uploaded :class:`bulkit.MediaItem`."""
    clean_alt = (alt_text or "").strip() or None
    return {
        "id": item.id,
        "alt_text": clean_alt,
        "file_name": item.file_name,
        "mime_type": item.mime_type,
    }


def upload_bytes(
    client: Bulkit,
    image: EncodedImage,
    *,
    idempotency_key: str | None = None,
) -> MediaItem:
    """Upload one encoded image (already validated to be at most 10 MB)."""
    from bulkit import NOT_GIVEN

    if len(image.data) > MAX_IMAGE_BYTES:
        raise ValueError(f"{image.file_name} exceeds Bulkit's 10 MB image limit.")
    return client.media.upload(
        image.data,
        file_name=image.file_name,
        mime_type=image.mime_type,
        idempotency_key=idempotency_key if idempotency_key else NOT_GIVEN,
    )


def upload_file(
    client: Bulkit,
    path: Path,
    *,
    file_name: str | None = None,
    idempotency_key: str | None = None,
) -> MediaItem:
    """Upload a file, routing by size.

    Files up to 100 MB go through ``client.media.upload``; larger MP4/MOV files go through
    ``client.media.upload_multipart``. Anything else above 100 MB is rejected up front.
    """
    from bulkit import NOT_GIVEN

    size = path.stat().st_size
    if size == 0:
        raise ValueError(f"File is empty: {path}")
    name = file_name or path.name
    mime_type = guess_mime_type(path)
    key = idempotency_key if idempotency_key else NOT_GIVEN

    if size <= MAX_SIMPLE_UPLOAD_BYTES:
        return client.media.upload(path, file_name=name, mime_type=mime_type, idempotency_key=key)

    if path.suffix.lower() in MULTIPART_EXTENSIONS:
        logger.info("Bulkit: %s is %.1f MB; using multipart upload.", name, size / (1024 * 1024))
        return client.media.upload_multipart(
            path, file_name=name, mime_type=mime_type, idempotency_key=key
        )

    raise ValueError(
        f"{name} is {size / (1024 * 1024):.1f} MB. Files over 100 MB must be MP4 or MOV "
        "video (uploaded in parts). Re-encode it as MP4 (H.264) or reduce its size."
    )
