"""Portable and installed layouts must not share mutable application state."""
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest


@pytest.mark.parametrize("portable", [False, True])
def test_frozen_layout_uses_the_corresponding_profile(tmp_path, portable):
    root = tmp_path / "WordArc"
    root.mkdir()
    if portable:
        (root / "WordArc.portable").write_text("1\n", encoding="utf-8")
    source = '''
import json, sys
sys.executable = sys.argv[1]
sys.frozen = True
import config, credential_store, startup, wordarc
from brand import BRAND, installation_root
suffix = wordarc._portable_instance_suffix(config.PORTABLE_ROOT)
assert wordarc.SINGLETON_MUTEX == f"Local\\\\{BRAND.slug}-single-instance{suffix}"
assert wordarc.SERVER_NAMES == ((wordarc.SERVER_NAME + suffix,) if suffix else
                               (wordarc.SERVER_NAME, wordarc.LEGACY_SERVER_NAME))
assert bool(suffix) == (config.PORTABLE_ROOT is not None)
if config.PORTABLE_ROOT is not None:
    startup.winreg = object()  # fail if portable mode touches a Run key
    assert not startup.is_enabled()
    assert not startup.ensure_current_command()
    startup.set_enabled(True)
    startup.set_enabled(False)
print(json.dumps(dict(data=str(config.DATA_DIR), config=str(config.CONFIG_FILE),
                     distinct_keys=credential_store.TARGET != BRAND.credential_target,
                     installed=installation_root() is not None)))
'''
    profile = tmp_path / "profile"
    result = subprocess.run([sys.executable, "-c", source, str(root / "WordArc.exe")],
                            env=dict(os.environ, APPDATA=str(profile), LOCALAPPDATA=str(profile),
                                     ProgramW6432=str(tmp_path)), text=True, capture_output=True,
                            check=True, timeout=20)
    report = json.loads(result.stdout.splitlines()[-1])
    data = root / "data" if portable else profile / "WordArc"
    assert Path(report["data"]) == data
    assert Path(report["config"]) == (data / "config" if portable else data) / "config.json"
    assert report["distinct_keys"] is portable
    if os.name == "nt":
        assert report["installed"] is not portable


def test_installed_copy_ignores_stray_portable_marker(tmp_path, monkeypatch):
    import brand
    root = tmp_path / "WordArc"
    root.mkdir()
    monkeypatch.setenv("ProgramW6432", str(tmp_path))
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(root / "WordArc.exe"))
    (root / "WordArc.portable").touch()
    (root / "unins000.dat").touch()
    assert brand.portable_root() is None


def test_portable_instance_suffix_distinguishes_roots_but_not_aliases(tmp_path):
    from wordarc import _portable_instance_suffix

    first = tmp_path / "WordArc One"
    second = tmp_path / "WordArc Two"
    first.mkdir()
    second.mkdir()
    suffix = _portable_instance_suffix(first)
    assert suffix == _portable_instance_suffix(second / ".." / first.name)
    if os.name == "nt":
        assert suffix == _portable_instance_suffix(first.with_name(first.name.lower()))
    assert suffix != _portable_instance_suffix(second)
    assert _portable_instance_suffix(None) == ""


def test_portable_instance_suffix_uses_folder_identity_across_network_aliases():
    from types import SimpleNamespace
    from unittest.mock import Mock

    from wordarc import _portable_instance_suffix

    def root(path, device, inode):
        folder = Mock(spec=Path)
        folder.resolve.return_value = Path(path)
        folder.stat.return_value = SimpleNamespace(st_dev=device, st_ino=inode)
        return folder

    local = root("C:/WordArc", 7, 42)
    network = root("//localhost/C$/WordArc", 7, 42)
    another_folder = root("C:/Second Copy", 7, 43)
    another_volume = root("D:/WordArc", 8, 42)
    assert _portable_instance_suffix(local) == _portable_instance_suffix(network)
    assert _portable_instance_suffix(local) != _portable_instance_suffix(another_folder)
    assert _portable_instance_suffix(local) != _portable_instance_suffix(another_volume)
    assert _portable_instance_suffix(root("C:/First", 7, 0)) != _portable_instance_suffix(root("C:/Second", 7, 0))


def test_installed_supervisor_does_not_create_user_cache(tmp_path, monkeypatch):
    import config
    import update
    import update_protocol

    root = tmp_path / "installed"
    helpers = root / "helpers"
    helpers.mkdir(parents=True)
    helper = helpers / "WordArcUpdate.exe"
    helper.write_bytes(b"installed helper")
    (helpers / "manifest.json").write_text(json.dumps({"sha256": update_protocol.digest(helper)}))
    data = tmp_path / "profile"
    monkeypatch.setattr("brand.installation_root", lambda: root)
    monkeypatch.setattr(config, "DATA_DIR", data)
    assert update._helper_dir() == helpers
    assert not data.exists()


def test_installed_vulkan_precedes_user_cache_without_moving_it(tmp_path, monkeypatch):
    import vulkan_runtime as runtime

    root = tmp_path / "installed"
    packaged = root / "native" / "whisper-vulkan"
    monkeypatch.setattr(runtime, "installation_root", lambda: root)
    monkeypatch.setattr(runtime, "managed_dir", lambda: tmp_path / "managed")
    monkeypatch.setattr(runtime, "inspect", lambda directory: ({"index": 0},) if directory == packaged else ())
    monkeypatch.setattr(runtime, "_cached", None)
    assert runtime.resolve() == packaged
    assert not runtime.managed_dir().exists()
