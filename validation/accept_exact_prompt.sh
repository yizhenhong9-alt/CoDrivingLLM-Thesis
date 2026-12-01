#!/usr/bin/env bash
set -euo pipefail
cd /home/nclab/Yizhen/src/CoDrivingLLM-Thesis
run=$(mktemp -d /home/nclab/Yizhen/runs/M28-exact-prompt-XXXXXX)
finish() {
  code=$?
  trap - EXIT
  review=$(mktemp -d /home/nclab/Yizhen/runs/M28-review-XXXXXX)
  for name in acceptance.json source-integrity.json console.txt; do
    if [ -f "$run/$name" ]; then cp "$run/$name" "$review/"; fi
  done
  if [ -d "$run/service" ]; then
    mkdir "$review/service"
    for name in ready.json search-mode.json service-console.txt; do
      if [ -f "$run/service/$name" ]; then cp "$run/service/$name" "$review/service/"; fi
    done
  fi
  printf '%s\n' "$run" > "$review/run-directory.txt"
  git -c safe.directory=/home/nclab/Yizhen/src/CoDrivingLLM-Thesis rev-parse HEAD > "$review/git-commit.txt"
  git -c safe.directory=/home/nclab/Yizhen/src/CoDrivingLLM-Thesis status --short > "$review/git-status.txt"
  tar -czf "$review.tar.gz" -C "$(dirname "$review")" "$(basename "$review")"
  printf 'Exit: %s\nResult: %s\nReview archive: %s.tar.gz\n' "$code" "$run" "$review"
  exit "$code"
}
trap finish EXIT
printf 'Read-only M28 acceptance: %s\nNo Qwen weights or simulation.\n' "$run"
/home/nclab/Yizhen/envs/codriving-sim-py38/bin/python -B validation/accept_exact_prompt.py --run-dir "$run" 2>&1 | tee "$run/console.txt"
