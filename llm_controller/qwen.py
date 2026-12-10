"""Local Qwen transport and strict output checks for the reproduction."""
import json
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

MODEL = "Qwen/Qwen3-30B-A3B-Instruct-2507-FP8"


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise RuntimeError("Unexpected redirect from local model server")


class LocalQwen:
    def __init__(self, port, timeout, max_tokens):
        self.base = f"http://127.0.0.1:{port}/v1"
        self.timeout = timeout
        self.max_tokens = max_tokens
        self.opener = build_opener(ProxyHandler({}), NoRedirect())

    def request(self, path, body=None):
        request = Request(self.base + path, headers={"Content-Type": "application/json"},
                          data=None if body is None else json.dumps(body).encode("utf-8"))
        with self.opener.open(request, timeout=self.timeout) as response:
            return json.load(response)

    def preflight(self):
        if MODEL not in {item["id"] for item in self.request("/models")["data"]}:
            raise RuntimeError(f"Local server must expose {MODEL}")

    def complete(self, messages):
        result = self.request("/chat/completions", {
            "model": MODEL, "messages": messages, "temperature": 0,
            "max_tokens": self.max_tokens, "stream": False,
        })
        choice = result["choices"][0]
        message = choice["message"]
        if choice.get("finish_reason") != "stop" or message.get("refusal"):
            raise RuntimeError(f"Model reply incomplete or refused: {choice.get('finish_reason')}")
        if not isinstance(message.get("content"), str):
            raise RuntimeError("Model returned no text")
        return message["content"]


class InvalidReply(ValueError):
    """A reply could not be applied to this simulation step."""


def unique_fields(pairs):
    fields = {}
    for key, value in pairs:
        if key in fields:
            raise InvalidReply(f"Duplicate JSON key: {key}")
        fields[key] = value
    return fields


def parse_object(text, fields):
    try:
        value = json.loads(text, object_pairs_hook=unique_fields)
    except json.JSONDecodeError as exc:
        raise InvalidReply(str(exc)) from exc
    if not isinstance(value, dict) or set(value) != set(fields):
        raise InvalidReply(f"Expected JSON fields: {', '.join(fields)}")
    return value


def parse_orders(text, pairs):
    expected = {frozenset(pair) for pair in pairs}
    decisions = parse_object(text, ("decisions",))["decisions"]
    if not isinstance(decisions, list):
        raise InvalidReply("decisions must be an array")
    seen = set()
    for decision in decisions:
        if not isinstance(decision, dict) or set(decision) != {"first_vehicle", "second_vehicle"}:
            raise InvalidReply("Invalid passing-order fields")
        first, second = decision["first_vehicle"], decision["second_vehicle"]
        if not isinstance(first, str) or not isinstance(second, str):
            raise InvalidReply("Expected vehicle labels")
        pair = frozenset((first, second))
        if pair not in expected or pair in seen:
            raise InvalidReply(f"Unknown or duplicate conflict pair: {first}, {second}")
        seen.add(pair)
    if seen != expected:
        raise InvalidReply("Missing conflict decisions")
    return decisions


def parse_action(text, action_ids):
    decision = parse_object(text, ("decision",))["decision"]
    if not isinstance(decision, str) or decision not in action_ids:
        raise InvalidReply(f"Unknown action: {decision!r}")
    return action_ids[decision]
