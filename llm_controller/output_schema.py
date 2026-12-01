"""Strict JSON parsing for the Qwen path (Python 3.8 compatible syntax).

This module performs no model calls or simulation changes. Vehicle IDs must come
from the caller's current episode mapping, never from object display strings.
"""

import json
import re
from .action_config import actions_for_scene


INTERSECTION_ACTIONS = actions_for_scene("intersection")


class OutputValidationError(ValueError):
    """A model response must not be passed to env.step."""


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise OutputValidationError("Duplicate JSON key: " + key)
        result[key] = value
    return result


def _object(text, fields):
    if not isinstance(text, str):
        raise OutputValidationError("Response must be JSON text")
    try:
        data = json.loads(text, object_pairs_hook=_unique_object)
    except (ValueError, TypeError) as exc:
        raise OutputValidationError("Invalid JSON: " + str(exc)) from exc
    if not isinstance(data, dict) or set(data) != set(fields):
        raise OutputValidationError("Unexpected or missing JSON fields")
    return data


def _vehicle_id(value):
    if type(value) is not int or value < 0:
        raise OutputValidationError("Vehicle ID must be a nonnegative integer")
    return value


def parse_action(text, expected_vehicle_id, available_actions, *, scene):
    """Return {vehicle_id, decision, action_id}; reject ambiguous responses.

    available_actions is the current vehicle's available action names, obtained
    by the caller from the simulator. It must not be inferred from the response.
    """
    _vehicle_id(expected_vehicle_id)
    mapping = actions_for_scene(scene)
    available = tuple(available_actions)
    if not available or any(name not in mapping for name in available):
        raise OutputValidationError("Invalid available action names")
    data = _object(text, ("vehicle_id", "decision"))
    if _vehicle_id(data["vehicle_id"]) != expected_vehicle_id:
        raise OutputValidationError("Response belongs to another vehicle")
    decision = data["decision"]
    if not isinstance(decision, str) or decision not in available:
        raise OutputValidationError("Decision is not an available action")
    return dict(data, action_id=mapping[decision])


VEHICLE_LABEL = re.compile(r'(?:MDPVehicle|IDMVehicle) #[0-9]+')


def label_mapping(names):
    """Build from integer-ID -> exact display label, checking before inversion."""
    if not isinstance(names, dict):
        raise OutputValidationError('Invalid vehicle label mapping')
    result = {}
    for vehicle_id, label in names.items():
        _vehicle_id(vehicle_id)
        if not isinstance(label, str) or VEHICLE_LABEL.fullmatch(label) is None:
            raise OutputValidationError('Invalid vehicle label format in mapping')
        if label in result:
            raise OutputValidationError('Duplicate vehicle label in mapping')
        result[label] = vehicle_id
    return result


def resolve_vehicle_label(value, label_to_id):
    if not isinstance(value, str) or VEHICLE_LABEL.fullmatch(value) is None:
        raise OutputValidationError('Invalid vehicle label format')
    if value not in label_to_id:
        raise OutputValidationError('Unknown vehicle label: '+value)
    return _vehicle_id(label_to_id[value])


def parse_negotiation(text, expected_pairs, *, label_to_id=None):
    """Validate one passing order per supplied conflict pair, without choosing it.

    Pair orientation is irrelevant. This checks completeness and identity only;
    it does not change priority rules or resolve multi-vehicle ordering cycles.
    """
    if label_to_id is not None:
        if not isinstance(label_to_id, dict):
            raise OutputValidationError('Invalid vehicle label mapping')
        for label in label_to_id:
            resolve_vehicle_label(label, label_to_id)
        if len(set(label_to_id.values())) != len(label_to_id):
            raise OutputValidationError('Duplicate simulation ID in label mapping')
    expected = set()
    for pair in expected_pairs:
        if len(pair) != 2:
            raise OutputValidationError("Conflict pair must contain two IDs")
        first, second = (_vehicle_id(value) for value in pair)
        if label_to_id is not None and not {first, second} <= set(label_to_id.values()):
            raise OutputValidationError('Conflict ID missing from label mapping')
        key = frozenset((first, second))
        if first == second or key in expected:
            raise OutputValidationError("Self or duplicate input conflict pair")
        expected.add(key)
    data = _object(text, ("decisions",))
    if not isinstance(data["decisions"], list):
        raise OutputValidationError("decisions must be a list")
    seen, resolved = set(), []
    for decision in data["decisions"]:
        if not isinstance(decision, dict) or set(decision) != {"first_vehicle", "second_vehicle"}:
            raise OutputValidationError("Invalid passing-order fields")
        resolve = _vehicle_id if label_to_id is None else lambda value: resolve_vehicle_label(value, label_to_id)
        first = resolve(decision["first_vehicle"])
        second = resolve(decision["second_vehicle"])
        key = frozenset((first, second))
        if first == second or key not in expected or key in seen:
            if label_to_id is not None:
                reason = ('Self conflict pair' if first == second else
                          'Unknown conflict pair' if key not in expected else 'Duplicate conflict pair')
                raise OutputValidationError(reason)
            raise OutputValidationError("Unknown, self or duplicate conflict pair")
        seen.add(key)
        resolved.append(dict(first_vehicle=first, second_vehicle=second))
    if seen != expected:
        raise OutputValidationError("Missing conflict decisions")
    return resolved


def label_negotiation_checks(text, expected_pairs, label_to_id):
    """Diagnostic stages only; production still requires full strict validation."""
    result = dict(json_valid=False,schema_valid=False,vehicle_labels_total=0,
                  vehicle_labels_matched=0,label_values_valid=None,pairs_complete=None)
    try:
        data = json.loads(text,object_pairs_hook=_unique_object)
        result['json_valid'] = True
        if (not isinstance(data,dict) or set(data) != {'decisions'} or not isinstance(data['decisions'],list) or
                any(not isinstance(d,dict) or set(d) != {'first_vehicle','second_vehicle'} for d in data['decisions'])):
            raise OutputValidationError('Invalid decisions schema')
        result['schema_valid'] = True
        values = [d[key] for d in data['decisions'] for key in ('first_vehicle','second_vehicle')]
        result['vehicle_labels_total'] = len(values)
        for value in values:
            try:
                resolve_vehicle_label(value,label_to_id)
                result['vehicle_labels_matched'] += 1
            except OutputValidationError:
                pass
        result['label_values_valid'] = result['vehicle_labels_matched'] == len(values)
        if not result['label_values_valid']:
            raise OutputValidationError('One or more vehicle labels invalid or unknown')
        result['pairs_complete'] = False
        parse_negotiation(text,expected_pairs,label_to_id=label_to_id)
        result['pairs_complete'] = True
    except (ValueError,TypeError) as error:
        result['error'] = str(error)
    return result
