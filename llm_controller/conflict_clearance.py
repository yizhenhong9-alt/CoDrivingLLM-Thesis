"""Conservative, sampled vehicle occupancy for intersection experiments."""

import numpy as np


def route_progress(route, position):
    delta = np.diff(route, axis=0)
    lengths = np.linalg.norm(delta, axis=1)
    starts = np.r_[0.0, np.cumsum(lengths)]
    valid = lengths > 0
    fractions = np.einsum("ij,ij->i", position - route[:-1][valid], delta[valid])
    fractions = np.clip(fractions / lengths[valid] ** 2, 0, 1)
    projections = route[:-1][valid] + delta[valid] * fractions[:, None]
    segment = np.argmin(np.sum((projections - position) ** 2, axis=1))
    return float(starts[:-1][valid][segment] + fractions[segment] * lengths[valid][segment])


def shared_occupancy(routes, dimensions, shared_suffix=None):
    """Bound overlap by sweeping a circumscribed circle along each route."""
    first, second = routes
    radius = sum(np.hypot(length, width) / 2 for length, width in dimensions)
    # Allow for the gap between samples on either route.
    radius += sum(np.linalg.norm(np.diff(route, axis=0), axis=1).max() / 2
                  for route in routes)
    hits_first = np.zeros(len(first), dtype=bool)
    hits_second = np.zeros(len(second), dtype=bool)
    for start in range(0, len(first), 128):
        delta = first[start:start + 128, None] - second[None, :]
        hits = np.einsum("ijk,ijk->ij", delta, delta) <= radius ** 2
        if shared_suffix is not None:
            # Keep mixed overlap near the merge, but hand shared-lane traffic
            # after the merge to the following-vehicle assessment.
            hits[max(0, shared_suffix[0] - start):, shared_suffix[1]:] = False
        hits_first[start:start + 128] = hits.any(axis=1)
        hits_second |= hits.any(axis=0)
    if not hits_first.any():
        return None
    bounds = []
    for route, hits in zip(routes, (hits_first, hits_second)):
        progress = np.r_[0.0, np.cumsum(np.linalg.norm(np.diff(route, axis=0), axis=1))]
        indices = np.flatnonzero(hits)
        bounds.append((float(progress[max(0, indices[0] - 1)]),
                       float(progress[min(len(route) - 1, indices[-1] + 1)])))
    return bounds


class ClearanceAudit:
    def __init__(self, routes, dimensions, shared_suffix=None):
        self.routes = tuple(np.asarray(route) for route in routes)
        self.bounds = shared_occupancy(self.routes, dimensions, shared_suffix)
        self.shared_suffix = shared_suffix
        self.cleared = False

    def observe(self, positions):
        if self.bounds is None:
            return {"paired": False, "reason": "no_shared_occupancy"}
        progress = [route_progress(route, np.asarray(position))
                    for route, position in zip(self.routes, positions)]
        if any(distance > end for distance, (_, end) in zip(progress, self.bounds)):
            self.cleared = True
        return {"paired": not self.cleared, "progress_m": progress,
                "occupancy_bounds_m": self.bounds,
                "reason": "vehicle_cleared" if self.cleared else "shared_occupancy_not_cleared"}


def make_clearance_audit(env, coordinator, pair, local=False):
    routes = [coordinator.record_route_xy(env, v) for v in pair]
    suffix_start = None
    if local:
        lane_routes = [list(v.route or ()) for v in pair]
        shared_count = 0
        for first, second in zip(*(reversed(route) for route in lane_routes)):
            if first[:2] != second[:2]:
                break
            shared_count += 1
        if shared_count:
            suffix_start = [
                sum(len(coordinator.get_lane_xy(env, lane)[0]) for lane in route[:-shared_count])
                for route in lane_routes
            ]
    return ClearanceAudit(routes, [(v.LENGTH, v.WIDTH) for v in pair], suffix_start)


def retain_conflicts(env, coordinator, groups, active_pairs, local=False):
    """Extend original pairs until the sampled occupancy region is cleared."""
    original = {(g["vehicle_i"], g["vehicle_j"]): g for g in groups}
    for pair in original:
        if pair not in active_pairs:
            active_pairs[pair] = make_clearance_audit(env, coordinator, pair, local=local)
    retained = []
    for pair, audit in active_pairs.items():
        candidate = audit.observe([v.position for v in pair])
        if pair in original or not candidate["paired"]:
            continue
        first, second = pair
        distances = [max(0.0, start - progress)
                     for (start, _), progress in zip(audit.bounds, candidate["progress_m"])]
        groups.append({
            "vehicle_i": first, "vehicle_j": second,
            "vehicle_i speed": first.speed, "vehicle_j speed": second.speed,
            "vehicle_i distance to conflict": distances[0],
            "vehicle_j distance to conflict": distances[1],
        })
        retained.append({"vehicle_ids": [first.id, second.id], **candidate})
    return retained
