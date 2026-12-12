"""On-demand CUDA runtime: pins, layout checks, and offer logic."""

import hashlib
import os
import shutil
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import cuda_libs
import cuda_runtime


class PinsTests(unittest.TestCase):
    def test_pins_cover_all_nvidia_wheels(self):
        data = cuda_libs.pins()
        self.assertEqual(data["tag"], "cuda-libs-v1")
        self.assertIn("nvidia-cudnn-cu12", data["wheels"])
        self.assertEqual(data["archives"].keys(), data["wheels"].keys())
        self.assertEqual(cuda_libs.download_size(),
                         sum(archive["size"] for archive in data["archives"].values()))

    def test_libs_dir_is_versioned_under_app_data(self):
        import config
        self.assertEqual(cuda_libs.libs_dir(),
                         config.DATA_DIR / "cuda" / "cuda-libs-v1")


class InstalledTests(unittest.TestCase):
    def _fake_tree(self, root: Path):
        for name in ("cudart64_12.dll", "cublasLt64_12.dll", "cublas64_12.dll"):
            (root / "nvidia" / "cublas" / "bin").mkdir(parents=True, exist_ok=True)
            (root / "nvidia" / "cublas" / "bin" / name).write_bytes(b"x")
        for name in cuda_runtime.LIBRARIES:
            if name.startswith(("cudart", "cublas")):
                continue
            (root / "nvidia" / "cudnn" / "bin").mkdir(parents=True, exist_ok=True)
            (root / "nvidia" / "cudnn" / "bin" / name).write_bytes(b"x")

    def test_empty_dir_is_not_installed(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(cuda_libs, "libs_dir",
                                   return_value=Path(tmp) / "empty"):
                self.assertFalse(cuda_libs.installed())

    def test_full_dll_set_counts_as_installed(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "cuda-libs-v1"
            self._fake_tree(root)
            with mock.patch.object(cuda_libs, "libs_dir", return_value=root):
                self.assertTrue(cuda_libs.installed())

    def test_missing_single_dll_fails(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "cuda-libs-v1"
            self._fake_tree(root)
            (root / "nvidia" / "cudnn" / "bin" / "cudnn64_9.dll").unlink()
            with mock.patch.object(cuda_libs, "libs_dir", return_value=root):
                self.assertFalse(cuda_libs.installed())


class OfferTests(unittest.TestCase):
    def test_offer_needs_driver_and_missing_libs(self):
        with mock.patch.object(cuda_libs, "available", return_value=False), \
             mock.patch("localspeech.cuda_driver_present", return_value=True):
            self.assertTrue(cuda_libs.offer("auto"))
            self.assertTrue(cuda_libs.offer("cuda"))
            self.assertFalse(cuda_libs.offer("cpu"))
            self.assertFalse(cuda_libs.offer("vulkan"))

    def test_no_offer_when_libs_present_or_no_driver(self):
        with mock.patch.object(cuda_libs, "available", return_value=True), \
             mock.patch("localspeech.cuda_driver_present", return_value=True):
            self.assertFalse(cuda_libs.offer("auto"))
        with mock.patch.object(cuda_libs, "available", return_value=False), \
             mock.patch("localspeech.cuda_driver_present", return_value=False):
            self.assertFalse(cuda_libs.offer("auto"))


class EnsureTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.root = self.base / "cuda" / "cuda-libs-v1"
        self.data = {"tag": self.root.name, "wheels": {}, "archives": {}}
        self.sources = {}
        self.enterContext(mock.patch.object(cuda_libs, "libs_dir", return_value=self.root))
        self.enterContext(mock.patch.object(cuda_libs, "pins", return_value=self.data))

    def _wheel(self, package, entries):
        name = f"nvidia-{package.replace('_', '-')}-cu12"
        version = "12.0.1"
        archive = self.base / f"{name.replace('-', '_')}-{version}-py3-none-win_amd64.whl"
        with zipfile.ZipFile(archive, "w") as bundle:
            for entry in entries:
                bundle.writestr(entry, b"fixture")
        self.sources[archive.name] = archive
        self.data["wheels"][name] = version
        self.data["archives"][name] = {
            "url": f"https://files.pythonhosted.org/packages/test/{archive.name}",
            "size": archive.stat().st_size,
            "sha256": hashlib.sha256(archive.read_bytes()).hexdigest(),
        }

    def _wheels(self):
        self._wheel("cuda_runtime", ["nvidia/cuda_runtime/bin/cudart64_12.dll"])
        self._wheel("cublas", [f"nvidia/cublas/bin/{name}" for name in cuda_runtime.LIBRARIES
                               if name.startswith("cublas")])
        self._wheel("cudnn", ["nvidia/cudnn/__init__.py", "nvidia/cudnn/bin/driver.lib"]
                    + [f"nvidia/cudnn/bin/{name}" for name in cuda_runtime.LIBRARIES
                       if name.startswith("cudnn")])

    def _download(self, info, dest, progress, cancel):
        source = self.sources[info.asset_name]
        self.assertGreater(info.size, 0)
        self.assertEqual(info.size, source.stat().st_size)
        self.assertEqual(info.sha256, hashlib.sha256(source.read_bytes()).hexdigest())
        self.assertTrue(info.download_url.startswith("https://files.pythonhosted.org/"))
        shutil.copyfile(source, dest)
        progress(info.size, info.size)
        return dest

    def test_ensure_downloads_verifies_and_extracts(self):
        import update
        self._wheels()
        self.root.mkdir(parents=True)
        old = self.root.parent / "previous-tag"
        old.mkdir()
        (old / "record").touch()
        progress = []
        with mock.patch.object(update, "download", side_effect=self._download) as download:
            out = cuda_libs.ensure(progress=lambda done, total: progress.append((done, total)))
            self.assertEqual(cuda_libs.ensure(), self.root)
        self.assertEqual(download.call_count, len(self.sources))
        self.assertEqual(out, self.root)
        self.assertTrue(cuda_libs.installed())
        self.assertTrue((old / "record").exists())
        self.assertFalse((out / "nvidia/cudnn/__init__.py").exists())
        self.assertFalse((out / "nvidia/cudnn/bin/driver.lib").exists())
        self.assertEqual(progress[-1], (cuda_libs.download_size(),) * 2)
        self.assertEqual(sorted(progress), progress)
        self.assertEqual(set(self.root.parent.iterdir()), {self.root, old})

    def test_bad_checksum_leaves_no_half_dir(self):
        import update
        self._wheels()
        with mock.patch.object(update, "download", side_effect=update.UpdateError("bad")):
            with self.assertRaisesRegex(cuda_libs.CudaLibsError, "bad"):
                cuda_libs.ensure()
        self.assertEqual(list(self.root.parent.iterdir()), [])

    def test_new_runtime_retries_a_windows_move_lock_without_redownloading(self):
        import update
        self._wheels()
        rename = Path.rename
        attempts = []

        def temporarily_locked(path, target):
            if Path(target) == self.root:
                attempts.append(path)
                if len(attempts) == 1:
                    error = PermissionError("DLLs are being scanned")
                    error.winerror = 5
                    raise error
            return rename(path, target)

        with mock.patch.object(update, "download", side_effect=self._download) as download, \
             mock.patch.object(Path, "rename", temporarily_locked), \
             mock.patch.object(cuda_libs.time, "sleep") as sleep:
            self.assertEqual(cuda_libs.ensure(), self.root)
        self.assertEqual(len(attempts), 2)
        self.assertEqual(download.call_count, len(self.sources))
        self.assertTrue(cuda_libs.installed())
        sleep.assert_called_once()

    def test_untrusted_archive_source_fails_before_download(self):
        import update
        self._wheels()
        archive = next(iter(self.data["archives"].values()))
        archive["url"] = archive["url"].replace("files.pythonhosted.org", "example.com")
        with mock.patch.object(update, "download") as download:
            with self.assertRaises(cuda_libs.CudaLibsError):
                cuda_libs.ensure()
        download.assert_not_called()

    def test_archive_traversal_keeps_existing_cache_untouched(self):
        import update
        self._wheel("cuda_runtime", ["nvidia/cuda_runtime/bin/../../escape.dll"])
        self.root.mkdir(parents=True)
        (self.root / "existing").touch()
        with mock.patch.object(update, "download", side_effect=self._download):
            with self.assertRaises(cuda_libs.CudaLibsError):
                cuda_libs.ensure()
        self.assertTrue((self.root / "existing").is_file())
        self.assertEqual(list(self.root.parent.iterdir()), [self.root])

    def test_cancelled_install_does_not_publish_partial_runtime(self):
        import update
        self._wheels()
        stopped = False

        def progress(_done, _total):
            nonlocal stopped
            stopped = True

        with mock.patch.object(update, "download", side_effect=self._download) as download:
            with self.assertRaisesRegex(cuda_libs.CudaLibsError, "cancelled"):
                cuda_libs.ensure(progress=progress, should_stop=lambda: stopped)
        download.assert_called_once()
        self.assertEqual(list(self.root.parent.iterdir()), [])


if __name__ == "__main__":
    unittest.main()


class SearchDirsTests(unittest.TestCase):
    def test_app_data_and_hermes_runtimes_are_searched(self):
        import config
        import tempfile

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            data = root / "WordArc"
            data.mkdir()
            hermes_runtime = root / "Hermes" / "runtime"
            hermes_runtime.mkdir(parents=True)
            with mock.patch.object(config, "DATA_DIR", data), \
                 mock.patch.dict(os.environ, {"HERMES_HOME": str(hermes_runtime.parent)}):
                dirs = cuda_runtime.search_directories()
            self.assertIn(data.resolve(), dirs)
            self.assertIn(hermes_runtime.resolve(), dirs)
