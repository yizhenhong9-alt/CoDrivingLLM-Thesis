"""Author negotiation output contract and read-only coverage diagnostics."""
import re
from collections import Counter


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


def coverage(orders, expected):
    counts = Counter(tuple(sorted(pair)) for pair in orders)
    return dict(missing=sorted(expected - counts.keys()),
                unexpected=sorted(counts.keys() - expected),
                duplicates=[pair for pair, count in sorted(counts.items()) if count > 1])
