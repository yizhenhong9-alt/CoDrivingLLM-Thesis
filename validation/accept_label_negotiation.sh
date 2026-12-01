#!/usr/bin/env bash
set -euo pipefail
cd /home/nclab/Yizhen/src/CoDrivingLLM-Thesis
run=$(mktemp -d /home/nclab/Yizhen/runs/M34-exact-qwen-XXXXXX)
finish() {
  code=$?
  trap - EXIT
  review=$(mktemp -d /home/nclab/Yizhen/runs/M34-review-XXXXXX)
  for name in replay-config.json preflight.json preflight-console.txt live-console.txt git-commit.txt git-status.txt; do
    if [ -f "$run/$name" ]; then cp "$run/$name" "$review/"; fi
  done
  shopt -s nullglob
  for session in "$run"/live/*; do
    [ -d "$session" ] || continue
    target="$review/live/$(basename "$session")"
    mkdir -p "$target/traffic"
    for item in "$session/result.json" "$session/server-console.txt" "$session/traffic-console.txt"; do
      if [ -f "$item" ]; then cp "$item" "$target/"; fi
    done
    if [ -f "$session/traffic/result.json" ]; then cp "$session/traffic/result.json" "$target/traffic/"; fi
  done
  printf '%s\n' "$run" > "$review/run-directory.txt"
  tar -czf "$review.tar.gz" -C "$(dirname "$review")" "$(basename "$review")"
  printf 'Exit: %s\nResult: %s\nReview archive: %s.tar.gz\n' "$code" "$run" "$review"
  exit "$code"
}
trap finish EXIT
git -c safe.directory=/home/nclab/Yizhen/src/CoDrivingLLM-Thesis rev-parse HEAD > "$run/git-commit.txt"
git -c safe.directory=/home/nclab/Yizhen/src/CoDrivingLLM-Thesis status --short > "$run/git-status.txt"
printf 'M34: twelve frozen negotiation requests; integer JSON then label JSON per scene; NO simulator/writes.\nResult: %s\n' "$run"
/home/nclab/Yizhen/envs/qwen-vllm034-py312/bin/python -B validation/prepare_label_negotiation.py \
  --run-dir "$run" 2>&1 | tee "$run/preflight-console.txt"
/home/nclab/Yizhen/envs/qwen-vllm034-py312/bin/python -B validation/run_qwen_live_session.py \
  --output-dir "$run/live" --memory-replay-config "$run/replay-config.json" 2>&1 | tee "$run/live-console.txt"
