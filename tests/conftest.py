"""Pytest safety net: never let tests touch the real user profile or keyring."""

from __future__ import annotations

import pathlib

import pytest

import config as cfg
import credential_store

_REAL_CONFIG_DIR = cfg.CONFIG_DIR.resolve()
_REAL_DATA_DIR = cfg.DATA_DIR.resolve()


@pytest.fixture(autouse=True)
def _isolate_real_user_state(tmp_path, monkeypatch):
    """Fail loudly if a test forgets to mock Credential Manager writes/deletes
    or tries to overwrite the real %APPDATA%/%LOCALAPPDATA% WordArc files."""
    orig_write = cfg._write_settings

    def _blocked_write(target, secret):
        raise AssertionError(
            f"Test attempted real Credential Manager write to {target!r}"
        )

    def _blocked_delete(target):
        raise AssertionError(
            f"Test attempted real Credential Manager delete of {target!r}"
        )

    def _guarded_write(path, stored):
        resolved = pathlib.Path(path).resolve()
        if resolved.parent == _REAL_CONFIG_DIR:
            raise AssertionError(
                f"Test attempted real config write to {resolved!r}"
            )
        return orig_write(path, stored)

    monkeypatch.setattr(credential_store, "write_target", _blocked_write)
    monkeypatch.setattr(credential_store, "delete_target", _blocked_delete)
    monkeypatch.setattr(cfg, "_write_settings", _guarded_write)
    if cfg.RECORDINGS_DIR.resolve() == (_REAL_DATA_DIR / "recordings").resolve():
        monkeypatch.setattr(cfg, "RECORDINGS_DIR", tmp_path / "recordings")
    yield
