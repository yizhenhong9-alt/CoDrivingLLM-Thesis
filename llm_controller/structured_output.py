"""Schemas and matching local validators for constrained Qwen responses."""
import json


def object_schema(properties):
    return {"type": "object", "properties": properties,
            "required": list(properties), "additionalProperties": False}


def _unique_fields(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate structured response field: {key}")
        result[key] = value
    return result


def _read_object(text, fields):
    result = json.loads(text, object_pairs_hook=_unique_fields)
    if not isinstance(result, dict) or result.keys() != set(fields):
        raise ValueError("Structured response has missing or unexpected fields")
    return result


def negotiation_schema(pairs):
    return object_schema({key: {"type": "string", "enum": list(labels)}
                          for key, labels in pairs.items()})


def negotiation_bridge(text, pairs):
    response = _read_object(text, pairs)
    decisions = []
    for key, labels in pairs.items():
        first = response[key]
        if first not in labels:
            raise ValueError(f"Structured response selected a vehicle outside {key}")
        second = labels[1] if first == labels[0] else labels[0]
        decisions.append({"first_vehicle": first, "second_vehicle": second})
    return json.dumps({"decisions": decisions})


def action_schema(vehicle_id, available):
    return object_schema({
        "vehicle_id": {"type": "integer", "enum": [vehicle_id]},
        "decision": {"type": "string", "enum": list(available)},
    })


def parse_action(text, vehicle_id, available):
    response = _read_object(text, ("vehicle_id", "decision"))
    if type(response["vehicle_id"]) is not int or response["vehicle_id"] != vehicle_id:
        raise ValueError(f"Structured action does not belong to vehicle {vehicle_id}")
    decision = response["decision"]
    if not isinstance(decision, str) or decision not in available:
        raise ValueError(f"Structured action is unavailable for vehicle {vehicle_id}")
    return decision
