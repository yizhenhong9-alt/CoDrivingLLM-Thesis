"""Loopback transport for the baseline Qwen model."""
import json
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

MODEL = "Qwen/Qwen3-30B-A3B-Instruct-2507-FP8"


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise RuntimeError("Unexpected redirect from local model server")


class LocalQwen:
    def __init__(self, port, timeout, max_tokens, output_mode="author"):
        self.base = f"http://127.0.0.1:{port}/v1"
        self.timeout = timeout
        self.max_tokens = max_tokens
        self.output_mode = output_mode
        self.record = None
        self.opener = build_opener(ProxyHandler({}), NoRedirect())

    def request(self, path, body=None):
        request = Request(self.base + path, headers={"Content-Type": "application/json"},
                          data=None if body is None else json.dumps(body).encode("utf-8"))
        with self.opener.open(request, timeout=self.timeout) as response:
            return json.load(response)

    def preflight(self):
        if MODEL not in {item["id"] for item in self.request("/models")["data"]}:
            raise RuntimeError(f"Local server must expose {MODEL}")

    def complete(self, messages, stage, *, schema=None):
        request = {
            "model": MODEL, "messages": messages, "temperature": 0,
            "max_tokens": self.max_tokens, "stream": False,
        }
        if schema is not None:
            request["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": stage, "strict": True, "schema": schema},
            }
        if self.record is not None:
            self.record("model_request", stage=stage, messages=messages,
                        response_format=request.get("response_format"))
        result = self.request("/chat/completions", request)
        choice = result["choices"][0]
        message = choice["message"]
        if self.record is not None:
            self.record("model_reply", stage=stage, finish_reason=choice.get("finish_reason"),
                        content=message.get("content"), refusal=message.get("refusal"))
        if choice.get("finish_reason") != "stop" or message.get("refusal"):
            raise RuntimeError(f"Model reply incomplete or refused: {choice.get('finish_reason')}")
        if not isinstance(message.get("content"), str):
            raise RuntimeError("Model returned no text")
        return message["content"]
