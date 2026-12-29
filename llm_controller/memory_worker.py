"""Run the Baseline Chroma store under the dedicated memory interpreter."""
import json
import sys
from contextlib import redirect_stdout
from types import SimpleNamespace


def serve():
    protocol = sys.stdout

    def reply(**fields):
        print(json.dumps(fields, ensure_ascii=True, allow_nan=False), file=protocol, flush=True)

    with redirect_stdout(sys.stderr):
        try:
            import chromadb
            from .memory import DrivingMemory

            if chromadb.__version__ != "0.4.15":
                raise RuntimeError(f"Expected chromadb 0.4.15, got {chromadb.__version__}")
            scene, directory, port, schema = sys.argv[1:]
            store = DrivingMemory(SimpleNamespace(spec=SimpleNamespace(id=scene)), directory,
                                  embedding_port=int(port), embedding_schema=schema)
        except Exception as error:
            reply(error=f"{type(error).__name__}: {error}")
            return 1
        reply(result=store.embedding_manifest)
        for line in sys.stdin:
            try:
                request = json.loads(line)
                audit = []
                operation = request["operation"]
                if operation == "retrieve":
                    store.audit_record = (
                        (lambda event, **fields: audit.append([event, fields]))
                        if request["audit"] else None
                    )
                    result = store.retrieveMemory(*request["args"])
                elif operation == "add":
                    result = store.addMemory(*request["args"])
                else:
                    raise ValueError(f"Unknown memory operation: {operation}")
                reply(result=result, audit=audit)
            except Exception as error:
                reply(error=f"{type(error).__name__}: {error}")
                return 1
    return 0


if __name__ == "__main__":
    sys.exit(serve())
