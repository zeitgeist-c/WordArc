import os
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtGui import QImage
import pytest

import media_tools


def test_format_size_and_duration():
    assert media_tools.format_size(512) == "512 B"
    assert media_tools.format_size(2048) == "2 KB"
    assert media_tools.format_size(int(4.2 * 1024 * 1024)) == "4.2 MB"
    assert media_tools.format_duration(0) == "00:00"
    assert media_tools.format_duration(84) == "01:24"
    assert media_tools.format_duration(3665) == "1:01:05"


def test_file_meta_line_combines_duration_dimensions_and_size(tmp_path):
    img_path = tmp_path / "shot.png"
    image = QImage(320, 200, QImage.Format.Format_RGB32)
    image.fill(0xFF112233)
    assert image.save(str(img_path), "PNG")

    dims = media_tools.image_dimensions(img_path)
    assert dims == (320, 200)
    line = media_tools.file_meta_line(img_path, dimensions=dims)
    assert "320×200" in line
    assert "·" in line

    audio_path = tmp_path / "clip.wav"
    audio_path.write_bytes(b"x" * 4096)
    line2 = media_tools.file_meta_line(audio_path, duration=75.2)
    assert line2 == "01:15 · 4 KB"


def test_trash_file_prefers_windows_recycle_bin_then_falls_back(tmp_path):
    f1 = tmp_path / "a.txt"
    f1.write_text("hi", encoding="utf-8")

    def fake_trash(path):
        Path(path).unlink()
        return 0

    with mock.patch.object(media_tools.sys, "platform", "win32"), \
         mock.patch.object(media_tools, "_windows_trash", side_effect=fake_trash) as wt:
        media_tools.trash_file(f1)
        wt.assert_called_once()
        assert not f1.exists()

    f2 = tmp_path / "b.txt"
    f2.write_text("bye", encoding="utf-8")
    with mock.patch.object(media_tools.sys, "platform", "win32"), \
         mock.patch.object(media_tools, "_windows_trash", return_value=1):
        media_tools.trash_file(f2)
        assert not f2.exists()


def test_list_screenshots_filters_and_sorts_newest_first(tmp_path):
    older = tmp_path / "old.png"
    newer = tmp_path / "new.jpg"
    ignored = tmp_path / "notes.txt"
    older.write_bytes(b"1")
    newer.write_bytes(b"22")
    ignored.write_bytes(b"333")
    os.utime(older, (1000, 1000))
    os.utime(newer, (2000, 2000))

    rows = media_tools.list_screenshots(tmp_path)
    assert [r["name"] for r in rows] == ["new.jpg", "old.png"]


def test_export_gif_and_compress_video_invoke_ffmpeg(tmp_path):
    src = tmp_path / "demo.mp4"
    src.write_bytes(b"video")

    def fake_run(cmd, **_kwargs):
        out = Path(cmd[-1])
        out.write_bytes(b"encoded")
        return mock.Mock(returncode=0, stderr="", stdout="")

    with mock.patch.object(media_tools.ffmpeg_path, "ffmpeg", return_value="ffmpeg"), \
         mock.patch.object(media_tools.subprocess, "run", side_effect=fake_run) as run:
        gif_path = media_tools.export_gif(src)
        assert gif_path.endswith("demo.gif")
        assert Path(gif_path).is_file()
        assert "palettegen" in " ".join(run.call_args.args[0])

        mp4_path = media_tools.compress_video(src)
        assert mp4_path.endswith("demo_compact.mp4")
        assert Path(mp4_path).is_file()
        assert "libx264" in run.call_args.args[0]

    with pytest.raises(FileNotFoundError):
        media_tools.export_gif(tmp_path / "missing.mp4")
