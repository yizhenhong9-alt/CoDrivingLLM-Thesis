#!/usr/bin/env bash
set -euo pipefail
cd /home/nclab/Yizhen/src/CoDrivingLLM-Thesis
run=$(mktemp -d /home/nclab/Yizhen/runs/M30-exact-traffic-XXXXXX)
finish() {
  code=$?
  trap - EXIT
  review=$(mktemp -d /home/nclab/Yizhen/runs/M30-review-XXXXXX)
  for name in acceptance.json memory-config.json manager-console.txt console.txt; do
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
    for episode in "$session"/traffic/*; do
      [ -d "$episode" ] || continue
      mkdir "$target/traffic/$(basename "$episode")"
      for item in "$episode"/*.json "$episode"/*.txt; do
        cp "$item" "$target/traffic/$(basename "$episode")/"
      done
    done
  done
  if [ -d "$run/service" ]; then
    mkdir "$review/service"
    for name in ready.json search-mode.json service-console.txt; do
      if [ -f "$run/service/$name" ]; then cp "$run/service/$name" "$review/service/"; fi
    done
  fi
  git -c safe.directory=/home/nclab/Yizhen/src/CoDrivingLLM-Thesis rev-parse HEAD > "$review/git-commit.txt"
  git -c safe.directory=/home/nclab/Yizhen/src/CoDrivingLLM-Thesis status --short > "$review/git-status.txt"
  printf '%s\n' "$run" > "$review/run-directory.txt"
  tar -czf "$review.tar.gz" -C "$(dirname "$review")" "$(basename "$review")"
  printf 'Exit: %s\nResult: %s\nReview archive: %s.tar.gz\n' "$code" "$run" "$review"
  exit "$code"
}
trap finish EXIT
printf 'M30 seed1 exact integration: max20 steps;1800 seconds; private396 copy.\nResult: %s\n' "$run"
/home/nclab/Yizhen/envs/codriving-sim-py38/bin/python -B validation/accept_exact_traffic.py \
  --run-dir "$run" 2>&1 | tee "$run/console.txt"
