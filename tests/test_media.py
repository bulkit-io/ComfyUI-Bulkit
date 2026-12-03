from __future__ import annotations

import io
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from conftest import FakeBulkit
from PIL import Image

from bulkit_comfy import media
from bulkit_comfy.media import (
    MAX_IMAGE_BYTES,
    MAX_SIMPLE_UPLOAD_BYTES,
    encode_images,
    extract_vhs_path,
    hash_images,
    resolve_video_file,
    to_uint8_frames,
    upload_file,
)


class FakeTensor:
    """Mimics the torch.Tensor surface media.py relies on, without importing torch."""

    def __init__(self, array: np.ndarray) -> None:
        self._array = array
        self.detached = False

    def detach(self) -> FakeTensor:
        self.detached = True
        return self

    def cpu(self) -> FakeTensor:
        return self

    def numpy(self) -> np.ndarray:
        return self._array


def _decode(data: bytes) -> Image.Image:
    return Image.open(io.BytesIO(data))


@pytest.mark.parametrize(
    ("fmt", "pil_format", "ext"),
    [("PNG", "PNG", "png"), ("JPEG", "JPEG", "jpg"), ("WEBP", "WEBP", "webp")],
)
def test_encode_batch_tensor(fmt: str, pil_format: str, ext: str) -> None:
    batch = np.random.default_rng(0).random((3, 16, 24, 3), dtype=np.float32)
    encoded = encode_images(batch, fmt, 80, "my render!")
    assert len(encoded) == 3
    for index, image in enumerate(encoded, start=1):
        decoded = _decode(image.data)
        assert decoded.format == pil_format
        assert decoded.size == (24, 16)
        assert image.file_name.startswith(f"my_render_{index:05d}_")
        assert image.file_name.endswith(f".{ext}")


def test_accepts_torch_like_tensor_and_hwc() -> None:
    tensor = FakeTensor(np.ones((8, 8, 3), dtype=np.float32))
    frames = to_uint8_frames(tensor)
    assert tensor.detached
    assert len(frames) == 1
    assert frames[0].dtype == np.uint8
    assert frames[0].shape == (8, 8, 3)
    assert int(frames[0].max()) == 255


def test_clamps_and_handles_nan() -> None:
    array = np.array([[[[-1.0, 0.5, 2.0]], [[np.nan, np.inf, -np.inf]]]], dtype=np.float32)
    frame = to_uint8_frames(array)[0]
    assert frame[0, 0].tolist() == [0, 128, 255]
    assert frame[1, 0].tolist() == [0, 255, 0]


def test_uint8_passthrough() -> None:
    array = np.full((1, 4, 4, 3), 7, dtype=np.uint8)
    assert to_uint8_frames(array)[0][0, 0].tolist() == [7, 7, 7]


def test_jpeg_converts_rgba_to_rgb_on_white() -> None:
    rgba = np.zeros((1, 4, 4, 4), dtype=np.float32)  # fully transparent black
    image = encode_images(rgba, "JPEG", 95)[0]
    decoded = _decode(image.data)
    assert decoded.mode == "RGB"
    assert min(decoded.getpixel((0, 0))) > 240  # composited on white  # type: ignore[arg-type]


def test_png_keeps_alpha_and_grayscale() -> None:
    assert _decode(encode_images(np.ones((1, 4, 4, 4)), "PNG")[0].data).mode == "RGBA"
    assert _decode(encode_images(np.ones((1, 4, 4, 1)), "PNG")[0].data).mode == "L"


@pytest.mark.parametrize(
    "shape", [(1, 4, 4, 2), (4,), (1, 1, 4, 4, 3)], ids=["bad-channels", "1d", "5d"]
)
def test_rejects_bad_shapes(shape: tuple[int, ...]) -> None:
    with pytest.raises(ValueError):
        to_uint8_frames(np.zeros(shape, dtype=np.float32))


def test_rejects_empty_batch() -> None:
    with pytest.raises(ValueError, match="empty"):
        to_uint8_frames(np.zeros((0, 4, 4, 3), dtype=np.float32))


def test_rejects_unknown_format() -> None:
    with pytest.raises(ValueError, match="Unsupported image format"):
        encode_images(np.zeros((1, 2, 2, 3)), "BMP")


def test_oversized_image_rejected_with_hint(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(media, "encode_image_frame", lambda *_: b"x" * (MAX_IMAGE_BYTES + 1))
    with pytest.raises(ValueError, match="JPEG or WEBP") as excinfo:
        encode_images(np.zeros((1, 2, 2, 3)), "PNG")
    assert "10 MB" in str(excinfo.value)
    with pytest.raises(ValueError, match="lower the quality"):
        encode_images(np.zeros((1, 2, 2, 3)), "JPEG")


def test_exactly_10mb_is_allowed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(media, "encode_image_frame", lambda *_: b"x" * MAX_IMAGE_BYTES)
    assert len(encode_images(np.zeros((1, 2, 2, 3)), "PNG")[0].data) == MAX_IMAGE_BYTES


def test_hash_images_is_content_and_option_sensitive() -> None:
    a = np.zeros((1, 4, 4, 3), dtype=np.float32)
    b = a.copy()
    b[0, 0, 0, 0] = 0.5
    assert hash_images(a, "PNG", 92) == hash_images(a.copy(), "PNG", 92)
    assert hash_images(a, "PNG", 92) != hash_images(b, "PNG", 92)
    assert hash_images(a, "PNG", 92) != hash_images(a, "JPEG", 92)


# --- Video extraction -------------------------------------------------------


def _write(path: Path, size: int = 16) -> Path:
    path.write_bytes(b"\0" * size)
    return path


def test_vhs_filenames_picks_last_video(tmp_path: Path) -> None:
    png = _write(tmp_path / "preview.png")
    mp4 = _write(tmp_path / "clip_00001.mp4")
    audio_mp4 = _write(tmp_path / "clip_00001-audio.mp4")
    assert extract_vhs_path((True, [str(png), str(mp4), str(audio_mp4)])) == audio_mp4
    assert extract_vhs_path((False, [str(mp4), str(png)])) == mp4


def test_vhs_filenames_falls_back_to_last_file(tmp_path: Path) -> None:
    a = _write(tmp_path / "a.png")
    b = _write(tmp_path / "b.png")
    assert extract_vhs_path((True, [str(a), str(b)])) == b


@pytest.mark.parametrize("value", [(True, []), 42, (True, [123])])
def test_vhs_filenames_invalid(value: Any) -> None:
    with pytest.raises(ValueError):
        extract_vhs_path(value)


def test_vhs_missing_file(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="does not exist"):
        extract_vhs_path((True, [str(tmp_path / "gone.mp4")]))


class SaveToVideo:
    def __init__(self) -> None:
        self.saved_to: str | None = None

    def get_stream_source(self) -> io.BytesIO:
        return io.BytesIO(b"in-memory")

    def save_to(self, path: str, **_: Any) -> None:
        self.saved_to = path
        Path(path).write_bytes(b"video-bytes")


def test_native_video_save_to_temp_is_cleaned_up() -> None:
    video = SaveToVideo()
    with resolve_video_file(video=video) as path:
        assert path.read_bytes() == b"video-bytes"
        assert str(path) == video.saved_to
    assert not path.exists()


def test_native_video_temp_cleaned_on_error() -> None:
    video = SaveToVideo()
    with pytest.raises(RuntimeError), resolve_video_file(video=video) as path:
        raise RuntimeError("upload failed")
    assert not path.exists()


def test_native_video_uses_stream_source_path(tmp_path: Path) -> None:
    source = _write(tmp_path / "source.mov")

    class PathVideo:
        def get_stream_source(self) -> str:
            return str(source)

        def save_to(self, path: str) -> None:
            raise AssertionError("should not re-encode a file that already exists")

    with resolve_video_file(video=PathVideo()) as path:
        assert path == source
    assert source.exists()


def test_native_video_unsupported_object() -> None:
    with pytest.raises(ValueError, match="Unsupported VIDEO"), resolve_video_file(video=object()):
        pass


def test_file_path_strips_quotes(tmp_path: Path) -> None:
    source = _write(tmp_path / "my clip.mp4")
    with resolve_video_file(file_path=f'  "{source}"  ') as path:
        assert path == source


def test_no_video_source() -> None:
    with pytest.raises(ValueError, match="No video provided"), resolve_video_file():
        pass


# --- Upload routing ---------------------------------------------------------


class SparseFile:
    """Create files of arbitrary logical size without writing the bytes."""

    @staticmethod
    def make(path: Path, size: int) -> Path:
        with path.open("wb") as handle:
            handle.truncate(size)
        return path


def test_upload_small_file_uses_simple_upload(tmp_path: Path) -> None:
    sdk = FakeBulkit()
    path = _write(tmp_path / "clip.mp4", 1024)
    item = upload_file(sdk, path, idempotency_key="k1")  # type: ignore[arg-type]
    assert item.id == "med_1"
    assert sdk.media.multipart_calls == []
    call = sdk.media.upload_calls[0]
    assert call["file"] == path
    assert call["mime_type"] == "video/mp4"
    assert call["idempotency_key"] == "k1"


def test_upload_exactly_100mb_uses_simple_upload(tmp_path: Path) -> None:
    sdk = FakeBulkit()
    path = SparseFile.make(tmp_path / "edge.mov", MAX_SIMPLE_UPLOAD_BYTES)
    upload_file(sdk, path)  # type: ignore[arg-type]
    assert len(sdk.media.upload_calls) == 1
    assert sdk.media.upload_calls[0]["mime_type"] == "video/quicktime"


@pytest.mark.parametrize("name", ["big.mp4", "big.MOV"])
def test_upload_large_video_uses_multipart(tmp_path: Path, name: str) -> None:
    sdk = FakeBulkit()
    path = SparseFile.make(tmp_path / name, MAX_SIMPLE_UPLOAD_BYTES + 1)
    upload_file(sdk, path, idempotency_key="k2")  # type: ignore[arg-type]
    assert sdk.media.upload_calls == []
    assert sdk.media.multipart_calls[0]["idempotency_key"] == "k2"


def test_upload_large_non_video_rejected(tmp_path: Path) -> None:
    sdk = FakeBulkit()
    path = SparseFile.make(tmp_path / "big.webm", MAX_SIMPLE_UPLOAD_BYTES + 1)
    with pytest.raises(ValueError, match="MP4 or MOV"):
        upload_file(sdk, path)  # type: ignore[arg-type]
    assert sdk.media.upload_calls == [] and sdk.media.multipart_calls == []


def test_upload_empty_file_rejected(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="empty"):
        upload_file(FakeBulkit(), _write(tmp_path / "e.mp4", 0))  # type: ignore[arg-type]


def test_upload_without_key_omits_idempotency(tmp_path: Path) -> None:
    from bulkit import NOT_GIVEN

    sdk = FakeBulkit()
    upload_file(sdk, _write(tmp_path / "c.gif"))  # type: ignore[arg-type]
    call = sdk.media.upload_calls[0]
    assert call["idempotency_key"] is NOT_GIVEN
    assert call["mime_type"] == "image/gif"
