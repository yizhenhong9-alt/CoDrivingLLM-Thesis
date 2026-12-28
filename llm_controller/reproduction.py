"""Run the author's prompt builders with validated local Qwen replies."""
import json
from urllib.error import URLError

import numpy as np

from .llm_agent_action import LlmAgent_action_module
from .llm_agent_negotiation_system import LlmAgent_negotiation_module
from .qwen import InvalidReply, parse_action, parse_orders


def label(vehicle):
    return str(vehicle).split(":", 1)[0]


def ask(client, write_event, stage, prompt, parse, **context):
    messages = [{"role": "system", "content": prompt}]
    event = dict(stage=stage, messages=messages, **context)
    try:
        raw = client.complete(messages)
        event["reply"] = raw
        result = parse(raw)
        event["parsed"] = result
        return result
    except (InvalidReply, URLError, TimeoutError, OSError, RuntimeError, KeyError, ValueError) as exc:
        event["error"] = str(exc)
        event["error_type"] = type(exc).__name__
        raise
    finally:
        write_event(event)


def choose_actions(env, client, centralized, memory, write_event, active_pairs=None,
                   predict_missing_routes=False, local_clearance=False,
                   author_negotiation=False):
    vehicles = tuple(env.controlled_vehicles)
    coordinator = LlmAgent_negotiation_module(env)
    agent = LlmAgent_action_module(env)
    departed = getattr(env, "departure_ticks", {})
    if departed:
        coordinator.controlled_vehicles = [v for v in vehicles if v.id not in departed]
        if active_pairs is not None:
            for pair in tuple(active_pairs):
                if any(v.id in departed for v in pair):
                    del active_pairs[pair]
    groups = coordinator.describe_conflicts(env, coordinator.detect_conflicts(env))
    if active_pairs is not None:
        from .conflict_clearance import retain_conflicts
        retained = retain_conflicts(env, coordinator, groups, active_pairs, local=local_clearance)
        if retained:
            write_event({"stage": "retained_conflicts", "pairs": retained})
    predictions = {}
    if predict_missing_routes:
        from .short_horizon_conflicts import missing_route_conflicts
        predictions = missing_route_conflicts(env, coordinator.controlled_vehicles, groups)
        if predictions:
            write_event({"stage": "predicted_conflicts", "pairs": [
                dict(vehicle_ids=[v.id for v in pair], **result)
                for pair, result in predictions.items()
            ]})
    descriptions = {
        pair: (f"{label(pair[0])} and {label(pair[1])}: possible vehicle-body overlap "
               f"in {result['first_overlap_s']:.2f} s in a 2 s constant-speed lane projection. "
               "At least one vehicle has no remaining planned route.")
        for pair, result in predictions.items()
    }
    decisions = []
    author_reply = None
    if centralized and (groups or predictions or author_negotiation):
        pairs = [(label(group["vehicle_i"]), label(group["vehicle_j"])) for group in groups]
        pairs.extend(tuple(label(v) for v in pair) for pair in predictions)
        prompt = coordinator.negotiation_prompt(groups)
        if descriptions:
            prompt += "Additional predicted conflict pairs (uncertain):\n" + "\n".join(descriptions.values()) + "\n"
        if author_negotiation:
            from .author_negotiation import AUTHOR_SUFFIX, AUTHOR_PATTERN, coverage
            author_reply = ask(client, write_event, "negotiation", prompt + AUTHOR_SUFFIX,
                               str, pairs=pairs, negotiation_format="author")
            write_event({"stage": "author_negotiation_coverage", **coverage(
                AUTHOR_PATTERN.findall(author_reply), {tuple(sorted(pair)) for pair in pairs})})
        else:
            prompt += (
                'Return only a JSON object with a "decisions" array. For each listed pair, '
                'include exactly one object with "first_vehicle" and "second_vehicle". '
                'Copy the vehicle labels exactly, without position coordinates.'
            )
            decisions = ask(client, write_event, "negotiation", prompt,
                            lambda reply: parse_orders(reply, pairs), pairs=pairs)
    else:
        write_event({"stage": "negotiation", "skipped": "no_conflicts" if centralized else "disabled"})

    # Keep the author's per-vehicle passing-order and conflict-safety helpers.
    bridge = json.dumps({"decisions": [
        {"first_vehicle": item["first_vehicle"], "second_vehicle": item["second_vehicle"]}
        for item in decisions
    ]})
    if author_reply is not None:
        bridge = author_reply
    results = []
    for vehicle, controller in zip(vehicles, env.action_type.agents_action_types):
        if controller.controlled_vehicle is not vehicle:
            raise RuntimeError("Action controller vehicle mismatch")
        if vehicle.id in departed:
            results.append(controller.actions_indexes["IDLE"])
            continue
        vehicle.speed = min(vehicle.speed, 5 if agent.get_scene_name(env) == "intersection" else 20)
        orders = agent.transfer_negotiation_prompts_to_results(vehicle, bridge)
        scenario = agent.prompt_engineer(vehicle, env.road, env, orders, groups)
        prompt = agent.decision_prompt(scenario, orders, memory)
        prompt = prompt.replace("You are ChatGPT, a large language model trained by OpenAI.",
                                "You are a driving assistant.")
        if not centralized:
            relevant = [group for group in groups if vehicle in (group["vehicle_i"], group["vehicle_j"])]
            conflicts = coordinator.format_conflicts(relevant) or "No detected conflict pairs for your vehicle."
            prompt = prompt.partition("Based on the planning trajectory")[0] + (
                f"Your vehicle is {label(vehicle)}. Consider these detected conflict pairs:\n{conflicts}\n"
                "Independently infer your passing order from this scene before choosing your action.\n\n"
            )
        else:
            prompt = prompt.partition("Once you make a final decision")[0]
            relevant = [description for pair, description in descriptions.items() if vehicle in pair]
            if relevant:
                prompt += ("\nAdditional predicted risks for your vehicle:\n" + "\n".join(relevant) +
                           "\nThe preceding route-based safety assessment does not cover these predictions. "
                           "Consider them and the passing-order advice when choosing your action.\n")
        action_ids = controller.actions_indexes
        prompt += 'Return only a JSON object with a "decision" string. Allowed actions: '
        prompt += ", ".join(sorted(action_ids, key=action_ids.get)) + "."
        action = ask(client, write_event, "action", prompt,
                     lambda reply: parse_action(reply, action_ids), vehicle_id=vehicle.id)
        if memory is not None:
            agent.memory_update(memory, scenario, np.array([action]))
        results.append(action)
    if tuple(env.controlled_vehicles) != vehicles or len(results) != len(vehicles):
        raise RuntimeError("Incomplete action batch or controlled vehicles changed")
    return tuple(results)
