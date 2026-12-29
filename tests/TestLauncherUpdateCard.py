"""Exercise the real SDK and Qt update worker without launching an EXE."""

import os
import re
import threading
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pyappify
from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtWidgets import QApplication
from ok.ui.qt.about.UpdateCard import UpdateCard

from src.launcher_compat import COMPATIBILITY_MESSAGE, UPDATE_APIS, configure_launcher_compatibility


class TestLauncherUpdateCard(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # The offscreen Qt plugin does not discover Windows fonts like the
        # normal desktop plugin. Use the system fonts just for these tests.
        fonts = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
        if os.name == "nt" and os.path.isdir(fonts):
            font_environment = patch.dict(os.environ, {"QT_QPA_FONTDIR": fonts})
            font_environment.start()
            cls.addClassCleanup(font_environment.stop)
        cls.app = QApplication.instance() or QApplication([])

    def run_update_check(self):
        card = UpdateCard("v1.2.72", pyappify, exit_event=threading.Event())
        results = []
        loop = QEventLoop()
        timeout = QTimer(loop)
        timeout.setSingleShot(True)
        timeout.timeout.connect(loop.quit)
        card._versions_loaded.connect(lambda result: (results.append(result), loop.quit()))
        QTimer.singleShot(0, card.check_for_updates)
        timeout.start(5000)
        loop.exec()
        timeout.stop()
        try:
            self.assertEqual(len(results), 1, "The update worker did not finish promptly")
            self.assertTrue(card.check_button.isEnabled())
            return results[0], card.status_label.text()
        finally:
            card.deleteLater()
            self.app.processEvents()

    def test_legacy_and_source_checks_report_error_without_starting_launcher(self):
        for version in ("1.1.6", "1.1.14", None):
            with self.subTest(version=version), \
                    patch.multiple(pyappify, **{name: getattr(pyappify, name) for name in UPDATE_APIS}), \
                    patch.object(pyappify, "pyappify_version", version), \
                    patch("subprocess.Popen") as launch:
                configure_launcher_compatibility(pyappify)
                # ok.util.logger.Logger delegates to logging.getLogger("ok").
                # Capture the real worker's expected exception, then verify it;
                # unrelated errors or missing error logs must still fail.
                with self.assertLogs("ok", level="ERROR") as captured:
                    (success, error), status = self.run_update_check()
                self.assertFalse(success)
                self.assertEqual(error, COMPATIBILITY_MESSAGE)
                self.assertIn(COMPATIBILITY_MESSAGE, status)
                self.assertEqual(len(captured.records), 1, captured.output)
                record = captured.records[0]
                self.assertEqual(record.levelname, "ERROR")
                self.assertEqual(record.threadName, "pyappify-update")
                self.assertRegex(
                    record.getMessage(),
                    r"^UpdateCard:pyappify\.get_version_list\(release_only=(?:True|False)\) failed: "
                    + re.escape(COMPATIBILITY_MESSAGE),
                )
                self.assertIn("RuntimeError: " + COMPATIBILITY_MESSAGE, record.getMessage())
                launch.assert_not_called()

    def test_supported_launcher_still_uses_real_sdk_protocol(self):
        versions = [{"version": "v1.2.72", "update_notes": []}]
        with patch.dict(os.environ), \
                patch.object(pyappify, "pyappify_version", "1.2.9"), \
                patch.object(pyappify.launcher, "_run_launcher_api", return_value=versions) as backend, \
                patch("subprocess.Popen") as launch:
            os.environ.pop("PYAPPIFY_PYTHON_TEST", None)
            configure_launcher_compatibility(pyappify)
            (success, response), _ = self.run_update_check()
            self.assertTrue(success)
            self.assertEqual(response, versions)
            self.assertEqual(backend.call_args.args[0],
                             ["--get-version-list", "--number-versions", "10", "--release-only", "true"])
            launch.assert_not_called()


if __name__ == "__main__":
    unittest.main()
