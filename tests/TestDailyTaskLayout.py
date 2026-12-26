"""Daily task hierarchy and ok-script 3.x TasksPage grouping regression tests."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
if os.name == "nt":
    os.environ.setdefault("QT_QPA_FONTDIR", os.path.join(os.environ["WINDIR"], "Fonts"))

import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from ok import Config, og
from ok.ui.qt.tasks.tasks_page import TasksPage
from PySide6.QtWidgets import QApplication

from src.tasks.daily.DailyRoutineTask import DailyRoutineTask
from src.tasks.ClearMapTask import ClearMapTask
from src.ui.DailyTaskLayout import install_daily_task_layout, ordered_daily_tasks


class TestDailyTaskLayout(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="gf2-ui-v3-")
        self.addCleanup(self.temp.cleanup)
        self.executor = SimpleNamespace(
            scene=None,
            current_task=None,
            waiting_for_task=lambda task: None,
            onetime_tasks=[],
            trigger_tasks=[],
        )
        classes = [DailyRoutineTask] + [c for _, _, c in DailyRoutineTask.modules] + [ClearMapTask]
        self.tasks = [cls(self.executor, None) for cls in classes]
        for task in self.tasks:
            task.config = Config(type(task).__name__, task.default_config, folder=self.temp.name)
            task.first_run_alert = None
        self.executor.onetime_tasks = self.tasks

    def test_ordered_daily_tasks_and_group_name(self):
        main, children, others = ordered_daily_tasks(self.tasks)
        self.assertIsInstance(main, DailyRoutineTask)
        self.assertEqual(len(children), len(DailyRoutineTask.modules))
        self.assertEqual([type(t) for t in children], [c for _, _, c in DailyRoutineTask.modules])
        self.assertEqual([type(t) for t in others], [ClearMapTask])
        for task in [main, *children]:
            self.assertEqual(getattr(task, "group_name", None), "日常")

    def test_tasks_page_loads_daily_tasks_and_selects_main_task(self):
        controller = SimpleNamespace(start=Mock(), is_task_pending=lambda _t: False)
        app_stub = SimpleNamespace(tr=lambda text: text, start_controller=controller)
        with (
            patch.object(og, "executor", self.executor),
            patch.object(og, "config", {"gui_title": "ok-gf2"}),
            patch.object(og, "app", app_stub),
        ):
            page = TasksPage()
            self.addCleanup(lambda: (page.dispose(), page.deleteLater()))
            self.assertTrue(page.has_tasks())
            window = SimpleNamespace(tasks_page=page, executor=self.executor)
            install_daily_task_layout(window)
            self.assertIs(page.selected_task, self.tasks[0])


if __name__ == "__main__":
    unittest.main()
