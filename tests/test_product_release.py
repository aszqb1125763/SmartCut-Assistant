# -*- coding: utf-8 -*-
"""Fast offline checks for product metadata, docs and installer packaging."""
from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

import installer
import release_policy
import product_info


ROOT = Path(__file__).resolve().parents[1]


def _load_target_installer():
    spec = importlib.util.spec_from_file_location(
        "smartcut_target_installer", ROOT / "安装器.py")
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def _make_target_package(root, module):
    import release_policy as policy
    required = sorted(set(module.REQUIRED_PROGRAM_FILES) | policy.ASSETS | {"conf/autocut.json"})
    for name in required:
        dst = root / name
        dst.parent.mkdir(parents=True, exist_ok=True)
        if name in policy.ASSETS:
            shutil.copyfile(ROOT / name, dst)
        else:
            dst.write_text("fixture", encoding="utf-8")
    rules = policy.inventory(ROOT)
    rules["files"] = required
    (root / policy.INVENTORY).write_text(json.dumps(rules), encoding="utf-8")


class ProductReleaseTests(unittest.TestCase):
    def test_product_metadata_is_canonical(self):
        self.assertEqual("SmartCut 智能剪辑助手", product_info.PRODUCT_NAME)
        self.assertEqual("SmartCutAssistant", product_info.PRODUCT_ID)
        self.assertRegex(product_info.VERSION, r"^\d+\.\d+\.\d+$")
        self.assertIn("瓜子神教大主教", product_info.COPYRIGHT)
        self.assertIn("不无聊的子枫哥", product_info.COPYRIGHT)
        self.assertNotIn("DeepSeek", product_info.COPYRIGHT)
        self.assertNotIn("Codex", product_info.COPYRIGHT)

    def test_required_docs_and_tutorial_targets_exist(self):
        required = (
            "README.md", "NOTICE.md", "THIRD_PARTY_NOTICES.md",
            "RELEASE_CHECKLIST.md", "docs/安装指南.md", "docs/Premiere插件.md",
            "docs/API模型.md", "docs/字幕与工程.md", "docs/故障排查.md",
            "docs/开发与构建.md", "docs/使用指南.md", "docs/功能清单.md",
        )
        for relative in required:
            self.assertTrue((ROOT / relative).is_file(), relative)

        for relative in ("README.md", "NOTICE.md", "docs/开发与构建.md",
                         "docs/使用指南.md", "docs/功能清单.md"):
            text = (ROOT / relative).read_text(encoding="utf-8")
            for target in re.findall(r"\[[^]]+\]\(([^)#]+)(?:#[^)]+)?\)", text):
                if re.match(r"^[a-z]+://", target, re.I):
                    continue
                self.assertTrue((ROOT / relative).parent.joinpath(target).resolve().exists(),
                                "%s -> %s" % (relative, target))

        public_files = set(release_policy.inventory(ROOT)["files"])
        for relative in ("README.md", "NOTICE.md", "docs/开发与构建.md",
                         "docs/使用指南.md", "docs/功能清单.md"):
            text = (ROOT / relative).read_text(encoding="utf-8")
            for target in re.findall(r"\[[^]]+\]\(([^)#]+)(?:#[^)]+)?\)", text):
                if re.match(r"^[a-z]+://", target, re.I):
                    continue
                path = (ROOT / relative).parent.joinpath(target).resolve()
                member = path.relative_to(ROOT).as_posix()
                self.assertTrue(path.exists(), "%s -> %s" % (relative, target))
                self.assertTrue(
                    member in public_files or any(
                        item.startswith(member.rstrip("/") + "/") for item in public_files),
                    "%s links to %s which is absent from the public release" % (relative, member))

    def test_ui_has_real_tutorial_and_subtitle_actions(self):
        import ast
        window = (ROOT / "ui" / "main.py").read_text(encoding="utf-8")
        actions = (ROOT / "ui" / "index_actions.py").read_text(encoding="utf-8")
        self.assertIn('actions.quick_sub(self, "srt")', window)
        self.assertIn('actions.quick_sub(self, "ass")', window)
        self.assertIn("sd.write_srt", actions)
        self.assertIn("sd.write_ass", actions)
        for filename in ("ui/cards.py", "ui/autoedit.py", "autoedit_gui.py"):
            tree = ast.parse((ROOT / filename).read_text(encoding="utf-8"))
            self.assertFalse(any(isinstance(n, ast.ClassDef) and "MainWindow" in n.name
                                 for n in ast.walk(tree)), filename)

    def test_runtime_requirements_cover_imported_optional_features(self):
        text = (ROOT / "requirements.txt").read_text(encoding="utf-8").lower()
        for package in ("opencc-python-reimplemented", "rapidocr-onnxruntime",
                        "onnxruntime", "pillow", "pyclipper", "shapely"):
            self.assertIn(package, text)
        self.assertNotIn("pyinstaller", text)
        self.assertNotIn("pyinstaller", (ROOT / "requirements-dev.txt").read_text(
            encoding="utf-8").lower())

    def test_missing_command_returns_diagnostic_instead_of_crashing(self):
        result = installer.run(["__smartcut_missing_command_1b9f2c__"])
        self.assertEqual(127, result.returncode)
        self.assertTrue(result.stderr)

    def test_no_python_launcher_or_path_candidate_is_handled(self):
        missing = subprocess.CompletedProcess([], 127, "", "not found")
        with mock.patch.object(installer, "run", return_value=missing), \
                mock.patch.object(installer, "python_is_usable", return_value=None), \
                mock.patch.object(installer.glob, "glob", return_value=[]), \
                mock.patch.object(installer.shutil, "which", return_value=None):
            self.assertEqual((None, "未找到"), installer.find_base_python())

    def test_missing_winget_gives_manual_install_hint(self):
        with mock.patch.object(installer.subprocess, "run", side_effect=FileNotFoundError("winget")), \
                mock.patch.object(installer, "log") as log:
            self.assertIsNone(installer.install_python_312())
        output = "\n".join(str(call.args[0]) for call in log.call_args_list if call.args)
        self.assertIn("https://www.python.org/downloads/", output)

    def test_requirements_change_invalidates_install_stamp(self):
        with tempfile.TemporaryDirectory() as temp:
            req = Path(temp) / "requirements.txt"
            stamp = Path(temp) / "requirements.sha256"
            req.write_text("numpy>=1.26\n", encoding="utf-8")
            with mock.patch.object(installer, "REQ_FILE", str(req)), \
                    mock.patch.object(installer, "DEPS_STAMP", str(stamp)), \
                    mock.patch.object(installer, "deps_ok", return_value=True):
                self.assertFalse(installer.dependencies_current())
                stamp.write_text(installer.requirements_digest(), encoding="ascii")
                self.assertTrue(installer.dependencies_current())
                req.write_text("numpy>=1.26\nopencc-python-reimplemented\n", encoding="utf-8")
                self.assertFalse(installer.dependencies_current())

    def test_repeated_dependency_setup_skips_network(self):
        with mock.patch.object(installer.os.path, "isfile", return_value=True), \
                mock.patch.object(installer, "dependencies_current", return_value=True), \
                mock.patch.object(installer, "run") as run, \
                mock.patch.object(installer, "log"):
            self.assertTrue(installer.ensure_deps())
            run.assert_not_called()

    def test_missing_requirements_stops_before_pip(self):
        with mock.patch.object(installer.os.path, "isfile", return_value=False), \
                mock.patch.object(installer, "run") as run, \
                mock.patch.object(installer, "log"):
            self.assertFalse(installer.ensure_deps())
            run.assert_not_called()

    def test_source_installer_copies_only_declared_sources_and_preserves_user_data(self):
        module = _load_target_installer()
        with tempfile.TemporaryDirectory() as temp:
            source, target = Path(temp, "source"), Path(temp, "installed")
            _make_target_package(source, module)
            for rel in ("bin/ffmpeg.exe", "dist/av.whl", "cache.bin", "conf/settings.json"):
                path = source / rel
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b"private")
            (target / "conf").mkdir(parents=True)
            (target / "conf/settings.json").write_text("keep", encoding="utf-8")
            (target / "智能剪辑助手.exe").write_bytes(b"old")
            with mock.patch.object(module, "BASE", str(source)):
                self.assertEqual(0, module.install(str(target), do_setup=False, force=True,
                                                   progress=lambda *_: None))
            self.assertFalse((target / "bin").exists())
            self.assertFalse((target / "dist").exists())
            self.assertFalse((target / "cache.bin").exists())
            self.assertEqual("keep", (target / "conf/settings.json").read_text(encoding="utf-8"))
            self.assertEqual(b"old", next(target.glob("_安装备份_*/智能剪辑助手.exe")).read_bytes())

    def test_failed_source_activation_restores_old_files(self):
        module = _load_target_installer()
        with tempfile.TemporaryDirectory() as temp:
            source, target = Path(temp, "source"), Path(temp, "installed")
            _make_target_package(source, module)
            target.mkdir()
            (target / "app_main.py").write_text("old", encoding="utf-8")
            original = os.replace
            def fail(src, dst):
                if "_安装暂存_" in str(src) and Path(dst).name == "index.py":
                    raise OSError("locked")
                return original(src, dst)
            with mock.patch.object(module, "BASE", str(source)), mock.patch.object(os, "replace", side_effect=fail):
                self.assertEqual(1, module.install(str(target), do_setup=False, force=True,
                                                   progress=lambda *_: None))
            self.assertEqual("old", (target / "app_main.py").read_text(encoding="utf-8"))

    def test_incomplete_package_does_not_create_target(self):
        module = _load_target_installer()
        with tempfile.TemporaryDirectory() as temp:
            target = Path(temp) / "installation"
            with mock.patch.object(module, "BASE", temp):
                result = module.install(str(target), progress=lambda *_: None)
            self.assertEqual(1, result)
            self.assertFalse(target.exists())

    def test_release_manifest_contains_docs_and_clean_settings(self):
        import make_release
        self.assertEqual(product_info.PRODUCT_ID, make_release.NAME)
        self.assertEqual(product_info.VERSION, make_release.RELEASE_VERSION)
        clean_settings = json.loads(make_release.CLEAN_CONF["conf/settings.json"])
        self.assertEqual("large-v3", clean_settings["model"])
        files = set(release_policy.inventory(ROOT)["files"])
        self.assertTrue(all((ROOT / name).is_file() for name in files))
        required = {
            "README.md", "NOTICE.md", "THIRD_PARTY_NOTICES.md", "LICENSE",
            "RELEASE_CHECKLIST.md", "RELEASE_NOTES.md", "CHANGELOG.md", "CONTRIBUTING.md",
            "CODE_OF_CONDUCT.md", "SECURITY.md", "OPEN_SOURCE_DECISIONS.md", "requirements.txt",
            "requirements.lock", "SBOM.cdx.json", "LICENSES/manifest.json", "setup_windows.ps1",
            "build_tools/generate_compliance.py", "constraints-runtime.txt", "启动SmartCut.bat",
        }
        self.assertFalse(required - files, sorted(required - files))
        public_kb = tuple(sorted(name.removeprefix("kb/") for name in files if name.startswith("kb/")))
        self.assertEqual(
            tuple("%02d_%s.txt" % item for item in (
                (1, "模组名"), (2, "机器设备"), (3, "材料化学"),
                (4, "游戏机制"), (5, "口头语"), (6, "化学元素"),
                (7, "单位与符号"), (8, "物理工程"),
                (9, "电学与电子"), (10, "计算机与信息"),
            )),
            public_kb,
        )
        for private in ("mods_terms.json", "mods_hint.txt", "术语_全量.txt",
                        "术语_键值.json", "术语_统计.txt"):
            self.assertNotIn(private, public_kb)
        for private in ("conf/settings.json", "conf/llm.json"):
            self.assertNotIn(private, files)
        for required_runtime in (
            "conf/editor_model.json", "conf/decision.json", "conf/coords_matrix.json",
            "conf/spec_manifest.json", "conf/asr_terms.txt", "conf/subtitle_styles.json",
        ):
            self.assertIn(required_runtime, files)

    def test_public_release_gates_require_legal_metadata(self):
        import make_release
        with tempfile.TemporaryDirectory() as temp:
            issues = make_release.publication_metadata_issues(base=temp)
            self.assertTrue(any("LICENSE" in issue for issue in issues))
            self.assertTrue(any("SBOM" in issue for issue in issues))
            self.assertTrue(any("requirements.lock" in issue for issue in issues))
            self.assertTrue(any("LICENSES/manifest.json" in issue for issue in issues))

            root = Path(temp)
            (root / "LICENSE").write_text("approved licence text " * 4,
                                           encoding="utf-8")
            (root / "LICENSES").mkdir()
            (root / "LICENSES/example.txt").write_text(
                "example dependency licence", encoding="utf-8")
            (root / "LICENSES/manifest.json").write_text(
                '{"complete":true,"components":[{"name":"example",'
                '"license_files":["LICENSES/example.txt"]}]}',
                encoding="utf-8")
            (root / "SBOM.cdx.json").write_text(
                '{"bomFormat":"CycloneDX","specVersion":"1.6",'
                '"components":[{"name":"example","version":"1"}]}',
                encoding="utf-8")
            (root / "requirements.lock").write_text(
                "example==1.0  # installed-metadata-sha256=test\n",
                encoding="utf-8")
            self.assertEqual(
                [], make_release.publication_metadata_issues(base=temp))

    def test_release_privacy_scan_blocks_private_paths_and_real_keys(self):
        import make_release
        fake_openai_key = "".join((
            "s", "k", "-", "abcdefghijklmnopqrstuvwxyz012345"))
        findings = make_release.audit_text_for_private_data(
            'mods=E:\\\\CurseForge\\\\Instances\\\\private\n'
            'token=' + fake_openai_key, "kb/private.txt")
        self.assertTrue(any("绝对路径" in finding for finding in findings))
        self.assertTrue(any("密钥" in finding for finding in findings))
        safe = make_release.audit_text_for_private_data(
            r"示例：D:\\录像 --out D:\\索引；系统位于 C:\\Windows",
            "docs/example.md")
        self.assertEqual([], safe)

    def test_failed_verification_preserves_previous_release_and_removes_stage(self):
        import make_release
        with tempfile.TemporaryDirectory() as temp:
            dist = Path(temp)
            archive = dist / ("%s_v%s.zip" % (make_release.NAME, product_info.VERSION))
            checksum = Path(str(archive) + ".sha256")
            archive.write_bytes(b"previous archive")
            checksum.write_bytes(b"previous digest")
            with mock.patch.object(make_release, "package_contents", return_value={"example": b"new"}), \
                    mock.patch.object(make_release, "verify_archive", side_effect=ValueError("bad ZIP")):
                self.assertEqual(4, make_release.main(["--output", temp]))
            self.assertEqual(b"previous archive", archive.read_bytes())
            self.assertEqual(b"previous digest", checksum.read_bytes())
            self.assertEqual({archive, checksum}, set(dist.iterdir()))

    def test_release_writes_verifiable_sha256_sidecar(self):
        import hashlib
        import make_release
        with tempfile.TemporaryDirectory() as temp:
            archive = Path(temp) / ("SmartCutAssistant_v%s.zip" % product_info.VERSION)
            archive.write_bytes(b"smartcut-release")
            checksum = Path(make_release.write_sha256(str(archive)))
            expected = hashlib.sha256(b"smartcut-release").hexdigest()
            self.assertEqual(
                "%s  %s\n" % (expected, archive.name),
                checksum.read_text(encoding="ascii"),
            )

    def test_release_policy_rejects_nested_archives_and_renamed_dlls(self):
        import release_policy
        rules = release_policy.inventory(ROOT)
        for name, data in (("deps/av.whl", b"bytes"), ("docs/example.md", b"MZ..."),
                           ("docs/help.txt", b"PK" + bytes([3, 4])), ("libavcodec.so.60", b"x")):
            with self.subTest(name=name), self.assertRaises(ValueError):
                release_policy.check_member(name, data, rules)

    @unittest.skipUnless(os.name == "nt", "PowerShell bootstrap is Windows-only")
    def test_bootstrap_with_empty_path_and_no_python_is_non_destructive(self):
        powershell = shutil.which("powershell")
        if not powershell:
            self.skipTest("PowerShell not installed")
        setup = str(ROOT / "setup_windows.ps1").replace("'", "''")
        code = (
            "[Console]::OutputEncoding=[Text.UTF8Encoding]::new();"
            "function Get-Command { param($Name) return $null };"
            "function Test-Path { param($LiteralPath,$PathType) "
            "return [bool]($LiteralPath -match "
            "'(installer.py|product_info.py|requirements.txt|constraints-runtime.txt|"
            "app_main.py|media_tools.py|state_store.py|启动SmartCut.bat|__init__.py|decision.json|coords_matrix.json|"
            "spec_manifest.json|editor_model.json)$') };"
            "$env:PATH=''; & '" + setup + "' -Check; exit $LASTEXITCODE"
        )
        result = subprocess.run([powershell, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", code],
                                capture_output=True, encoding="utf-8", errors="replace", timeout=20)
        self.assertEqual(2, result.returncode, result.stderr)
        self.assertIn("https://www.python.org/downloads/windows/", result.stdout)
        self.assertIn("没有安装 Python", result.stdout)

    @unittest.skipUnless(os.name == "nt", "PowerShell bootstrap is Windows-only")
    def test_bootstrap_falls_back_when_py_lacks_312(self):
        powershell = shutil.which("powershell")
        if not powershell:
            self.skipTest("PowerShell not installed")
        setup = str(ROOT / "setup_windows.ps1").replace("'", "''")
        watched = [ROOT / name for name in (".venv", "bin", "models")]
        before = [path.exists() for path in watched]
        with tempfile.TemporaryDirectory() as temp:
            tools = Path(temp)
            (tools / "py.cmd").write_text(
                "@echo off\n"
                ">&2 echo No suitable Python runtime found\n"
                "exit /b 103\n",
                encoding="utf-8",
            )
            (tools / "python.cmd").write_text(
                "@echo off\n"
                "if \"%~1\"==\"-c\" exit /b 0\n"
                "echo FAKE_PYTHON_FALLBACK_OK\n"
                "exit /b 0\n",
                encoding="utf-8",
            )
            fake_path = str(tools).replace("'", "''")
            code = (
                "[Console]::OutputEncoding=[Text.UTF8Encoding]::new();"
                "$env:PATH='" + fake_path + "';"
                "& '" + setup + "' -Check; exit $LASTEXITCODE"
            )
            result = subprocess.run(
                [powershell, "-NoProfile", "-NonInteractive",
                 "-ExecutionPolicy", "Bypass", "-Command", code],
                capture_output=True, encoding="utf-8", errors="replace",
                timeout=20,
            )
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        self.assertIn("FAKE_PYTHON_FALLBACK_OK", result.stdout)
        self.assertNotIn("NativeCommandError", result.stderr)
        self.assertEqual(before, [path.exists() for path in watched])

    @unittest.skipUnless(os.name == "nt", "PowerShell bootstrap is Windows-only")
    def test_bootstrap_incomplete_package_stops_before_python_lookup(self):
        powershell = shutil.which("powershell")
        if not powershell:
            self.skipTest("PowerShell not installed")
        setup = str(ROOT / "setup_windows.ps1").replace("'", "''")
        code = (
            "[Console]::OutputEncoding=[Text.UTF8Encoding]::new();"
            "function Test-Path { param($LiteralPath,$PathType) return $false };"
            "function Get-Command { throw 'must not look up commands for incomplete package' };"
            "& '" + setup + "' -Check; exit $LASTEXITCODE"
        )
        result = subprocess.run([powershell, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", code],
                                capture_output=True, encoding="utf-8", errors="replace", timeout=20)
        self.assertEqual(2, result.returncode, result.stderr)
        self.assertIn("安装包不完整", result.stdout)
        self.assertNotIn("must not look up", result.stderr)

    def test_removed_noop_cli_options(self):
        source = (ROOT / "autocut.py").read_text(encoding="utf-8")
        self.assertNotIn('add_argument("--ratio"', source)
        self.assertNotIn('add_argument("--target-min"', source)
        self.assertIn('add_argument("--keep-percent"', source)


if __name__ == "__main__":
    unittest.main()
