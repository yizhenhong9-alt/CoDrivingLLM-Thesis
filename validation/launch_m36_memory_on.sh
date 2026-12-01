#!/usr/bin/env bash
set -euo pipefail
cd /home/nclab/Yizhen/src/CoDrivingLLM-Thesis
launch=${1:?Provide a fresh M36 launcher directory}
case "$launch" in /home/nclab/Yizhen/runs/M36-launch-*) ;; *) exit 2 ;; esac
[ -d "$launch" ] && [ ! -e "$launch/run-directory.txt" ] || exit 2
run=$(mktemp -d /home/nclab/Yizhen/runs/M36-intersection-memory-on-seed0-XXXXXX)
printf '%s\n' "$run" > "$launch/run-directory.txt"
printf '%s\n' "$launch" > "$run/launcher-directory.txt"
finish() {
  code=$?
  trap - EXIT
  /home/nclab/Yizhen/envs/codriving-sim-py38/bin/python -B validation/collect_memory_batch.py "$run" || true
  printf 'Batch exit code: %s; result directory: %s\n' "$code" "$run"
  exit "$code"
}
trap finish EXIT
free -h > "$run/memory.txt"
df -h /home/nclab/Yizhen > "$run/disk.txt"
git -c safe.directory=/home/nclab/Yizhen/src/CoDrivingLLM-Thesis rev-parse HEAD > "$run/git-commit.txt"
git -c safe.directory=/home/nclab/Yizhen/src/CoDrivingLLM-Thesis status --short > "$run/git-status.txt"
printf 'M36 NEW label-json, empty corpus, exact search, seed0 ONLY; no automatic retry.\nRun: %s\n' "$run"
/home/nclab/Yizhen/envs/codriving-sim-py38/bin/python -B validation/run_m36_memory_on.py \
  --run-dir "$run" 2>&1 | tee "$run/console.txt"

