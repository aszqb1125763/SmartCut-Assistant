import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from media_tools import (
    MediaToolsError, describe_tools, filter_complex_file_option, resolve_tools,
    tool_version, validate_delivery_capabilities,
)


class MediaToolsTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        # On Windows the runner's TEMP may use an 8.3 alias; the service
        # returns resolved paths for both executable files.
        self.root = Path(temp.name).resolve()
        env = patch.dict(os.environ, {"SMARTCUT_FFMPEG_DIR": "", "PATH": ""})
        env.start()
        self.addCleanup(env.stop)

    def tools(self, folder, names=("ffmpeg", "ffprobe")):
        dest = self.root / folder
        dest.mkdir(exist_ok=True)
        for name in names:
            file = dest / (name + (".exe" if os.name == "nt" else ""))
            file.touch()
            file.chmod(0o755)
        return dest

    def settings(self, folder):
        conf = self.root / "conf"
        conf.mkdir(exist_ok=True)
        (conf / "settings.json").write_text(json.dumps({"media_tools_dir": str(folder)}),
                                            encoding="utf-8")

    def test_env_then_settings_then_path(self):
        env, cfg, path = [self.tools(x) for x in ("用户 工具", "configured", "from-path")]
        os.environ["PATH"] = str(path)
        self.assertEqual("PATH", resolve_tools(self.root).source)
        self.settings(cfg.name)
        self.assertEqual(cfg, Path(resolve_tools(self.root).ffprobe).parent)
        os.environ["SMARTCUT_FFMPEG_DIR"] = str(env)
        pair = resolve_tools(self.root)
        self.assertEqual(env, Path(pair.ffmpeg).parent)
        self.assertEqual(env, Path(pair.ffprobe).parent)

    def test_explicit_incomplete_pair_does_not_fall_back(self):
        os.environ["PATH"] = str(self.tools("from-path"))
        self.settings(self.tools("incomplete", ("ffmpeg",)))
        with self.assertRaisesRegex(MediaToolsError, "media_tools_dir"):
            resolve_tools(self.root)

    def test_path_does_not_mix_directories(self):
        os.environ["PATH"] = os.pathsep.join(str(self.tools(n, (n,))) for n in ("ffmpeg", "ffprobe"))
        with self.assertRaisesRegex(MediaToolsError, "ffprobe"):
            resolve_tools(self.root)

    def test_app_bin_is_used_before_path_without_explicit_setting(self):
        legacy = self.tools("bin")
        external = self.tools("from-path")
        os.environ["PATH"] = str(external)
        pair = resolve_tools(self.root)
        self.assertEqual("安装目录：bin", pair.source)
        self.assertEqual(legacy, Path(pair.ffmpeg).parent)

    def test_explicit_clear_removes_saved_override_but_keeps_app_bin(self):
        legacy = self.tools("bin")
        external = self.tools("from-path")
        os.environ["PATH"] = str(external)
        pair = resolve_tools(self.root, configured_dir="")
        self.assertEqual("安装目录：bin", pair.source)
        self.assertEqual(legacy, Path(pair.ffmpeg).parent)

    def test_unsaved_directory_including_clear_uses_effective_precedence(self):
        saved, draft, external = [self.tools(x) for x in ("saved", "new", "path")]
        os.environ["PATH"] = str(external)
        self.settings(saved)
        self.assertEqual(draft, Path(resolve_tools(self.root, configured_dir=str(draft)).ffmpeg).parent)
        self.assertEqual("PATH", resolve_tools(self.root, configured_dir="").source)
        os.environ["SMARTCUT_FFMPEG_DIR"] = str(saved)
        self.assertEqual(saved, Path(resolve_tools(self.root, configured_dir=str(draft)).ffprobe).parent)

    def test_probe_checks_both_binaries_and_does_not_report_mixed_versions_as_ready(self):
        pair_dir = self.tools("matched")
        self.settings(pair_dir)
        pair = resolve_tools(self.root)
        with patch("media_tools._describe", side_effect=["ffmpeg version 8.0", "ffprobe version 7.1"]):
            with self.assertRaisesRegex(MediaToolsError, "版本或库构建不一致"):
                tool_version(pair)
        with patch("media_tools._describe", side_effect=[
                "ffmpeg version 8.0", "ffprobe version 8.0",
                " V....D libx264  x264", " ... ass V->V\n ... subtitles V->V"]):
            report = describe_tools(self.root, configured_dir=str(pair_dir))
        for text in ("8.0", pair.ffmpeg, pair.ffprobe, "ASS 字幕烧录：有",
                     "SRT 字幕烧录：有", "libx264：有", "NVENC 编码器：无"):
            self.assertIn(text, report)

    def test_delivery_capabilities_require_libx264_and_ass(self):
        pair = resolve_tools(self.root, configured_dir=str(self.tools("complete")))
        with patch("media_tools._describe", side_effect=[
                " V....D libx264  x264", " ... ass V->V"]):
            capabilities = validate_delivery_capabilities(pair)
        self.assertIn("libx264", capabilities.encoders)
        self.assertIn("ass", capabilities.filters)

        for encoders, filters, missing in (
                (" V....D h264_nvenc  nvenc", " ... ass V->V", "libx264"),
                (" V....D libx264  x264", " ... subtitles V->V", "ass")):
            with self.subTest(missing=missing), \
                    patch("media_tools._describe", side_effect=[encoders, filters]):
                with self.assertRaisesRegex(MediaToolsError, missing):
                    validate_delivery_capabilities(pair)

    def test_filter_complex_file_option_supports_old_and_new_ffmpeg(self):
        class Result:
            returncode = 0
            stdout = ""
            stderr = ""

        with patch("media_tools.subprocess.run", return_value=Result()) as run:
            self.assertEqual("-/filter_complex", filter_complex_file_option(
                self.root / "new-ffmpeg"))
            self.assertEqual([os.path.normcase(os.path.realpath(
                self.root / "new-ffmpeg")), "-hide_banner", "-h", "full"],
                             run.call_args.args[0])

        Result.stdout = "Options:\n -filter_complex_script filename\n"
        with patch("media_tools.subprocess.run", return_value=Result()):
            self.assertEqual("-filter_complex_script", filter_complex_file_option(
                self.root / "legacy-ffmpeg"))
