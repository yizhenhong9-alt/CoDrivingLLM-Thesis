"""Compare archived action prompts with an explicit IDLE clarification."""
import argparse
import json
from collections import Counter
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from llm_controller.qwen import InvalidReply, LocalQwen, parse_action


IDLE_NOTE = (
    "\nController clarification: IDLE keeps the existing target speed. "
    "If that target is zero, IDLE does not restart a stopped vehicle.\n"
)
ACTIONS = {"IDLE": 1, "FASTER": 3, "SLOWER": 4}


def probe(case, vehicle, steps, client, output):
    with (case / "calls.jsonl").open(encoding="utf-8") as stream:
        events = [json.loads(line) for line in stream]
    selected = {event["step"]: event for event in events
                if event["stage"] == "action" and event.get("vehicle_id") == vehicle
                and event["step"] in steps}
    if set(selected) != set(steps):
        raise ValueError(f"Missing requested action steps: {sorted(set(steps) - set(selected))}")
    marker = "Return only a JSON object"
    for event in selected.values():
        messages = event["messages"]
        if len(messages) != 1 or messages[0]["content"].count(marker) != 1:
            raise ValueError("Unexpected archived action prompt format")
    client.preflight()
    outcomes = Counter()
    with output.open("x", encoding="utf-8") as results:
        for step in steps:
            event = selected[step]
            original = event["messages"]
            content = original[0]["content"].replace(marker, IDLE_NOTE + marker, 1)
            clarified = [dict(original[0], content=content)]
            responses = {}
            for condition, messages in (("original", original), ("idle_clarified", clarified)):
                response = {"messages": messages}
                responses[condition] = response
                try:
                    response["reply"] = client.complete(messages)
                    response["action_id"] = parse_action(response["reply"], ACTIONS)
                except (InvalidReply, OSError, RuntimeError, ValueError, KeyError) as exc:
                    response["error"] = f"{type(exc).__name__}: {exc}"
            old = responses["original"].get("action_id")
            new = responses["idle_clarified"].get("action_id")
            outcome = "error" if old is None or new is None else "changed" if old != new else "unchanged"
            outcomes[outcome] += 1
            results.write(json.dumps(dict(step=step, vehicle_id=vehicle,
                                          archived_action_id=event["parsed"],
                                          outcomes=responses, comparison=outcome)) + "\n")
            results.flush()
    return outcomes


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", type=Path)
    parser.add_argument("--vehicle", required=True, type=int)
    parser.add_argument("--steps", required=True, nargs="+", type=int)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--port", type=int, default=18080)
    args = parser.parse_args()
    settings = json.loads((args.case.parent / "run.json").read_text(encoding="utf-8"))
    client = LocalQwen(args.port, settings["timeout"], settings["max_tokens"])
    outcomes = probe(args.case, args.vehicle, args.steps, client, args.output)
    print(json.dumps(outcomes))
    return int(bool(outcomes["error"]))


if __name__ == "__main__":
    sys.exit(main())
