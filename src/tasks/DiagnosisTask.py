from ok.task.DiagnosisTask import DiagnosisTask as OkDiagnosisTask


class DiagnosisTask(OkDiagnosisTask):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.visible = self.debug
