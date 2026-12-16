"""保留旧版 -t 5 的占位，避免已有计划误启动第 6 项诊断任务。"""

from ok import BaseTask


class TestTask(BaseTask):
    """仅兼容旧的数字/类名入口，不再执行游戏操作或开放新计划。"""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "测试用"
        self.visible = False

    def run(self):
        self.log_warning("旧测试任务已停用，请移除对应的计划或快捷方式。")
