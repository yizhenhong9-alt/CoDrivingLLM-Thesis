"""Run the author policy with a loopback Qwen endpoint."""
import argparse
import json
import os
from contextlib import ExitStack
from pathlib import Path

from llm_controller.qwen import MODEL, LocalQwen

SCENES = {
    "intersection": ("intersection-multi-agent-v0", {}),
    "merge": ("merge-multi-agent-v0", {
        "simulation_frequency": 20, "policy_frequency": 5, "duration": 40,
    }),
    "highway": ("highway-v0", {
        "action": {
            "type": "MultiAgentAction",
            "action_config": {"type": "DiscreteMetaAction"},
        },
        "action_masking": False,
    }),
}


def arguments(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scene", choices=SCENES, default="intersection")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--episodes", type=int, default=1)
    parser.add_argument("--max-steps", type=int)
    parser.add_argument("--port", type=int)
    parser.add_argument("--timeout", type=float, default=120)
    parser.add_argument("--max-tokens", type=int, default=1024)
    parser.add_argument("--output-mode", choices=("author", "schema"), default="author")
    parser.add_argument("--memory", choices=("off", "on"), default="off",
                        help="Enable the author's retrieval and online memory updates")
    parser.add_argument("--memory-dir", type=Path,
                        help="Private Chroma directory for this scene and memory experiment")
    parser.add_argument("--memory-python", type=Path,
                        help="Python executable in the separate Chroma environment")
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--embedding-port", type=int,
                        help="Port of your Spark loopback CPU MiniLM service")
    parser.add_argument("--embedding-schema",
                        help="Query schema used to start the CPU MiniLM service")
    parser.add_argument("--stop-on-all-arrivals", action="store_true",
                        help="Stop once every controlled vehicle reaches its planned exit")
    parser.add_argument("--audit-memory", action="store_true",
                        help="Log an exact cosine comparison without changing retrieval")
    parser.add_argument("--video", action="store_true")
    parser.add_argument("--smoke", action="store_true",
                        help="Run one deterministic IDLE step per episode without a model")
    args = parser.parse_args(argv)
    if args.episodes < 1 or (args.max_steps is not None and args.max_steps < 1):
        parser.error("episodes and max-steps must be positive")
    if args.timeout <= 0 or args.max_tokens < 1:
        parser.error("timeout and max-tokens must be positive")
    if not args.smoke and (args.port is None or not 1 <= args.port <= 65535):
        parser.error("model runs require the port of your Spark loopback endpoint")
    if args.memory == "on":
        if (args.smoke or args.memory_dir is None or args.memory_python is None
                or not args.embedding_schema
                or args.embedding_port is None or not 1 <= args.embedding_port <= 65535):
            parser.error("--memory on requires --memory-dir, --memory-python, --embedding-port and --embedding-schema")
    elif any(value is not None for value in (args.memory_dir, args.memory_python,
                                             args.embedding_port, args.embedding_schema)):
        parser.error("Memory directory, worker and embedding options require --memory on")
    if args.stop_on_all_arrivals and args.scene == "highway":
        parser.error("Highway has no author destination-arrival predicate")
    if args.audit_memory and args.memory != "on":
        parser.error("--audit-memory requires --memory on")
    return args


def road_state(env):
    return [{"id": getattr(v, "id", None), "label": str(v).split(":")[0],
             "controlled": v in env.controlled_vehicles,
             "position": v.position.tolist(), "speed": v.speed, "heading": v.heading,
             "lane": v.lane_index, "route": getattr(v, "route", None),
             "crashed": bool(v.crashed)}
            for v in env.road.vehicles]


def run_episode(env, args, client, seed, folder, memory=None):
    from llm_controller.llm_agent_action import LlmAgent_action_module
    from llm_controller.llm_agent_negotiation_system import LlmAgent_negotiation_module

    env.reset(is_training=False, testing_seeds=seed)
    vehicles = tuple(env.controlled_vehicles)
    destinations = {v: v.route[-1][1] for v in vehicles if getattr(v, "route", None)}
    arrivals = {}
    collisions = set()
    with ExitStack() as stack:
        log = stack.enter_context((folder / "events.jsonl").open("x", encoding="utf-8"))

        def record(event, **fields):
            print(json.dumps({"event": event, **fields}, ensure_ascii=False, default=str),
                  file=log, flush=True)

        writer = None
        if args.video:
            import imageio.v2 as imageio
            writer = stack.enter_context(imageio.get_writer(folder / "trajectory.mp4", fps=30))
        if client is not None:
            client.record = record
        if memory is not None:
            memory.audit_record = record if args.audit_memory else None
        record("episode_start", seed=seed, scene=args.scene, memory=args.memory, smoke=args.smoke,
               output_mode=args.output_mode,
               memory_dir=str(args.memory_dir.resolve()) if memory is not None else None,
               memory_python=str(args.memory_python.absolute()) if memory is not None else None,
               embedding_manifest=memory.embedding_manifest if memory is not None else None,
               model=MODEL if client else None, max_tokens=args.max_tokens,
               stop_on_all_arrivals=args.stop_on_all_arrivals,
               destinations={v.id: destination for v, destination in destinations.items()})
        step = 0
        try:
            if args.stop_on_all_arrivals and (not vehicles or len(destinations) != len(vehicles)):
                raise ValueError("Each controlled vehicle must have a planned destination")
            while True:
                record("decision_state", step=step + 1, vehicles=road_state(env))
                chooser = LlmAgent_action_module(env, client)
                if args.smoke:
                    actions = tuple(chooser.get_action_id_from_name("IDLE", chooser.ACTIONS_ALL)
                                    for _ in env.controlled_vehicles)
                else:
                    coordinator = LlmAgent_negotiation_module(env, client)
                    prompt, conflicts = coordinator.llm_controller_run(env)
                    record("negotiation_audit", step=step + 1, conflicts=conflicts,
                           parsed_by_vehicle={
                               v.id: chooser.extract_vehicle_conflicts(prompt, str(v).split(":")[0])
                               for v in vehicles
                           })
                    decisions = chooser.llm_controller_run(
                        env, prompt, conflicts, env.controlled_vehicles, memory)
                    actions = tuple(int(action[0]) for action in decisions)
                _, reward, done, info = env.step(actions, env)
                step += 1
                for v in vehicles:
                    if v.crashed:
                        collisions.add(v.id)
                    if (hasattr(env, "has_arrived") and v in destinations
                            and v.lane_index[1] == destinations[v] and env.has_arrived(v)):
                        arrivals.setdefault(v.id, {"step": step, "simulation_tick": env.time})
                all_arrived = args.stop_on_all_arrivals and len(arrivals) == len(vehicles)
                record("step", step=step, actions=actions, reward=reward, done=done, info=info,
                       executed_actions=getattr(env, "new_action", actions),
                       arrivals=arrivals, collision_vehicle_ids=sorted(collisions),
                       vehicles=road_state(env))
                if writer is not None:
                    writer.append_data(env.render("rgb_array"))
                if all_arrived or done or args.smoke or step == args.max_steps:
                    if args.smoke:
                        outcome = "smoke"
                    elif collisions:
                        outcome = "collision"
                    elif all_arrived:
                        outcome = "all_arrived"
                    else:
                        outcome = "environment_done" if done else "step_limit"
                    record("episode_end", steps=step, outcome=outcome, arrivals=arrivals,
                           collision_vehicle_ids=sorted(collisions))
                    return
        except Exception as error:
            record("episode_error", step=step + 1, error=repr(error))
            raise
        finally:
            if client is not None:
                client.record = None
            if memory is not None:
                memory.audit_record = None


def main(argv=None):
    args = arguments(argv)
    client = None
    if not args.smoke:
        client = LocalQwen(args.port, args.timeout, args.max_tokens, args.output_mode)
        client.preflight()

    os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
    os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
    import gym
    import highway_env  # Registers the bundled environments.

    args.output_dir.mkdir(parents=True, exist_ok=False)
    env_id, config = SCENES[args.scene]
    env = gym.make(env_id, config=dict(config, offscreen_rendering=True)).unwrapped
    try:
        memory = None
        if args.memory == "on":
            from llm_controller.memory_client import MemoryClient
            memory = MemoryClient(
                args.memory_python.absolute(), env.spec.id, args.memory_dir.resolve(),
                embedding_port=args.embedding_port,
                embedding_schema=args.embedding_schema)
        for episode in range(args.episodes):
            folder = args.output_dir / f"episode-{episode:03d}"
            folder.mkdir()
            run_episode(env, args, client, args.seed + episode, folder, memory)
    finally:
        try:
            if memory is not None:
                memory.close()
        finally:
            env.close()


if __name__ == "__main__":
    main()
