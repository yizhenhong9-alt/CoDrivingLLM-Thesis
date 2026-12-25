"""Audit time-aligned vehicle occupancy along local lane continuations."""

from itertools import combinations

import numpy as np


def project_vehicle(network, vehicle, times):
    lane_index = vehicle.target_lane_index or vehicle.lane_index
    route = list(vehicle.route or ())
    lane = network.get_lane(lane_index)
    longitudinal, _ = lane.local_coordinates(vehicle.position)
    speed = max(0.0, float(vehicle.speed))
    points = [np.asarray(vehicle.position, dtype=float)]
    lanes = [lane_index]
    for dt in np.diff(times):
        if speed == 0:
            points.append(points[-1])
            continue
        longitudinal += speed * dt
        while longitudinal > lane.length:
            end = lane.position(lane.length, 0)
            next_index = network.next_lane(lane_index, route=route, position=end)
            if next_index == lane_index:
                break
            longitudinal -= lane.length
            lane_index = next_index
            lane = network.get_lane(lane_index)
            lanes.append(lane_index)
        points.append(lane.position(longitudinal, 0))
    return np.asarray(points), lanes


def predict_pair(network, vehicles, frequency, horizon=2.0):
    sample_count = max(1, int(np.ceil(frequency * horizon)))
    times = np.linspace(0, horizon, sample_count + 1)
    first, second = vehicles
    path_first, lanes_first = project_vehicle(network, first, times)
    path_second, lanes_second = project_vehicle(network, second, times)
    distances = np.linalg.norm(path_first - path_second, axis=1)
    radius_sum = sum(np.hypot(v.LENGTH, v.WIDTH) / 2 for v in vehicles)
    overlaps = np.flatnonzero(distances <= radius_sum)
    return {
        "paired": bool(overlaps.size),
        "horizon_s": horizon,
        "first_overlap_s": float(times[overlaps[0]]) if overlaps.size else None,
        "minimum_center_distance_m": float(distances.min()),
        "radius_sum_m": float(radius_sum),
        "vehicles": [
            {"id": v.id, "used_lane_fallback": not bool(v.route), "projected_lanes": lanes,
             "speed_mps": float(max(0.0, v.speed))}
            for v, lanes in zip(vehicles, (lanes_first, lanes_second))
        ],
    }


def missing_route_conflicts(env, vehicles, groups):
    existing = {frozenset((group["vehicle_i"], group["vehicle_j"])) for group in groups}
    predictions = {}
    for pair in combinations(vehicles, 2):
        if all(v.route for v in pair) or frozenset(pair) in existing:
            continue
        result = predict_pair(env.road.network, pair, env.config["simulation_frequency"])
        if result["paired"]:
            predictions[pair] = result
    return predictions
