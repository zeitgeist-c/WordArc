"""Exercise a real Inno upgrade and uninstall under a unique test AppId."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from brand import BRAND
from tools.build_vulkan import FILES, digest


def assert_unregistered(app_id):
    import winreg
    uninstall_key = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\{" + app_id + "}_is1"
    for view in (winreg.KEY_WOW64_32KEY, winreg.KEY_WOW64_64KEY):
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, uninstall_key, 0, winreg.KEY_READ | view):
                raise AssertionError("isolated install was registered as a real application")
        except FileNotFoundError:
            pass


def run(args):
    work = args.work.resolve()
    work.mkdir(parents=True, exist_ok=False)
    app_id = str(uuid4()).upper()
    install = work / "programs" / "WordArc"
    install.mkdir(parents=True)
    older = install / "WordArc.exe"
    shutil.copyfile(args.previous, older)
    if digest(older) == digest(args.inner):
        raise RuntimeError("The previous and candidate inputs must differ")
    local = work / "local"
    roaming = work / "roaming"
    sentinel = local / "WordArc" / "recordings" / "preserve.txt"
    sentinel.parent.mkdir(parents=True)
    sentinel.write_text("keep user data", encoding="utf-8")
    settings = roaming / "WordArc" / "config.json"
    settings.parent.mkdir(parents=True)
    settings.write_text("{}", encoding="utf-8")
    env = dict(os.environ, WORDARC_VERSION=BRAND.version, WORDARC_VERSION_NUM=BRAND.version + ".0",
               APPDATA=str(roaming), LOCALAPPDATA=str(local), ProgramW6432=str(install.parent),
               QT_QPA_PLATFORM="offscreen")
    with (work / "iscc-test.log").open("wb") as log:
        subprocess.run([str(args.iscc), "/Q", "/O" + str(work), "/DWordArcTest=1",
                        "/DWordArcTestAppId={{" + app_id + "}", "/DWordArcTestDir=" + str(install),
                        "/DWordArcAppBinary=" + str(args.inner.resolve()), str(ROOT / "installer" / "wordarc.iss")],
                       env=env, stdout=log, stderr=subprocess.STDOUT, check=True, timeout=900)
    setup = work / f"WordArc-{BRAND.version}.exe"
    try:
        subprocess.run([str(setup), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/NOICONS",
                        "/TASKS=", "/LOG=" + str(work / "setup.log")], env=env, check=True, timeout=180)
        assert_unregistered(app_id)
        assert digest(older) == digest(args.inner), "the old executable was not upgraded"
        helpers = install / "helpers"
        expected = json.loads((helpers / "manifest.json").read_text(encoding="utf-8"))["sha256"]
        assert digest(helpers / "WordArcUpdate.exe") == expected, "wrong installed helper"
        native = install / "native" / "whisper-vulkan"
        manifest = json.loads((native / "manifest.json").read_text(encoding="utf-8"))
        assert all(digest(native / name) == manifest["files"][name] for name in FILES), "wrong installed Vulkan payload"
        report = work / "health.json"
        subprocess.run([str(older), "--installation-check", "--output", str(report)],
                       env=env, check=True, timeout=120)
        health = json.loads(report.read_text(encoding="utf-8"))
        assert health["ok"] and health["version"] == BRAND.version and health["installer_updates"]
        assert not health["portable"] and Path(health["data_dir"]) == local / "WordArc"
    finally:
        uninstaller = install / "unins000.exe"
        if uninstaller.is_file():
            subprocess.run([str(uninstaller), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART",
                            "/LOG=" + str(work / "uninstall.log")], env=env, check=True, timeout=120)
    assert not older.exists() and not (install / "helpers" / "WordArcUpdate.exe").exists()
    assert not (install / "native" / "whisper-vulkan" / "whisper-cli.exe").exists()
    assert_unregistered(app_id)
    assert sentinel.read_text(encoding="utf-8") == "keep user data"
    assert settings.read_text(encoding="utf-8") == "{}"
    print("INSTALL CYCLE OK: replaced old executable, verified helper and Vulkan, opened installed binary, preserved isolated data")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("iscc", "inner", "previous", "work"):
        parser.add_argument(arg, type=Path)
    run(parser.parse_args())


if __name__ == "__main__":
    main()
