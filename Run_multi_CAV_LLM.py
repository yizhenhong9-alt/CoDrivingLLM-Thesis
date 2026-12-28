"""Run reproducible Qwen driving simulations and optional trajectory exports."""
import argparse
from contextlib import ExitStack
import json
import math
import os
from pathlib import Path
import subprocess
from urllib.error import URLError

from llm_controller.qwen import MODEL, InvalidReply, LocalQwen


SCENES = {
    "intersection": ("intersection-multi-agent-v0", {}),
    "merge": ("merge-multi-agent-v0", {"simulation_frequency": 20, "policy_frequency": 5, "duration": 40}),
    "highway": ("highway-v0", {
        "action": {"type": "MultiAgentAction", "action_config": {"type": "DiscreteMetaAction"}},
        "action_masking": False,
    }),
}


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scene", choices=SCENES, default="intersection")
    parser.add_argument("--negotiation", choices=("on", "off"), default="on")
    parser.add_argument("--negotiation-format", choices=("strict", "author"), default="strict",
                        help="Use strict JSON validation or the author's permissive extraction")
    parser.add_argument("--predict-missing-routes", action="store_true",
                        help="Include short-horizon CAV conflicts when a planned route is missing")
    parser.add_argument("--conflict-rule", choices=("original", "clearance", "local-clearance"), default="original",
                        help="Optionally retain detected intersection pairs until route occupancy clears")
    parser.add_argument("--memory", choices=("on", "off"), default="off")
    parser.add_argument("--memory-dir", type=Path)
    resets = parser.add_mutually_exclusive_group()
    resets.add_argument("--seed", nargs="+", type=int)
    resets.add_argument("--episodes", type=int,
                        help="Reuse one environment and call env.reset() once per episode")
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--video", action="store_true")
    parser.add_argument("--xlsx", action="store_true")
    parser.add_argument("--port", type=int, default=18080)
    parser.add_argument("--timeout", type=float, default=120)
    parser.add_argument("--max-tokens", type=int, default=256)
    parser.add_argument("--max-steps", type=int)
    parser.add_argument("--stop-on-all-arrivals", action="store_true",
                        help="End intersection episodes at the first tick all CAVs have reached their destinations")
    parser.add_argument("--depart-arrived", action="store_true",
                        help="Let arrived intersection CAVs leave through their assigned exit")
    args = parser.parse_args(argv)
    if args.negotiation_format == "author" and args.negotiation != "on":
        parser.error("--negotiation-format author requires negotiation on")
    if args.predict_missing_routes and (args.scene != "intersection" or args.negotiation != "on"):
        parser.error("--predict-missing-routes requires intersection with negotiation on")
    if args.conflict_rule != "original" and args.scene != "intersection":
        parser.error("Clearance conflict rules are only supported for intersection")
    if args.episodes is None and args.seed is None:
        args.seed = [0]
    if args.seed is not None and (len(set(args.seed)) != len(args.seed)
                                  or any(not 0 <= seed < 2**32 for seed in args.seed)):
        parser.error("--seed requires distinct unsigned 32-bit integers")
    if args.episodes is not None and args.episodes <= 0:
        parser.error("--episodes must be positive")
    if args.stop_on_all_arrivals and args.scene != "intersection":
        parser.error("--stop-on-all-arrivals is only supported for intersection")
    if args.depart_arrived and not args.stop_on_all_arrivals:
        parser.error("--depart-arrived requires --stop-on-all-arrivals")
    if not 1 <= args.port <= 65535 or not math.isfinite(args.timeout) or args.timeout <= 0 or args.max_tokens <= 0:
        parser.error("Invalid model port, timeout or token limit")
    if args.max_steps is not None and args.max_steps <= 0:
        parser.error("--max-steps must be positive")
    if args.memory == "on" and (args.memory_dir is None or not os.environ.get("OPENAI_API_KEY")):
        parser.error("--memory on requires --memory-dir and OPENAI_API_KEY for the original embeddings")
    if args.memory == "off" and args.memory_dir is not None:
        parser.error("--memory-dir requires --memory on")
    return args


def write_json(path, value):
    with path.open("w", encoding="utf-8") as stream:
        json.dump(value, stream, indent=2, default=str)
        stream.write("\n")


def record_frame(env, video, workbook):
    if video is not None:
        video.append_data(env.render(mode="rgb_array"))
    if workbook is not None:
        seconds = env.time / env.config["simulation_frequency"]
        for vehicle in env.road.vehicles:
            name = str(vehicle.id)
            if name not in workbook.sheetnames:
                workbook.create_sheet(name).append(("t", "x", "y", "v", "theta", "is_cav"))
            workbook[name].append((seconds, float(vehicle.position[0]), float(vehicle.position[1]),
                                   float(vehicle.speed), float(vehicle.heading),
                                   vehicle in env.controlled_vehicles))


def run_episode(env, client, args, seed, directory):
    from llm_controller.reproduction import choose_actions

    if seed is None:
        env.reset()
    else:
        env.reset(is_training=False, testing_seeds=seed)
    vehicles = tuple(env.controlled_vehicles)
    if not vehicles or any(vehicle not in env.road.vehicles for vehicle in vehicles):
        raise RuntimeError("A controlled vehicle is missing from the initialized road")
    destinations = {vehicle: vehicle.route[-1][1] for vehicle in vehicles if vehicle.route}
    arrivals = set()
    active_pairs = {} if args.conflict_rule != "original" else None
    if args.stop_on_all_arrivals:
        env.track_destination_arrivals(destinations, depart_arrived=args.depart_arrived)
    next_id = len(env.road.vehicles)
    memory = None
    if args.memory == "on":
        from llm_controller.memory import DrivingMemory
        memory = DrivingMemory(env, args.memory_dir)
    report = {
        "seed": seed, "outcome": "running", "steps": 0, "environment_config": env.config,
        "initial_vehicles": [
            {"id": v.id, "position": list(map(float, v.position)), "heading": float(v.heading),
             "speed": float(v.speed), "lane": v.lane_index, "route": list(v.route) if v.route is not None else None,
             "is_cav": v in vehicles}
            for v in env.road.vehicles
        ],
    }
    video = workbook = None
    with ExitStack() as resources:
        if args.video:
            import imageio.v2 as imageio
            fps = env.config["simulation_frequency"] / (
                env.config["simulation_frequency"] // env.config["policy_frequency"])
            video = resources.enter_context(imageio.get_writer(str(directory / "trajectory.mp4"), fps=fps))
        if args.xlsx:
            from openpyxl import Workbook
            workbook = Workbook()
            workbook.remove(workbook.active)
            resources.callback(workbook.save, directory / "trajectory.xlsx")
        log = resources.enter_context((directory / "calls.jsonl").open("w", encoding="utf-8"))

        def write_event(event):
            log.write(json.dumps(dict(step=report["steps"], **event)) + "\n")
            log.flush()

        record_frame(env, video, workbook)
        while args.max_steps is None or report["steps"] < args.max_steps:
            try:
                actions = choose_actions(env, client, args.negotiation == "on", memory, write_event,
                                         active_pairs=active_pairs,
                                         predict_missing_routes=args.predict_missing_routes,
                                         local_clearance=args.conflict_rule == "local-clearance",
                                         author_negotiation=args.negotiation_format == "author")
            except InvalidReply as exc:
                report.update(outcome="invalid_reply", error=str(exc))
                break
            except (URLError, TimeoutError, OSError, RuntimeError, KeyError, ValueError) as exc:
                report.update(outcome="execution_error", error=f"{type(exc).__name__}: {exc}")
                break
            _, _, done, _ = env.step(actions, env)
            log.write(json.dumps({"stage": "applied", "step": report["steps"], "actions": actions}) + "\n")
            log.flush()
            report["steps"] += 1
            for vehicle in env.road.vehicles:
                if not hasattr(vehicle, "id"):
                    vehicle.id = next_id
                    next_id += 1
            record_frame(env, video, workbook)
            if args.stop_on_all_arrivals:
                arrivals.update(env.destination_arrival_ticks)
            else:
                arrivals.update(v.id for v, destination in destinations.items()
                                if v.lane_index[1] == destination and env.has_arrived(v))
            crashes = [v.id for v in vehicles if v.crashed]
            if crashes:
                report.update(outcome="collision", crashed_vehicle_ids=crashes)
                break
            if done:
                if len(arrivals) == len(vehicles):
                    outcome = "success"
                elif args.scene == "highway":
                    outcome = "highway_completed"
                elif any(not v.on_road for v in vehicles) and env.config["offroad_terminal"]:
                    outcome = "offroad"
                else:
                    outcome = "environment_terminal_without_all_arrivals"
                report["outcome"] = outcome
                break
        if report["outcome"] == "running":
            report["outcome"] = "step_limit"
    report["arrived_vehicle_ids"] = sorted(arrivals)
    if args.depart_arrived:
        report["departure_ticks"] = env.departure_ticks
    if args.stop_on_all_arrivals:
        report["arrival_ticks"] = env.destination_arrival_ticks
        report["arrived_vehicle_ids"] = sorted(env.destination_arrival_ticks)
    report["simulated_seconds"] = env.time / env.config["simulation_frequency"]
    return report


def main(argv=None):
    args = parse_args(argv)
    if args.video:
        os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
    import gym
    import highway_env  # Registers the local environments.

    client = LocalQwen(args.port, args.timeout, args.max_tokens)
    client.preflight()
    settings = dict(vars(args), model=MODEL, temperature=0)
    root = Path(__file__).resolve().parent
    git = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"],
                         capture_output=True, text=True)
    settings["git_commit"] = git.stdout.strip() if git.returncode == 0 else None
    status = subprocess.run(["git", "-C", str(root), "status", "--porcelain"],
                            capture_output=True, text=True)
    settings["git_dirty"] = bool(status.stdout.strip()) if status.returncode == 0 else None
    args.output_dir.mkdir(parents=True, exist_ok=False)
    write_json(args.output_dir / "run.json", settings)
    results = []
    name, config = SCENES[args.scene]
    seeds = args.seed if args.episodes is None else [None] * args.episodes
    with ExitStack() as batch_resources:
        shared_env = None
        if args.episodes is not None:
            shared_env = gym.make(name, config=dict(config, offscreen_rendering=True)).unwrapped
            batch_resources.callback(shared_env.close)
        for episode, seed in enumerate(seeds):
            label = f"episode-{episode}" if seed is None else f"seed-{seed}"
            directory = args.output_dir / label
            directory.mkdir()
            with ExitStack() as episode_resources:
                env = shared_env
                if env is None:
                    env = gym.make(name, config=dict(config, offscreen_rendering=True)).unwrapped
                    episode_resources.callback(env.close)
                reset_seed = env.seed if seed is None else seed
                try:
                    report = run_episode(env, client, args, seed, directory)
                except Exception as exc:
                    report = {"seed": seed, "outcome": "execution_error",
                              "error": f"{type(exc).__name__}: {exc}"}
            if seed is None:
                report.update(episode=episode, reset_seed=reset_seed)
            write_json(directory / "result.json", report)
            results.append(report)
            write_json(args.output_dir / "summary.json", [
                {key: value for key, value in result.items() if key != "initial_vehicles"}
                for result in results
            ])
            print(f"{label.replace('-', ' ', 1)}: {report['outcome']}", flush=True)
            if args.memory == "on" and report["outcome"] in ("invalid_reply", "execution_error"):
                break
    return int(any(result["outcome"] in ("invalid_reply", "execution_error") for result in results))


if __name__ == "__main__":
    raise SystemExit(main())
