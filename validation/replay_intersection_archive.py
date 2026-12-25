"""Replay archived intersection decisions without contacting a model."""
import argparse
import json
import math
from pathlib import Path
import sys
import tarfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import gym
import highway_env
from llm_controller.llm_agent_negotiation_system import LlmAgent_negotiation_module
from llm_controller.conflict_clearance import make_clearance_audit
from llm_controller.short_horizon_conflicts import predict_pair


def vehicle_state(vehicle, controlled):
    return dict(id=vehicle.id, position=list(map(float, vehicle.position)),
                heading=float(vehicle.heading), speed=float(vehicle.speed),
                lane=vehicle.lane_index, route=list(vehicle.route)
                if vehicle.route is not None else None, is_cav=vehicle in controlled)


def load_case(archive, mode, episode):
    if archive.is_dir():
        with (archive / "result.json").open(encoding="utf-8") as stream:
            record = json.load(stream)
        with (archive / "calls.jsonl").open(encoding="utf-8") as stream:
            return record, [json.loads(line) for line in stream]
    with tarfile.open(archive, "r:gz") as bundle:
        suffix = f"/negotiation-{mode}/episode-{episode}/result.json"
        result, = (member for member in bundle.getmembers() if member.name.endswith(suffix))
        record = json.load(bundle.extractfile(result))
        calls = [json.loads(line) for line in bundle.extractfile(
            result.name.rsplit("/", 1)[0] + "/calls.jsonl")]
    return record, calls


def trace_pair(env, pair):
    by_id = {v.id: v for v in env.controlled_vehicles}
    coordinator = LlmAgent_negotiation_module(env)
    directions = []
    for first, second in (pair, pair[::-1]):
        trace = dict(first=first, second=second)
        trace["detected"], _ = coordinator.is_conflict(env, by_id[first], by_id[second], trace=trace)
        directions.append(trace)
    return dict(vehicles=[vehicle_state(by_id[i], env.controlled_vehicles) for i in pair],
                directions=directions, paired=all(d["detected"] for d in directions))


def describe_clearance_by_lane(env, coordinator, vehicles, clearance):
    """Locate the frozen occupancy bounds on the actual sampled lane sequence."""
    if clearance.bounds is None:
        return []
    routes = [list(vehicle.route or ()) for vehicle in vehicles]
    lane_keys = [{tuple(index[:2]) for index in route} for route in routes]
    shared = lane_keys[0] & lane_keys[1]
    report = []
    for vehicle, route, samples, (entry, exit_) in zip(
            vehicles, routes, clearance.routes, clearance.bounds):
        progress = [0.0]
        for first, second in zip(samples, samples[1:]):
            progress.append(progress[-1] + math.dist(first, second))
        offset = 0
        lanes = []
        for index in route:
            x, _ = coordinator.get_lane_xy(env, index)
            end = offset + len(x)
            lower, upper = progress[offset], progress[end - 1]
            overlap = max(0.0, min(upper, exit_) - max(lower, entry))
            lanes.append(dict(lane=index, shared=tuple(index[:2]) in shared,
                              progress_m=[lower, upper], occupancy_overlap_m=overlap))
            offset = end
        report.append(dict(vehicle_id=vehicle.id, lanes=lanes))
    return report


def replay(archive, mode, episode, pair, window, stop_on_arrivals, compare_clearance=False,
           compare_short_horizon=False, compare_local_clearance=False):
    record, calls = load_case(archive, mode, episode)
    actions = [event for event in calls if event["stage"] == "applied"]
    negotiations = {event["step"]: event for event in calls if event["stage"] == "negotiation"}
    retained = {event["step"]: {frozenset(pair["vehicle_ids"]) for pair in event["pairs"]}
                for event in calls if event["stage"] == "retained_conflicts"}
    predicted = {event["step"]: {frozenset(pair["vehicle_ids"]) for pair in event["pairs"]}
                 for event in calls if event["stage"] == "predicted_conflicts"}
    if [event["step"] for event in actions] != list(range(record["steps"])):
        raise ValueError("Archived actions are incomplete or out of order")
    env = gym.make("intersection-multi-agent-v0", config=record["environment_config"]).unwrapped
    try:
        reset_seed = record.get("reset_seed", record.get("seed"))
        env.reset(is_training=False, testing_seeds=reset_seed)
        controlled = tuple(env.controlled_vehicles)
        initial = [vehicle_state(v, controlled) for v in env.road.vehicles]
        if json.loads(json.dumps(initial)) != record["initial_vehicles"]:
            raise ValueError("Initial state differs from archive; replay stopped")
        destinations = {vehicle: vehicle.route[-1][1] for vehicle in controlled}
        report = dict(mode=mode, episode=episode, reset_seed=reset_seed,
                      archived_outcome=record["outcome"], pair_trace=[], arrival_ticks={},
                      collision=None, stop_on_all_arrivals=stop_on_arrivals)
        if stop_on_arrivals:
            env.track_destination_arrivals(destinations)
        if compare_short_horizon:
            pair_vehicles = [next(v for v in controlled if v.id == i) for i in pair]
            report["initial_pair_vehicles"] = [s for s in initial if s["id"] in pair]
            report["route_changes"] = {v.id: [] for v in pair_vehicles}
            previous_routes = {}
        original_road_step = env.road.step

        def observe_tick(dt):
            original_road_step(dt)
            tick = env.time + 1
            crashed = [v.id for v in controlled if v.crashed]
            if crashed:
                if report["collision"] is None:
                    report["collision"] = dict(tick=tick, vehicle_ids=crashed)
                return
            for vehicle, destination in destinations.items():
                if vehicle.lane_index[1] == destination and env.has_arrived(vehicle):
                    report["arrival_ticks"].setdefault(vehicle.id, tick)

        env.road.step = observe_tick
        next_id = len(env.road.vehicles)
        completed = 0
        done = False
        clearance = None
        if compare_clearance:
            by_id = {vehicle.id: vehicle for vehicle in controlled}
            compared_vehicles = [by_id[vehicle_id] for vehicle_id in pair]
            coordinator = LlmAgent_negotiation_module(env)
            report["clearance_activated_step"] = None
        for event in actions:
            step = event["step"]
            if compare_short_horizon:
                for vehicle in pair_vehicles:
                    route = tuple(vehicle.route or ())
                    if previous_routes.get(vehicle.id) != route:
                        report["route_changes"][vehicle.id].append({
                            "step": step, "tick": env.time, "route": route,
                            "lane": vehicle.lane_index,
                        })
                        previous_routes[vehicle.id] = route
            if compare_clearance:
                if clearance is None and any(
                    {int(label.rsplit("#", 1)[1]) for label in labels} == set(pair)
                    for labels in negotiations[step].get("pairs", [])
                ):
                    clearance = make_clearance_audit(env, coordinator, compared_vehicles)
                    report["clearance_activated_step"] = step
                    report["clearance_by_lane"] = describe_clearance_by_lane(
                        env, coordinator, compared_vehicles, clearance)
                    if compare_local_clearance:
                        local_clearance = make_clearance_audit(
                            env, coordinator, compared_vehicles, local=True)
                        report["local_clearance_by_lane"] = describe_clearance_by_lane(
                            env, coordinator, compared_vehicles, local_clearance)
                        report["shared_suffix_sample_indices"] = local_clearance.shared_suffix
                candidate = (clearance.observe([v.position for v in compared_vehicles])
                             if clearance is not None else
                             {"paired": False, "reason": "awaiting_original_pair"})
                if compare_local_clearance:
                    local_candidate = (local_clearance.observe([v.position for v in compared_vehicles])
                                       if clearance is not None else candidate)
            if pair and window[0] <= step <= window[1]:
                trace = trace_pair(env, pair)
                if compare_clearance:
                    trace["clearance_candidate"] = candidate
                if compare_local_clearance:
                    trace["local_clearance_candidate"] = local_candidate
                if compare_short_horizon:
                    trace["short_horizon_candidate"] = predict_pair(
                        env.road.network, pair_vehicles, env.config["simulation_frequency"])
                logged = negotiations[step]
                trace.update(step=step, archived_pairs=logged.get("pairs", []),
                             archived_skipped=logged.get("skipped"))
                if mode == "on":
                    archived = any({int(label.rsplit("#", 1)[1]) for label in labels} == set(pair)
                                   for labels in trace["archived_pairs"])
                    was_retained = frozenset(pair) in retained.get(step, set())
                    was_predicted = frozenset(pair) in predicted.get(step, set())
                    if (was_retained or was_predicted) and not archived:
                        raise ValueError(f"Retained pair missing from archived negotiation at step {step}")
                    trace["archived_retained"] = was_retained
                    trace["archived_predicted"] = was_predicted
                    if (archived and not was_retained and not was_predicted) != trace["paired"]:
                        raise ValueError(f"Replayed detector and archived pairs differ at step {step}")
                report["pair_trace"].append(trace)
            for vehicle in controlled:
                vehicle.speed = min(vehicle.speed, 5)
            _, _, done, _ = env.step(tuple(event["actions"]), env)
            completed += 1
            for vehicle in env.road.vehicles:
                if not hasattr(vehicle, "id"):
                    vehicle.id = next_id
                    next_id += 1
            if done:
                break
        if not stop_on_arrivals:
            crashed = (report["collision"] or {}).get("vehicle_ids", [])
            archived_crashes = record.get("crashed_vehicle_ids", [])
            archived_ticks = round(record["simulated_seconds"] * env.config["simulation_frequency"])
            if completed != record["steps"] or env.time != archived_ticks or crashed != archived_crashes:
                raise ValueError("Terminal step, tick or collision IDs differ from archive")
        report.update(steps=completed, ticks=env.time, terminal=bool(done),
                      all_arrival_tick=max(report["arrival_ticks"].values())
                      if len(report["arrival_ticks"]) == len(controlled) else None)
        return report
    finally:
        env.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path, help="Tar archive or live seed output directory")
    parser.add_argument("--mode", choices=("on", "off"), required=True)
    parser.add_argument("--episode", type=int)
    parser.add_argument("--pair", nargs=2, type=int)
    parser.add_argument("--window", nargs=2, type=int, default=(38, 44))
    parser.add_argument("--stop-on-all-arrivals", action="store_true")
    parser.add_argument("--compare-clearance", action="store_true",
                        help="Compare archived ON pairs with a frozen-route occupancy candidate")
    parser.add_argument("--compare-local-clearance", action="store_true",
                        help="Compare full and local occupancy, excluding shared downstream lanes")
    parser.add_argument("--compare-short-horizon", action="store_true",
                        help="Audit local lane continuations and route changes without altering actions")
    args = parser.parse_args()
    if args.compare_local_clearance:
        args.compare_clearance = True
    if not args.archive.is_dir() and args.episode is None:
        parser.error("--episode is required for tar archives")
    if args.compare_clearance and (args.mode != "on" or not args.pair
                                   or args.pair[0] == args.pair[1]):
        parser.error("--compare-clearance requires --mode on and two distinct vehicle IDs")
    if args.compare_short_horizon and (not args.pair or args.pair[0] == args.pair[1]):
        parser.error("--compare-short-horizon requires two distinct vehicle IDs")
    print(json.dumps(replay(args.archive, args.mode, args.episode,
                            args.pair, args.window, args.stop_on_all_arrivals,
                            args.compare_clearance, args.compare_short_horizon,
                            args.compare_local_clearance), indent=2))


if __name__ == "__main__":
    main()
