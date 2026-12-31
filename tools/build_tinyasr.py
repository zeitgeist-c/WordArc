"""Build and verify WordArc's bundled TinyASR Turkish-only runtime payload.

Builds ``tools/native/tinyasr-cli`` (zero-dependency Rust CLI linked against
the vendored Apache-2.0 ``tinyasr`` library with the Turkish ``İ``/``I``
context-biasing fix) and pins its files into ``tools/vendor/tinyasr-tr``:
  - wordarc-tinyasr.exe  (isolated CLI process, ~1 MB)
  - tr-az.tzf            (uncompressed INT4 model used in Turkish mode only)
  - silero_vad.onnx      (Silero VAD v5/v6 required by tinyasr)
  - LICENSE              (Apache-2.0)
  - manifest.json        (SHA-256 + byte sizes)

Usage: python tools/build_tinyasr.py [--rebuild]
"""
from __future__ import annotations

import gzip
import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CLI_MANIFEST = ROOT / "tools" / "native" / "tinyasr-cli" / "Cargo.toml"
BUILT_EXE = ROOT / "tools" / "native" / "tinyasr-cli" / "target" / "release" / "wordarc-tinyasr.exe"
DEST = ROOT / "tools" / "vendor" / "tinyasr-tr"
UPSTREAM = "https://github.com/dkaraush/tinyasr"
COMMIT = "c2e03f26442ab2e4b9e14c3919a85eede2f86d84"
REPO = "TelegramMessenger/TinyASR"
REVISION = "0b8ad96c026b90e3d47e20fa2b3d7b0c87a68239"
MODEL_FILE = "tr-az.tzf"
VAD_FILE = "silero_vad.onnx"
EXE_FILE = "wordarc-tinyasr.exe"
FILES = (EXE_FILE, MODEL_FILE, VAD_FILE, "LICENSE")
# tools/vendor/ is git-ignored, so a fresh clone carries only the Rust source
# and the CLI. Only the Turkish pack and the VAD it needs are ever fetched
# (no other language packs); the unpacked files are pinned by SHA-256 because
# the gzip framing of the same payload differs between mirrors.
PACKED = {
    MODEL_FILE: (
        "models/tr-az.tzf.gz",
        "7026d94521e77c9a85daa14a24a5b255cb27fce9455de2bb4d1c92a3ff2cd3e6",
    ),
    VAD_FILE: (
        "models/silero_vad.onnx.gz",
        "f6f4407b41e05e277e7f5cfd9b9ae957b1dfe763c6076a934734c0b448e09b31",
    ),
}


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def verify() -> bool:
    try:
        manifest = json.loads((DEST / "manifest.json").read_text(encoding="utf-8"))
        assert manifest["commit"] == COMMIT
        assert manifest["model"] == MODEL_FILE
        assert manifest["language"] == "tr"
        assert all(digest(DEST / name) == manifest["files"][name] for name in FILES)
        assert all((DEST / name).stat().st_size == manifest["sizes"][name] for name in FILES)
    except (OSError, ValueError, KeyError, AssertionError):
        return False
    return True


def fetch_missing() -> None:
    """Put the Turkish model, VAD and licence in DEST when a clone lacks them."""
    DEST.mkdir(parents=True, exist_ok=True)
    licence = DEST / "LICENSE"
    if not licence.is_file():
        shutil.copy2(ROOT / "tools" / "native" / "tinyasr" / "LICENSE", licence)
    missing = {name: spec for name, spec in PACKED.items() if not (DEST / name).is_file()}
    if not missing:
        return
    try:
        from huggingface_hub import hf_hub_download
    except ModuleNotFoundError as exc:
        raise SystemExit(
            f"TinyASR payload missing in {DEST} and huggingface_hub is not available: {exc}"
        ) from exc
    for name, (remote, plain_sha) in missing.items():
        packed = Path(hf_hub_download(repo_id=REPO, revision=REVISION, filename=remote))
        with gzip.open(packed, "rb") as source, (DEST / name).open("wb") as target:
            shutil.copyfileobj(source, target)
        if digest(DEST / name) != plain_sha:
            raise SystemExit(f"TinyASR unpacked checksum mismatch: {name}")
        print(f"tinyasr fetched: {remote}")


def main() -> None:
    if verify() and "--rebuild" not in sys.argv:
        print("TINYASR PAYLOAD OK: tr-az.tzf (Turkish only)")
        return
    fetch_missing()
    for required in (MODEL_FILE, VAD_FILE, "LICENSE"):
        if not (DEST / required).is_file():
            raise SystemExit(f"Missing vendored TinyASR asset: {DEST / required}")
    cargo = shutil.which("cargo")
    if not cargo:
        raise SystemExit("cargo not found in PATH; install Rust toolchain to build wordarc-tinyasr.exe")
    subprocess.run([cargo, "build", "--release", "--manifest-path", str(CLI_MANIFEST)], check=True)
    if not BUILT_EXE.is_file():
        raise SystemExit(f"Expected built binary missing: {BUILT_EXE}")
    DEST.mkdir(parents=True, exist_ok=True)
    shutil.copy2(BUILT_EXE, DEST / EXE_FILE)
    manifest = {
        "upstream": UPSTREAM,
        "commit": COMMIT,
        "model": MODEL_FILE,
        "language": "tr",
        "files": {name: digest(DEST / name) for name in FILES},
        "sizes": {name: (DEST / name).stat().st_size for name in FILES},
    }
    (DEST / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    if not verify():
        raise SystemExit("TinyASR payload verification failed")
    print("TINYASR PAYLOAD BUILT: tr-az.tzf (Turkish only)")


if __name__ == "__main__":
    main()
