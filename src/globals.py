from PySide6.QtCore import QObject

from ok import Logger

logger = Logger.get_logger(__name__)


class Globals(QObject):

    def __init__(self, exit_event):
        super().__init__()

    def on_show_main_window(self, main_window):
        from src.ui.DailyTaskLayout import install_daily_task_layout

        install_daily_task_layout(main_window)


if __name__ == "__main__":
    glbs = Globals(exit_event=None)
