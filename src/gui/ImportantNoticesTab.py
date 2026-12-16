"""Important notices shown at startup and available from the navigation tab."""

from ok import og
from ok.ui.qt.kit import Button, Dialog, Label
from ok.ui.qt.widget.CustomTab import CustomTab
from PySide6.QtCore import QEvent, QTimer, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QVBoxLayout, QWidget

from src.notices import NOTICES, unread_notices
from src.notices.store import load_read_ids, mark_read


def _tr(text: str) -> str:
    app = getattr(og, "app", None)
    return app.tr(text) if app is not None and callable(getattr(app, "tr", None)) else text


class ImportantNoticesTab(CustomTab):
    icon = "info"

    def __init__(self):
        super().__init__()
        self._prompted = False
        for notice in NOTICES:
            if not notice.active:
                continue
            content = QWidget(self)
            layout = QVBoxLayout(content)
            layout.setContentsMargins(0, 0, 0, 0)
            layout.setSpacing(8)
            task = Label(_tr("受影响任务：{task}").format(task=_tr(notice.task)), parent=content, word_wrap=True)
            solution = Label(
                _tr("解决方法：{solution}").format(solution=_tr(notice.solution)),
                "secondary",
                parent=content,
                word_wrap=True,
            )
            layout.addWidget(task)
            layout.addWidget(solution)
            link_button = Button(_tr("打开链接"), parent=content)
            link_button.clicked.connect(lambda checked=False, url=notice.url: QDesktopServices.openUrl(QUrl(url)))
            layout.addWidget(link_button)
            self.add_card(_tr(notice.title), content)
        QTimer.singleShot(4500, self, self._show_unread_notices)

    @property
    def name(self):
        # MainWindow 会对 tab 的 name 统一调用 self.app.tr(name)，这里必须返回源 key（"重要提醒"）
        # 而非已翻译文本，否则会对翻译结果二次 tr()，把翻译值当作待翻译字符串收集进 ok.po。
        return "重要提醒"

    @property
    def add_after_default_tabs(self):
        return False

    def eventFilter(self, watched, event):
        if event.type() in (QEvent.Type.Show, QEvent.Type.WindowStateChange) and watched is self.window():
            watched.removeEventFilter(self)
            QTimer.singleShot(0, self, self._show_unread_notices)
        return super().eventFilter(watched, event)

    def _show_unread_notices(self):
        if self._prompted:
            return
        window = self.window()
        if not window.isVisible() or window.isMinimized():
            # 监听主窗口而非本页：从托盘恢复后，即使用户未切换到公告页也能补提示。
            window.installEventFilter(self)
            return
        self._prompted = True
        notices = unread_notices(load_read_ids())
        if not notices:
            return
        dialog = Dialog(
            window,
            _tr("重要提醒"),
            ok_text=_tr("不再提示"),
            cancel_text=_tr("关闭"),
            width=520,
        )
        for notice in notices:
            content = Label(
                _tr(notice.title)
                + "\n"
                + _tr("受影响任务：{task}").format(task=_tr(notice.task))
                + "\n"
                + _tr("解决方法：{solution}").format(solution=_tr(notice.solution)),
                parent=dialog.panel,
                word_wrap=True,
            )
            dialog.body.addWidget(content)
            details_button = Button(_tr("查看详情"), parent=dialog.panel)
            details_button.clicked.connect(lambda checked=False, url=notice.url: QDesktopServices.openUrl(QUrl(url)))
            dialog.body.addWidget(details_button)
        try:
            if dialog.exec():
                self._acknowledge(notices)
        finally:
            dialog.deleteLater()

    def _acknowledge(self, notices):
        for notice in notices:
            mark_read(notice.id)
