"""Conservative, sampled vehicle occupancy for offline conflict audits."""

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


def shared_occupancy(routes, dimensions):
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
    def __init__(self, routes, dimensions):
        self.routes = tuple(np.asarray(route) for route in routes)
        self.bounds = shared_occupancy(self.routes, dimensions)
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
