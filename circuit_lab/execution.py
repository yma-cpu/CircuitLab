from circuit_lab.runner import PythonRunner


class ExecutionManager:
    def __init__(self):
        self._runners = {"local_python": PythonRunner()}
        self.target_id = "local_python"

    @property
    def events(self):
        return self._runners[self.target_id].events

    @property
    def dropped_chunks(self):
        return self._runners[self.target_id].dropped_chunks

    def select_target(self, target_id):
        if target_id not in self._runners:
            raise ValueError(f"未対応の実行先です: {target_id}")
        self.target_id = target_id

    def start(self, path):
        return self._runners[self.target_id].start(path)

    def stop(self):
        self._runners[self.target_id].stop()

    def shutdown(self):
        for runner in self._runners.values():
            runner.shutdown()
