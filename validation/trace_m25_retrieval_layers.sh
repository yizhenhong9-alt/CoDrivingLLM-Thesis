#!/usr/bin/env bash
# ONE isolated CPU MiniLM/query diagnostic, no Qwen/traffic/HTTP service.
set -euo pipefail
cd /home/nclab/Yizhen/src/CoDrivingLLM-Thesis
run=$(mktemp -d /home/nclab/Yizhen/runs/M26-retrieval-layers-XXXXXX)
finish() {
  code=$?
  trap - EXIT
  tar -czf "${run}-review.tar.gz" --exclude='./work/database-copy' --exclude='./work/runtime' -C "$run" .
  printf '\nDiagnostic exit code: %s\nReview archive: %s-review.tar.gz\n' "$code" "$run"
  exit "$code"
}
trap finish EXIT
export PYTHONDONTWRITEBYTECODE=1
git -c safe.directory=/home/nclab/Yizhen/src/CoDrivingLLM-Thesis rev-parse HEAD > "$run/git-commit.txt"
git -c safe.directory=/home/nclab/Yizhen/src/CoDrivingLLM-Thesis status --porcelain=v1 > "$run/git-status.txt"
if [ -s "$run/git-status.txt" ]; then printf 'Dirty checkout; preserve edits and stop.\n'; exit 1; fi
mkdir "$run/work"
/home/nclab/Yizhen/envs/memory-chroma0415-py312/bin/python -B \
  validation/trace_m25_retrieval_layers.py --run-dir "$run/work" \
  2>&1 | tee "$run/console.txt"
