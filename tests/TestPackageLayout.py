"""Exercise package relocation using small real directories, without building an app."""

import importlib.util
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from scripts import build_package


CHECKER_SPEC = importlib.util.spec_from_file_location(
    "tested_package_checker", Path(__file__).resolve().parents[1] / "packaging" / "package_check.py")
package_check = importlib.util.module_from_spec(CHECKER_SPEC)
CHECKER_SPEC.loader.exec_module(package_check)


class TestPackageDailyHierarchy(unittest.TestCase):
    def setUp(self):
        from src.tasks.daily.defaults import DAILY_MODULE_DEFAULTS
        self.defaults = DAILY_MODULE_DEFAULTS
        # Model card identity without starting Qt, capture, or any task executor.
        self.classes = {
            name: type(name, (), {"__module__": f"src.tasks.daily.{name}"})
            for name in self.defaults
        }
        self.main = SimpleNamespace(task=self.classes["DailyRoutineTask"]())
        self.children = [SimpleNamespace(task=task_class())
                         for name, task_class in self.classes.items() if name != "DailyRoutineTask"]
        self.options = [name for name in self.defaults["DailyRoutineTask"]
                        if name != "自动切换账号"]
        self.main.task.modules = [(f"module_{i}", option, type(card.task))
                                  for i, (option, card) in enumerate(zip(self.options, self.children))]
        self.others = [SimpleNamespace(task=type("ClearMapTask", (), {})())]
        self.registrations = [(task_class.__module__, name) for name, task_class in self.classes.items()]
        self.layout = SimpleNamespace(ordered_cards=lambda: (self.main, self.children, self.others))

    def check(self):
        package_check.check_daily_task_hierarchy(self.layout, self.registrations, self.defaults)

    def test_current_eight_module_tree_and_default_cards_are_accepted(self):
        self.assertEqual(len(self.children), 8)
        self.assertTrue(self.defaults["DailyRoutineTask"]["限时活动签到"])
        self.assertTrue(self.defaults["DailyRoutineTask"]["周常任务"])
        self.assertFalse(self.defaults["DailyRoutineTask"]["社区与官网签到"])
        self.assertFalse(self.defaults["DailyRoutineTask"]["邮件与免费礼包"])
        self.check()

    def test_actual_registered_daily_classes_match_the_defaults_and_main_module_order(self):
        from src.config import config
        from src.tasks.daily.DailyRoutineTask import DailyRoutineTask
        self.main = SimpleNamespace(task=object.__new__(DailyRoutineTask))
        self.children = [SimpleNamespace(task=object.__new__(task_class))
                         for _, _, task_class in DailyRoutineTask.modules]
        self.registrations = config["onetime_tasks"]
        self.check()

    def test_account_switch_is_a_main_option_without_an_extra_task_card(self):
        self.assertIs(self.defaults["DailyRoutineTask"]["自动切换账号"], True)
        self.assertNotIn("自动切换账号", self.options)
        self.check()

    def test_unknown_non_module_setting_is_not_silently_exempted(self):
        self.defaults = {**self.defaults, "DailyRoutineTask": {
            **self.defaults["DailyRoutineTask"], "unknown_option": True}}
        with self.assertRaisesRegex(RuntimeError, "switches"):
            self.check()

    def test_future_module_is_accepted_when_all_configuration_and_cards_include_it(self):
        task_class = type("FutureTask", (), {"__module__": "src.tasks.daily.FutureTask"})
        self.defaults = {**self.defaults, "FutureTask": {},
                         "DailyRoutineTask": {**self.defaults["DailyRoutineTask"], "future": False}}
        self.registrations.append((task_class.__module__, task_class.__name__))
        self.main.task.modules.append(("future", "future", task_class))
        self.children.append(SimpleNamespace(task=task_class()))
        self.check()

    def test_old_five_card_tree_is_rejected(self):
        self.children = self.children[:5]
        with self.assertRaisesRegex(RuntimeError, "child cards"):
            self.check()

    def test_duplicate_child_cannot_replace_missing_child_with_same_card_count(self):
        self.children[-1] = self.children[0]
        with self.assertRaisesRegex(RuntimeError, "child cards"):
            self.check()

    def test_reordered_children_are_rejected(self):
        self.children.reverse()
        with self.assertRaisesRegex(RuntimeError, "child cards"):
            self.check()

    def test_duplicate_main_in_other_tasks_is_rejected(self):
        self.others.append(SimpleNamespace(task=self.classes["DailyRoutineTask"]()))
        with self.assertRaisesRegex(RuntimeError, "outside the main task hierarchy"):
            self.check()

    def test_missing_main_is_rejected(self):
        self.main = None
        with self.assertRaisesRegex(RuntimeError, "missing its main task"):
            self.check()

    def test_missing_registration_is_rejected(self):
        self.registrations.pop()
        with self.assertRaisesRegex(RuntimeError, "registrations"):
            self.check()

    def test_wrong_registered_class_module_is_rejected(self):
        module, name = self.registrations[-1]
        self.registrations[-1] = (module + "Wrong", name)
        with self.assertRaisesRegex(RuntimeError, "registered task classes"):
            self.check()

    def test_main_module_list_cannot_omit_a_configured_module(self):
        self.main.task.modules.pop()
        with self.assertRaisesRegex(RuntimeError, "every configured module"):
            self.check()

    def test_duplicate_switch_cannot_replace_a_configured_switch(self):
        module_id, _, task_class = self.main.task.modules[-1]
        self.main.task.modules[-1] = (module_id, self.options[0], task_class)
        with self.assertRaisesRegex(RuntimeError, "switches"):
            self.check()


class TestPackageLayout(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="ok-gf2 package ")
        self.addCleanup(temporary.cleanup)
        self.sandbox = Path(temporary.name)
        self.root = self.sandbox / "fork"
        self.work = self.root / "build" / "package-test"
        self.stage = self.work / "ok-gf2-fork-1.2.72.3-win-x64"
        self.destination = self.root / "dist" / self.stage.name
        self.stage.mkdir(parents=True)
        self.destination.parent.mkdir(parents=True)
        root_patch = patch.object(build_package, "ROOT", self.root)
        root_patch.start()
        self.addCleanup(root_patch.stop)

    @staticmethod
    def write(root, relative, content):
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        return path

    @staticmethod
    def files(root):
        return {path.relative_to(root).as_posix(): path.read_bytes()
                for path in root.rglob("*") if path.is_file()}

    def test_move_preserves_package_layout_and_user_files_without_an_extra_copy(self):
        manifest = {"version": "1.2.72.3", "update_mode": "offline"}
        contents = {
            "ok-gf2.exe": b"launcher placeholder",
            "runtime/python.exe": b"python placeholder",
            "runtime/Lib/site-packages/ok/__init__.py": b"# bundled framework\n",
            "app/main.py": b"# application entry\n",
            "app/src/config.py": b'version = "v1.2.72.3"\n',
            "app/assets/coco_annotations.json": b'{"images": [], "annotations": []}',
            "build-info.json": json.dumps(manifest).encode(),
            "app/configs/settings.json": '{"保留用户设置": true}'.encode("utf-8"),
            "app/screenshots/user image.png": b"user screenshot placeholder",
            "logs/user.log": b"previous user log\n",
        }
        for name, data in contents.items():
            self.write(self.stage, name, data)
        (self.stage / "app" / "configs" / "empty user folder").mkdir()
        evidence = self.write(self.work, "self-test-logs/launcher.log", b"build evidence\n")
        previous_package = self.write(self.root / "dist", "previous-package/user.txt", b"keep previous package")

        build_package.move_portable(self.stage, self.destination)

        self.assertFalse(self.stage.exists(), "The large staging runtime should not remain as a duplicate")
        self.assertEqual(self.files(self.destination), contents)
        self.assertTrue((self.destination / "app" / "configs" / "empty user folder").is_dir())
        self.assertFalse((self.destination / self.stage.name).exists(), "Do not nest the package inside itself")
        self.assertEqual(json.loads((self.destination / "build-info.json").read_text()), manifest)
        self.assertEqual(evidence.read_bytes(), b"build evidence\n")
        self.assertEqual(previous_package.read_bytes(), b"keep previous package")

    def test_existing_destination_is_never_overwritten(self):
        self.write(self.stage, "app/main.py", b"new application")
        for kind in ("directory", "file"):
            with self.subTest(kind=kind):
                destination = self.destination.with_name(self.destination.name + "-" + kind)
                if kind == "directory":
                    existing = self.write(destination, "app/configs/settings.json", b"existing user settings")
                else:
                    existing = destination
                    existing.write_bytes(b"existing user settings")
                with self.assertRaises(FileExistsError):
                    build_package.move_portable(self.stage, destination)
                self.assertEqual(existing.read_bytes(), b"existing user settings")
                self.assertEqual(self.files(self.stage), {"app/main.py": b"new application"})

    def test_source_outside_build_is_rejected_without_moving_it(self):
        for name in ("outside-package", "fork/build-backup/package"):
            with self.subTest(source=name):
                source = self.sandbox / name
                self.write(source, "user.txt", b"do not move")
                with self.assertRaises(ValueError):
                    build_package.move_portable(source, self.destination)
                self.assertEqual(self.files(source), {"user.txt": b"do not move"})
                self.assertFalse(self.destination.exists())
        with self.assertRaises(ValueError):
            build_package.move_portable(self.root / "build", self.destination)
        self.assertTrue(self.stage.is_dir(), "The build root itself must never be relocated")

    def test_destination_outside_dist_or_below_another_package_is_rejected(self):
        self.write(self.stage, "app/configs/settings.json", b"user settings")
        for destination in (
            self.sandbox / "outside-package",
            self.root / "dist-backup" / self.stage.name,
            self.root / "dist" / "existing-package" / self.stage.name,
            self.root / "dist" / ".." / "outside-package",
        ):
            with self.subTest(destination=str(destination)):
                with self.assertRaises(ValueError):
                    build_package.move_portable(self.stage, destination)
                self.assertEqual(self.files(self.stage), {"app/configs/settings.json": b"user settings"})
                self.assertFalse(destination.exists())

    def test_missing_source_does_not_create_an_empty_output(self):
        missing = self.work / "missing-package"
        with self.assertRaises(FileNotFoundError):
            build_package.move_portable(missing, self.destination)
        self.assertFalse(self.destination.exists())


if __name__ == "__main__":
    unittest.main()
