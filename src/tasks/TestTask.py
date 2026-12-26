from src.tasks.DailyTask import DailyTask

class TestTask(DailyTask):

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "测试用"
        self.default_config=dict()
    def run(self):
        return self.auto_loop()
