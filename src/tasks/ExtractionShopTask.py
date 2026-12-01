"""危区探遗贸易站免费商品，可单独运行或在任务界面安排每日执行。"""

from src.core.BaseGfTask import BaseGfTask
from src.tasks.extraction_shop import ExtractionShopMixin


class ExtractionShopTask(ExtractionShopMixin, BaseGfTask):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "危区探遗免费商品"
        self.description = "进入危区探遗贸易站，逐页购买全部零价商品，数量选最大；不购买付费商品"
        self.support_schedule_task = True
        self.add_exit_after_config()

    def run(self):
        result = self.extraction_shop()
        if result is True:
            self.log_info("危区探遗免费商品检查完成", notify=True)
        else:
            self.log_warning("危区探遗免费商品未确认完成，请检查任务截图", notify=True)
