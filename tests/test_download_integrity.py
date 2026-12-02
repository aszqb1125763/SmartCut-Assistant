# -*- coding: utf-8 -*-
import hashlib
import io
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

import installer
import llm_models
import setup_llm


class _Response:
    def __init__(self, payload, status=200):
        self._stream = io.BytesIO(payload)
        self.status = status
        self.headers = {"Content-Length": str(len(payload))}

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self, size=-1):
        return self._stream.read(size)


class DownloadIntegrityTests(unittest.TestCase):
    def ffmpeg_archive(self):
        payload = io.BytesIO()
        with zipfile.ZipFile(payload, "w") as archive:
            archive.writestr("ffmpeg-build/bin/ffmpeg.exe", b"ffmpeg")
            archive.writestr("ffmpeg-build/bin/ffprobe.exe", b"ffprobe")
        return payload.getvalue()

    def test_ffmpeg_source_is_immutable_and_hash_pinned(self):
        self.assertEqual(1, len(installer.FFMPEG_SOURCES))
        url, _label, size, digest = installer.FFMPEG_SOURCES[0]
        self.assertIn("autobuild-2026-11-25-12-41", url)
        self.assertNotIn("/latest/", url)
        self.assertEqual(205524259, size)
        self.assertEqual(64, len(digest))

    def test_ffmpeg_verifier_rejects_wrong_size_and_hash(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "ffmpeg.zip"
            path.write_bytes(b"verified payload")
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            self.assertTrue(installer._verified_download(
                str(path), path.stat().st_size, digest))
            self.assertFalse(installer._verified_download(
                str(path), path.stat().st_size + 1, digest))
            self.assertFalse(installer._verified_download(
                str(path), path.stat().st_size, "0" * 64))

    def test_missing_external_media_tools_gives_configuration_hint(self):
        import media_tools
        with mock.patch.object(media_tools, "resolve_tools", side_effect=media_tools.MediaToolsError("missing")):
            available, detail = installer.media_tool_status()
        self.assertFalse(available)
        self.assertIn("ffprobe", detail)
        self.assertIn("设置", detail)

    def test_incomplete_ffmpeg_build_is_not_ready(self):
        import media_tools
        pair = media_tools.MediaTools("ffmpeg", "ffprobe", "test")
        with mock.patch.object(media_tools, "resolve_tools", return_value=pair), \
                mock.patch.object(media_tools, "tool_version", return_value="8.0"), \
                mock.patch.object(
                    media_tools, "validate_delivery_capabilities",
                    side_effect=media_tools.MediaToolsError("缺少 libx264")):
            available, detail = installer.media_tool_status()
        self.assertFalse(available)
        self.assertIn("libx264", detail)

    def test_installer_does_not_finish_or_launch_without_media_tools(self):
        with tempfile.TemporaryDirectory() as temp:
            stamp = Path(temp) / ".installed"
            with mock.patch.object(installer, "STAMP", str(stamp)), \
                    mock.patch.object(installer, "_setup_log"), \
                    mock.patch.object(installer, "rule"), \
                    mock.patch.object(installer, "log"), \
                    mock.patch.object(installer, "ensure_base_python", return_value="python"), \
                    mock.patch.object(installer, "ensure_venv", return_value=True), \
                    mock.patch.object(installer, "ensure_deps", return_value=True), \
                    mock.patch.object(installer, "ensure_media_tools", return_value=False), \
                    mock.patch.object(installer, "ensure_models") as models, \
                    mock.patch.object(installer, "launch") as launch, \
                    mock.patch.object(installer.sys, "argv", ["installer.py", "--no-launch"]):
                result = installer.main()
            self.assertEqual(1, result)
            self.assertFalse(stamp.exists())
            models.assert_not_called()
            launch.assert_not_called()

    def test_valid_existing_media_tools_skip_download(self):
        with mock.patch.object(installer, "media_tool_status", return_value=(True, "ready")), \
                mock.patch.object(installer, "_download") as download, \
                mock.patch.object(installer, "rule"), \
                mock.patch.object(installer, "log"):
            self.assertTrue(installer.ensure_media_tools())
        download.assert_not_called()

    def test_fresh_install_downloads_verifies_extracts_and_rechecks(self):
        payload = self.ffmpeg_archive()
        digest = hashlib.sha256(payload).hexdigest()
        with tempfile.TemporaryDirectory() as temp, \
                mock.patch.object(installer, "BIN_DIR", temp), \
                mock.patch.object(installer, "FFMPEG_SOURCES", [
                    ("https://example.invalid/fixed.zip", "fixed", len(payload), digest)]), \
                mock.patch.object(installer, "media_tool_status",
                                  side_effect=[(False, "missing"), (True, "ready")]), \
                mock.patch.object(installer, "_explicit_media_tool_source", return_value=None), \
                mock.patch.object(installer, "_validate_media_pair", return_value="test"), \
                mock.patch.object(installer, "rule"), \
                mock.patch.object(installer, "log"):
            def download(_url, destination, _label):
                Path(destination).write_bytes(payload)
                return len(payload)
            with mock.patch.object(installer, "_download", side_effect=download):
                self.assertTrue(installer.ensure_media_tools())
            self.assertEqual(b"ffmpeg", (Path(temp) / "ffmpeg.exe").read_bytes())
            self.assertEqual(b"ffprobe", (Path(temp) / "ffprobe.exe").read_bytes())

    def test_bad_download_is_rejected_before_extraction(self):
        payload = self.ffmpeg_archive()
        with tempfile.TemporaryDirectory() as temp, \
                mock.patch.object(installer, "BIN_DIR", temp), \
                mock.patch.object(installer, "FFMPEG_SOURCES", [
                    ("https://example.invalid/fixed.zip", "fixed", len(payload) + 1,
                     hashlib.sha256(payload).hexdigest())]), \
                mock.patch.object(installer, "media_tool_status", return_value=(False, "missing")), \
                mock.patch.object(installer, "_explicit_media_tool_source", return_value=None), \
                mock.patch.object(installer, "rule"), \
                mock.patch.object(installer, "log"):
            with mock.patch.object(
                    installer, "_download",
                    side_effect=lambda _url, destination, _label: Path(destination).write_bytes(payload)):
                self.assertFalse(installer.ensure_media_tools())
            self.assertFalse((Path(temp) / "ffmpeg.exe").exists())
            self.assertFalse((Path(temp) / "ffprobe.exe").exists())

    def test_downloaded_build_with_missing_capability_is_not_activated(self):
        import media_tools
        payload = self.ffmpeg_archive()
        digest = hashlib.sha256(payload).hexdigest()
        with tempfile.TemporaryDirectory() as temp, \
                mock.patch.object(installer, "BIN_DIR", temp), \
                mock.patch.object(installer, "FFMPEG_SOURCES", [
                    ("https://example.invalid/fixed.zip", "fixed", len(payload), digest)]), \
                mock.patch.object(installer, "media_tool_status", return_value=(False, "missing")), \
                mock.patch.object(installer, "_explicit_media_tool_source", return_value=None), \
                mock.patch.object(
                    installer, "_validate_media_pair",
                    side_effect=media_tools.MediaToolsError("missing ass")), \
                mock.patch.object(installer, "rule"), \
                mock.patch.object(installer, "log"):
            def download(_url, destination, _label):
                Path(destination).write_bytes(payload)
            with mock.patch.object(installer, "_download", side_effect=download):
                self.assertFalse(installer.ensure_media_tools())
            self.assertFalse((Path(temp) / "ffmpeg.exe").exists())
            self.assertFalse((Path(temp) / "ffprobe.exe").exists())

    def test_broken_explicit_media_setting_fails_without_downloading(self):
        with mock.patch.object(installer, "media_tool_status", return_value=(False, "broken")), \
                mock.patch.object(installer, "_explicit_media_tool_source",
                                  return_value="SMARTCUT_FFMPEG_DIR"), \
                mock.patch.object(installer, "_download") as download, \
                mock.patch.object(installer, "rule"), \
                mock.patch.object(installer, "log"):
            self.assertFalse(installer.ensure_media_tools())
        download.assert_not_called()

    def test_llama_archives_are_size_and_hash_pinned(self):
        self.assertEqual(3, len(setup_llm.ZIPS))
        for name, _label, size, digest in setup_llm.ZIPS:
            with self.subTest(name=name):
                self.assertTrue(name.endswith(".zip"))
                self.assertGreater(size, 10 * 1024 * 1024)
                self.assertEqual(64, len(digest))

    def test_llama_verifier_checks_hash_not_only_file_size(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "llama.zip"
            path.write_bytes(b"archive")
            digest = hashlib.sha256(b"archive").hexdigest()
            self.assertTrue(setup_llm.verified(
                str(path), len(b"archive"), digest))
            self.assertFalse(setup_llm.verified(
                str(path), len(b"archive"), "f" * 64))

    def test_llama_fetch_handles_server_ignoring_range(self):
        payload = b"complete fixed archive"
        with tempfile.TemporaryDirectory() as temp:
            target = Path(temp) / "llama.zip"
            Path(str(target) + ".part").write_bytes(b"old")
            with mock.patch.object(
                    setup_llm.urllib.request, "urlopen",
                    return_value=_Response(payload, status=200)):
                self.assertTrue(setup_llm.fetch(
                    "https://example.invalid/llama.zip",
                    str(target), len(payload),
                    hashlib.sha256(payload).hexdigest(), retries=1))
            self.assertEqual(payload, target.read_bytes())

    def test_model_fetch_handles_server_ignoring_range(self):
        payload = b"complete fixed model"
        with tempfile.TemporaryDirectory() as temp:
            target = Path(temp) / "model.gguf"
            part = Path(str(target) + ".part")
            part.write_bytes(b"old")
            catalog = {
                "bytes": len(payload),
                "sha256": hashlib.sha256(payload).hexdigest(),
            }
            with mock.patch.object(
                    llm_models.urllib.request, "urlopen",
                    return_value=_Response(payload, status=200)):
                result = llm_models._fetch(
                    "https://example.invalid/model.gguf", str(part),
                    part.stat().st_size, catalog, None, None, str(target))
            self.assertEqual(str(target), result)
            self.assertEqual(payload, target.read_bytes())

    def test_safe_extract_rejects_parent_traversal(self):
        payload = io.BytesIO()
        with zipfile.ZipFile(payload, "w") as archive:
            archive.writestr("../escaped.txt", "unsafe")
        payload.seek(0)
        with tempfile.TemporaryDirectory() as temp:
            destination = Path(temp) / "llama"
            destination.mkdir()
            escaped = Path(temp) / "escaped.txt"
            with zipfile.ZipFile(payload) as archive:
                with self.assertRaisesRegex(RuntimeError, "不安全路径"):
                    setup_llm.safe_extract(archive, str(destination))
            self.assertFalse(escaped.exists())

    def test_safe_extract_rejects_symlink_member(self):
        payload = io.BytesIO()
        info = zipfile.ZipInfo("link")
        info.create_system = 3
        info.external_attr = 0o120777 << 16
        with zipfile.ZipFile(payload, "w") as archive:
            archive.writestr(info, "target")
        payload.seek(0)
        with tempfile.TemporaryDirectory() as temp:
            with zipfile.ZipFile(payload) as archive:
                with self.assertRaisesRegex(RuntimeError, "符号链接"):
                    setup_llm.safe_extract(archive, temp)

    def test_all_local_models_have_exact_integrity_metadata(self):
        expected = {
            "fast": (
                2497280448,
                "8cdb57cbb880d313736a9bc4e3d3d2485f145b5e19cf33783746e753e82641fc",
            ),
            "smart": (
                5027783488,
                "d98cdcbd03e17ce47681435b5150e34c1417f50b5c0019dd560e4882c5745785",
            ),
            "large": (
                9001752960,
                "500a8806e85ee9c83f3ae08420295592451379b4f8cf2d0f41c15dffeb6b81f0",
            ),
        }
        for tier, (size, digest) in expected.items():
            with self.subTest(tier=tier):
                item = llm_models.info(tier)
                self.assertEqual(size, item["bytes"])
                self.assertEqual(digest, item["sha256"])
        fast = llm_models.info("fast")
        self.assertEqual(
            "lmstudio-community/Qwen3-4B-Instruct-2507-GGUF",
            fast["repo"],
        )
        self.assertEqual("", fast["ms"])


if __name__ == "__main__":
    unittest.main()
