"""Create the portable delivery from the same frozen app as the installer."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import zipfile


MARKER = "WordArc.portable"
README = """WordArc Portable

Extract every file into a writable folder, then run WordArc.exe. Keep
WordArc.portable beside the program. Your settings and local files are in data/.
To update, close WordArc and replace the program files; keep data/ intact.
Windows startup registration and automatic update checks are disabled.
Use Check for updates to open the release page in your browser. Gemini keys
stay in this Windows account's Credential Manager, separate from the installed
edition. They are not copied to another computer with the portable folder.
"""


def build_portable(exe, target, version):
    with tempfile.TemporaryDirectory(prefix="wordarc-portable-", dir=target.parent) as scratch:
        root = Path(scratch)
        archive = root / target.name
        with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=1) as bundle:
            bundle.write(exe, "WordArc.exe")
            bundle.writestr(MARKER, "1\n")
            bundle.writestr("README.txt", README)
        unpack = root / "extracted"
        with zipfile.ZipFile(archive) as bundle:
            if set(bundle.namelist()) != {"WordArc.exe", MARKER, "README.txt"}:
                raise RuntimeError("Unexpected portable payload")
            bundle.extractall(unpack)
        with exe.open("rb") as source, (unpack / "WordArc.exe").open("rb") as extracted:
            if hashlib.file_digest(source, "sha256").digest() != hashlib.file_digest(extracted, "sha256").digest():
                raise RuntimeError("Portable and setup inputs differ")
        report_path = root / "health.json"
        profile = root / "isolated-profile"
        profile.mkdir()
        result = subprocess.run([str(unpack / "WordArc.exe"), "--installation-check", "--output", str(report_path)],
                                env=dict(os.environ, APPDATA=str(profile), LOCALAPPDATA=str(profile), QT_QPA_PLATFORM="offscreen"),
                                timeout=120)
        report = json.loads(report_path.read_text(encoding="utf-8"))
        if (result.returncode or not report.get("ok") or report.get("version") != version
                or report.get("portable") is not True or report.get("installer_updates") is not False
                or Path(report.get("data_dir", "")) != unpack / "data"):
            raise RuntimeError(f"Portable preflight failed: {report}")
        archive.replace(target)
    with target.open("rb") as stream:
        print(f"PORTABLE OK: {target.name} SHA256: {hashlib.file_digest(stream, 'sha256').hexdigest()}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("exe", type=Path)
    parser.add_argument("output_dir", type=Path)
    parser.add_argument("version")
    args = parser.parse_args()
    args.output_dir.mkdir(parents=True, exist_ok=True)
    build_portable(args.exe.resolve(), args.output_dir.resolve() / f"WordArc-{args.version}-portable.zip", args.version)


if __name__ == "__main__":
    main()
