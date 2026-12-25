"""Compare author and JSON negotiation prompts without applying any actions."""
import argparse
from collections import Counter
import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from llm_controller.qwen import InvalidReply, LocalQwen, parse_orders


# Exact template suffix and extraction pattern from CoDrivingLLM f9e71fe.
AUTHOR_SUFFIX = (
    "Output your answer in the following format:\n"
    "```\n"
    "Final Answer: \n"
    '    "decisions": [\n'
    '        {"first_vehicle": "<vehicle_i>", "second_vehicle": "<vehicle_j>"},\n'
    '        {"first_vehicle": "<vehicle_i>", "second_vehicle": "<vehicle_j>"},\n'
    "        ...\n"
    "    ]\n"
    "```\n"
)
LABEL = r"(MDPVehicle #[0-9]+|IDMVehicle #[0-9]+)"
AUTHOR_PATTERN = re.compile(r'"first_vehicle": "' + LABEL + r'", "second_vehicle": "' + LABEL + '"')


def load_case(path, step):
    if path.suffix == ".jsonl":
        if step is None:
            raise ValueError("--step is required for calls.jsonl")
        with path.open(encoding="utf-8") as stream:
            events = [json.loads(line) for line in stream]
        event, = (e for e in events if e["stage"] == "negotiation" and e["step"] == step)
        return event["messages"], event["pairs"], event["reply"]
    report = json.loads(path.read_text(encoding="utf-8"))
    event, = (e for e in report["calls"] if e["stage"] == "negotiation")
    context = event["context"]
    pairs = [[context["names"][str(vehicle)] for vehicle in pair] for pair in context["pairs"]]
    return event["messages"], pairs, event["raw_response"]


def author_messages(messages):
    if len(messages) != 1 or messages[0]["role"] != "system":
        raise ValueError("Expected one archived system message")
    content = messages[0]["content"]
    marker = "\nReturn only "
    head, found, _ = content.partition(marker)
    if not found:
        raise ValueError("Archived negotiation prompt lacks the expected JSON instruction")
    # Match the author's colon in the final instruction, retaining all scenario text.
    head = head.rstrip(".:")
    return [dict(messages[0], content=head + ":\n" + AUTHOR_SUFFIX)]


def coverage(orders, expected):
    counts = Counter(tuple(sorted(pair)) for pair in orders)
    return dict(missing=sorted(expected - counts.keys()),
                unexpected=sorted(counts.keys() - expected),
                duplicates=[pair for pair, count in sorted(counts.items()) if count > 1])


def compare_parsers(reply, pairs):
    expected = {tuple(sorted(pair)) for pair in pairs}
    legacy = AUTHOR_PATTERN.findall(reply)
    try:
        parsed = parse_orders(reply, pairs)
        strict = {"accepted": True, "decisions": parsed}
    except InvalidReply as exc:
        strict = {"accepted": False, "error": str(exc)}
    try:
        items = json.loads(reply)["decisions"]
        json_orders = [(item["first_vehicle"], item["second_vehicle"]) for item in items]
        if any(not isinstance(label, str) for pair in json_orders for label in pair):
            raise ValueError("Expected string labels")
        json_coverage = coverage(json_orders, expected)
    except (TypeError, KeyError, ValueError):
        json_coverage = None
    advice = {vehicle: [] for pair in pairs for vehicle in pair}
    for first, second in legacy:
        if first in advice:
            advice[first].append(dict(other=second, order="first"))
        if second in advice:
            advice[second].append(dict(other=first, order="second"))
    return dict(author_regex=dict(decisions=legacy, coverage=coverage(legacy, expected),
                                  per_vehicle_advice=advice),
                strict=strict, json_coverage=json_coverage)


def run_probe(path, step, client, repeats, output):
    current, pairs, archived = load_case(path, step)
    variants = {"archived_json": current, "author_format": author_messages(current)}
    if client is not None:
        client.preflight()
    with output.open("x", encoding="utf-8") as stream:
        def save(row):
            stream.write(json.dumps(row) + "\n")
            stream.flush()
        save(dict(condition="archived_reply", messages=current, pairs=pairs, reply=archived,
                  comparison=compare_parsers(archived, pairs)))
        if client is None:
            return
        for replicate in range(repeats):
            for condition, messages in variants.items():
                row = dict(condition=condition, replicate=replicate, messages=messages, pairs=pairs)
                try:
                    row["reply"] = client.complete(messages)
                    row["comparison"] = compare_parsers(row["reply"], pairs)
                except (OSError, RuntimeError, ValueError, KeyError) as exc:
                    row["error"] = f"{type(exc).__name__}: {exc}"
                save(row)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="Archived calls.jsonl or Thesis step JSON")
    parser.add_argument("--step", type=int)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--port", type=int, default=18080)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--max-tokens", type=int, default=256)
    parser.add_argument("--archived-only", action="store_true")
    args = parser.parse_args()
    if args.repeats < 1 or args.max_tokens < 1:
        parser.error("--repeats and --max-tokens must be positive")
    client = None if args.archived_only else LocalQwen(args.port, 120, args.max_tokens)
    run_probe(args.source, args.step, client, args.repeats, args.output)


if __name__ == "__main__":
    main()

