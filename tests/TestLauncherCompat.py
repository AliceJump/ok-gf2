"""Startup regression tests: no GUI, game process or installed framework needed."""

import contextlib
import io
import json
import os
import runpy
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from src.launcher_compat import (
    configure_launcher_compatibility,
    reject_launcher_command,
    supports_launcher_api,
)

ROOT = Path(__file__).resolve().parents[1]
ENTRIES = ("main.py", "main_debug.py", "main_direct_ml.py", "main_direct_ml_debug.py")


class TestLauncherCompat(unittest.TestCase):
    def test_offline_package_has_no_managed_update_api(self):
        backend = Mock(side_effect=AssertionError("Offline package must not start an updater"))
        sdk = types.SimpleNamespace(
            pyappify_version="1.2.3",
            get_version_list=backend,
            get_versions=backend,
            update_to_version=backend,
            create_shortcut=backend,
        )
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("OK_DISABLE_PYAPPIFY", None)
            configure_launcher_compatibility(sdk, local_package=True)
            self.assertEqual(os.environ.get("OK_DISABLE_PYAPPIFY"), "1")
        self.assertIsNone(sdk.get_version_list)
        self.assertIsNone(sdk.get_versions)
        self.assertIsNone(sdk.update_to_version)
        self.assertIsNone(sdk.create_shortcut)
        backend.assert_not_called()

    def test_old_or_unknown_launcher_never_calls_update_backend(self):
        for version in (None, "", "1.1.6", "1.1.14", "1.1.15-beta", "unknown"):
            with self.subTest(version=version):
                backend = Mock(side_effect=AssertionError("Must not launch an EXE"))
                sdk = types.SimpleNamespace(
                    pyappify_version=version,
                    get_version_list=backend, get_versions=backend, update_to_version=backend,
                )
                configure_launcher_compatibility(sdk)
                for operation, args in (
                    (sdk.get_version_list, ()), (sdk.get_versions, ()),
                    (sdk.update_to_version, ("v1.2.72",)),
                ):
                    with self.assertRaisesRegex(RuntimeError, "1.1.15"):
                        operation(*args)
                backend.assert_not_called()

    def test_compatible_launcher_keeps_update_api_and_arguments(self):
        for version in ("1.1.15", "v1.1.15", "1.1.16", "1.2.0", "2.0.0"):
            with self.subTest(version=version):
                get_versions = Mock(return_value=[{"version": "v1.2.72"}])
                update = Mock(return_value={"updated": True})
                sdk = types.SimpleNamespace(
                    pyappify_version=version, get_version_list=get_versions,
                    get_versions=get_versions, update_to_version=update,
                )
                configure_launcher_compatibility(sdk)
                self.assertEqual(sdk.get_version_list(release_only=True), [{"version": "v1.2.72"}])
                get_versions.assert_called_once_with(release_only=True)
                self.assertEqual(sdk.update_to_version("v1.2.72"), {"updated": True})
                update.assert_called_once_with("v1.2.72")

    def test_python_sdk_version_is_not_the_launcher_version(self):
        sdk = types.SimpleNamespace(__version__="9.0.0", get_version_list=Mock())
        configure_launcher_compatibility(sdk)
        with self.assertRaises(RuntimeError):
            sdk.get_version_list()

    def test_older_sdk_without_update_api_stays_supported(self):
        sdk = types.SimpleNamespace(pyappify_version="1.1.6", show_pyappify=Mock())
        configure_launcher_compatibility(sdk)
        self.assertFalse(hasattr(sdk, "get_version_list"))
        sdk.show_pyappify()
        sdk.show_pyappify.assert_called_once_with()

    def test_version_parser_rejects_nonstable_or_malformed_versions(self):
        for version in (None, 115, "1.1", "1.1.15.0", "1.1.15-rc1", "1.1.15junk"):
            with self.subTest(version=version):
                self.assertFalse(supports_launcher_api(version))

    def test_app_task_and_script_arguments_pass_through(self):
        for arguments in ([], ["-t", "1", "-e"], ["--task", "2", "--exit"], ["daily.okscript"]):
            with self.subTest(arguments=arguments):
                original = arguments.copy()
                self.assertIsNone(reject_launcher_command(arguments))
                self.assertEqual(arguments, original)

    def test_misrouted_commands_return_error_without_framework_import(self):
        for entry in ENTRIES:
            for command in ("--get-version-list", "--update-to-version=v1.2.72"):
                with self.subTest(entry=entry, command=command), tempfile.TemporaryDirectory() as directory:
                    response = Path(directory) / "pyappify-response-test.json"
                    # -S excludes site-packages: even importing ok/pyappify here
                    # would fail, so this proves the guard runs before them.
                    result = subprocess.run(
                        [sys.executable, "-S", str(ROOT / entry), command,
                         "--response-file", str(response)],
                        cwd=directory, capture_output=True, timeout=10,
                    )
                    self.assertEqual(result.returncode, 2, result.stderr)
                    self.assertIn("1.1.15", json.loads(response.read_text(encoding="utf-8"))["error"])
                    self.assertNotIn(b"Traceback", result.stderr)
                    self.assertEqual(list(Path(directory).iterdir()), [response])

    def test_response_flag_alone_and_cli_aliases_are_rejected(self):
        with tempfile.TemporaryDirectory() as directory, contextlib.redirect_stderr(io.StringIO()):
            for flag in ("--response-file", "--response_file"):
                response = Path(directory) / (flag + ".json")
                self.assertEqual(reject_launcher_command([f"{flag}={response}"]), 2)
                self.assertIn("error", json.loads(response.read_text(encoding="utf-8")))
            for flag in ("--get_version_list", "--update_to_version"):
                self.assertEqual(reject_launcher_command([flag]), 2)

    def test_invalid_response_path_and_missing_stderr_still_exit(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(sys, "stderr", None):
            for arguments in (
                ["--response-file"], ["--response-file", "--get-version-list"],
                ["--response-file="], ["--response-file", directory],
                ["--response-file", str(Path(directory) / "missing" / "response.json")],
                ["--response-file", "\x00"],
            ):
                with self.subTest(arguments=arguments):
                    self.assertEqual(reject_launcher_command(arguments), 2)

    def test_response_never_overwrites_existing_file(self):
        with tempfile.TemporaryDirectory() as directory, contextlib.redirect_stderr(io.StringIO()):
            existing = Path(directory) / "configs.json"
            existing.write_text("preserve me", encoding="utf-8")
            self.assertEqual(reject_launcher_command(["--response-file", str(existing)]), 2)
            self.assertEqual(existing.read_text(encoding="utf-8"), "preserve me")

    def test_normal_entries_preserve_task_args_and_modes(self):
        for entry in ENTRIES:
            with self.subTest(entry=entry):
                config = {"ocr": {"params": {"use_openvino": True}}}
                sdk = types.ModuleType("pyappify")
                sdk.pyappify_version = "1.1.6"
                sdk.get_version_list = Mock(side_effect=AssertionError("Must not launch an EXE"))
                framework = types.ModuleType("ok")
                framework.OK = Mock()
                config_module = types.ModuleType("src.config")
                config_module.config = config
                arguments = [str(ROOT / entry), "-t", "1", "-e", "daily.okscript"]
                with patch.dict(sys.modules, {"pyappify": sdk, "ok": framework, "src.config": config_module}), \
                        patch.object(sys, "argv", arguments), \
                        patch('src.tasks.daily.config_migration.migrate_daily_configs') as migrate:
                    runpy.run_path(str(ROOT / entry), run_name="__main__")
                    self.assertEqual(sys.argv, arguments)
                migrate.assert_called_once_with('configs')
                framework.OK.assert_called_once_with(config)
                framework.OK.return_value.start.assert_called_once_with()
                self.assertEqual(config.get("debug", False), "debug" in entry)
                if "direct_ml" in entry:
                    self.assertEqual(config["profile_name"], "direct-ml")
                with self.assertRaises(RuntimeError):
                    sdk.get_version_list()


if __name__ == "__main__":
    unittest.main()
