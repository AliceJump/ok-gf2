"""Daily task hierarchy helper for ok-script 3.x native TasksPage.

ok-script 3.x renders tasks natively via ``ok.ui.qt.tasks.tasks_page.TasksPage``
with group filtering (``group_name``) and side-by-side configuration panels,
requiring no third-party ``qfluentwidgets`` dependency.
"""

import contextlib

from src.tasks.daily.DailyRoutineTask import DailyRoutineTask


def ordered_daily_tasks(tasks):
    """Partition tasks into (main, ordered_children, others) matching DailyRoutineTask.modules."""
    main = next((t for t in tasks if isinstance(t, DailyRoutineTask)), None)
    if main is None:
        return None, [], list(tasks)
    children = [
        t
        for _, _, task_class in main.modules
        for t in tasks
        if t is not main and isinstance(t, task_class)
    ]
    others = [t for t in tasks if t is not main and t not in children]
    return main, children, others


def install_daily_task_layout(main_window):
    """Select DailyRoutineTask by default in ok-script 3.x TasksPage when available."""
    tasks_page = getattr(main_window, "tasks_page", None)
    if tasks_page is None:
        return
    executor = getattr(main_window, "executor", None)
    if executor is None:
        from ok import og

        executor = getattr(og, "executor", None)
    onetime_tasks = list(getattr(executor, "onetime_tasks", ()) or ())
    main, _, _ = ordered_daily_tasks(onetime_tasks)
    if main is not None and callable(getattr(tasks_page, "select_task", None)):
        with contextlib.suppress(Exception):
            tasks_page.select_task(main)
