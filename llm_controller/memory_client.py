"""Private subprocess bridge from the simulator to the Chroma environment."""
import json
import queue
import subprocess
import threading
from pathlib import Path


class MemoryClient:
    def __init__(self, python, scene, directory, *, embedding_port, embedding_schema):
        root = Path(__file__).resolve().parents[1]
        self.audit_record = None
        self.responses = queue.Queue()
        self.process = subprocess.Popen(
            [str(python), "-B", "-u", "-m", "llm_controller.memory_worker",
             scene, str(directory), str(embedding_port), embedding_schema],
            cwd=str(root), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            encoding="utf-8",
        )
        self.reader = threading.Thread(target=self._read, daemon=True)
        self.reader.start()
        try:
            self.embedding_manifest = self._response()["result"]
        except BaseException:
            self.close()
            raise

    def _read(self):
        try:
            for line in self.process.stdout:
                self.responses.put(line)
        finally:
            self.responses.put(None)

    def _response(self):
        try:
            line = self.responses.get(timeout=60)
        except queue.Empty:
            raise RuntimeError("Chroma worker timed out; a pending write may have been applied") from None
        if line is None:
            raise RuntimeError("Chroma worker exited before replying")
        response = json.loads(line)
        if "error" in response:
            raise RuntimeError(f"Chroma worker: {response['error']}")
        return response

    def _call(self, operation, args):
        request = dict(operation=operation, args=args, audit=self.audit_record is not None)
        self.process.stdin.write(json.dumps(request, ensure_ascii=True) + "\n")
        self.process.stdin.flush()
        response = self._response()
        if self.audit_record is not None:
            for event, fields in response["audit"]:
                self.audit_record(event, **fields)
        return response["result"]

    def retrieveMemory(self, query_scenario, top_k=5):
        return self._call("retrieve", (query_scenario, top_k))

    def addMemory(self, sce_descrip, human_question, negotiation, action, comments):
        return self._call("add", (sce_descrip, human_question, negotiation, action, comments))

    def close(self):
        try:
            self.process.stdin.close()
        finally:
            try:
                self.process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()
            self.reader.join()
            self.process.stdout.close()
