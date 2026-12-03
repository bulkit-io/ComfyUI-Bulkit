from __future__ import annotations

import json
import logging
import os
import stat
import sys
from pathlib import Path

import pytest
from conftest import LIVE_KEY, TEST_KEY

from bulkit_comfy import auth
from bulkit_comfy.auth import (
    clear_credentials,
    get_credential_status,
    get_credentials_path,
    is_test_api_key,
    mask_api_key,
    resolve_credentials,
    save_credentials,
)

posix_only = pytest.mark.skipif(sys.platform == "win32", reason="POSIX permissions")


def test_credentials_path_uses_env_override(isolated_config: Path) -> None:
    assert get_credentials_path() == isolated_config / "credentials.json"


def test_credentials_path_default(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.delenv("BULKIT_COMFY_CONFIG_DIR")
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    assert get_credentials_path() == tmp_path / ".config" / "bulkit-comfyui" / "credentials.json"


@pytest.mark.parametrize(
    ("key", "expected"),
    [
        (LIVE_KEY, "bk_live_...9876"),
        (TEST_KEY, "bk_test_...1234"),
        ("sk_other_value_1234567890", "...7890"),
        ("bk_live_short", "bk_live_***"),
        ("tiny", "***"),
        ("", ""),
    ],
)
def test_mask_api_key(key: str, expected: str) -> None:
    masked = mask_api_key(key)
    assert masked == expected
    if len(key) > 12:
        assert key not in masked


def test_is_test_api_key() -> None:
    assert is_test_api_key(TEST_KEY)
    assert is_test_api_key(f"  {TEST_KEY}")
    assert not is_test_api_key(LIVE_KEY)
    assert not is_test_api_key("")


def test_resolve_priority_explicit_over_env_over_file(monkeypatch: pytest.MonkeyPatch) -> None:
    save_credentials("bk_live_fromfile_000000000000", base_url="https://file.example")
    creds = resolve_credentials()
    assert creds.source == "file"
    assert creds.api_key == "bk_live_fromfile_000000000000"
    assert creds.base_url == "https://file.example"

    monkeypatch.setenv("BULKIT_API_KEY", TEST_KEY)
    monkeypatch.setenv("BULKIT_BASE_URL", "https://env.example")
    creds = resolve_credentials()
    assert creds.source == "env"
    assert creds.api_key == TEST_KEY
    assert creds.is_test_mode
    assert creds.base_url == "https://env.example"

    creds = resolve_credentials(api_key=f"  {LIVE_KEY}  ", base_url="https://explicit.example")
    assert creds.source == "explicit"
    assert creds.api_key == LIVE_KEY
    assert not creds.is_test_mode
    assert creds.base_url == "https://explicit.example"


def test_blank_explicit_key_falls_through(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BULKIT_API_KEY", TEST_KEY)
    assert resolve_credentials(api_key="   ").source == "env"


def test_explicit_base_url_overrides_file_base(monkeypatch: pytest.MonkeyPatch) -> None:
    save_credentials(LIVE_KEY, base_url="https://file.example")
    assert resolve_credentials(base_url="https://x.example").base_url == "https://x.example"


def test_missing_credentials_error_has_instructions() -> None:
    with pytest.raises(ValueError) as excinfo:
        resolve_credentials()
    message = str(excinfo.value)
    assert "BULKIT_API_KEY" in message
    assert "Settings" in message


@posix_only
def test_save_enforces_permissions(isolated_config: Path) -> None:
    path = save_credentials(LIVE_KEY)
    assert path == isolated_config / "credentials.json"
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    assert stat.S_IMODE(os.stat(isolated_config).st_mode) == 0o700
    assert json.loads(path.read_text()) == {"api_key": LIVE_KEY}
    # No temp files left behind by the atomic write.
    assert sorted(p.name for p in isolated_config.iterdir()) == ["credentials.json"]


@posix_only
def test_save_tightens_existing_loose_permissions(isolated_config: Path) -> None:
    isolated_config.mkdir(mode=0o755)
    os.chmod(isolated_config, 0o755)
    (isolated_config / "credentials.json").write_text("{}")
    os.chmod(isolated_config / "credentials.json", 0o644)
    path = save_credentials(LIVE_KEY)
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    assert stat.S_IMODE(os.stat(isolated_config).st_mode) == 0o700


def test_save_overwrites_atomically(isolated_config: Path) -> None:
    save_credentials(LIVE_KEY, base_url="https://a.example")
    save_credentials(TEST_KEY)
    data = json.loads(get_credentials_path().read_text())
    assert data == {"api_key": TEST_KEY}


def test_failed_write_keeps_previous_credentials(
    isolated_config: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    save_credentials(LIVE_KEY)

    def broken_replace(*_: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(auth.os, "replace", broken_replace)
    with pytest.raises(OSError):
        save_credentials(TEST_KEY)
    assert json.loads(get_credentials_path().read_text()) == {"api_key": LIVE_KEY}
    assert sorted(p.name for p in isolated_config.iterdir()) == ["credentials.json"]


@pytest.mark.parametrize("bad", ["", "   ", "bk_live_has space_1234567"])
def test_save_rejects_invalid_keys(bad: str) -> None:
    with pytest.raises(ValueError):
        save_credentials(bad)


def test_clear_credentials() -> None:
    assert clear_credentials() is False
    save_credentials(LIVE_KEY)
    assert clear_credentials() is True
    assert not get_credentials_path().exists()
    assert clear_credentials() is False


def test_corrupt_file_is_ignored(isolated_config: Path, caplog: pytest.LogCaptureFixture) -> None:
    isolated_config.mkdir()
    (isolated_config / "credentials.json").write_text("{not json")
    with pytest.raises(ValueError):
        resolve_credentials()
    assert get_credential_status()["configured"] is False
    assert "not valid JSON" in caplog.text


def test_status_unconfigured() -> None:
    assert get_credential_status() == {
        "configured": False,
        "source": None,
        "masked_key": None,
        "is_test_mode": False,
        "base_url": None,
    }


def test_status_from_file_and_env(monkeypatch: pytest.MonkeyPatch) -> None:
    save_credentials(TEST_KEY, base_url="https://file.example")
    status = get_credential_status()
    assert status == {
        "configured": True,
        "source": "file",
        "masked_key": "bk_test_...1234",
        "is_test_mode": True,
        "base_url": "https://file.example",
    }
    monkeypatch.setenv("BULKIT_API_KEY", LIVE_KEY)
    status = get_credential_status()
    assert status["source"] == "env"
    assert status["masked_key"] == "bk_live_...9876"
    assert status["is_test_mode"] is False
    assert LIVE_KEY not in json.dumps(status)


def test_raw_key_never_logged_or_in_repr(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    save_credentials(LIVE_KEY)
    creds = resolve_credentials()
    clear_credentials()
    assert LIVE_KEY not in caplog.text
    assert LIVE_KEY not in repr(creds)
    assert LIVE_KEY not in str(creds)
    assert "bk_live_...9876" in repr(creds)
