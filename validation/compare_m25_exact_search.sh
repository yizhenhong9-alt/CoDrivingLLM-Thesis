#!/usr/bin/env bash
# Manual offline diagnostics only. No traffic, Qwen or memory HTTP service.
set -euo pipefail
cd /home/nclab/Yizhen/src/CoDrivingLLM-Thesis
run=$(mktemp -d /home/nclab/Yizhen/runs/M27-exact-search-XXXXXX)
finish() {
  code=$?
  trap - EXIT
  (
    cd "$run"
    for file in diagnosis-started.json diagnosis.json query-vector.json console.txt git-commit.txt git-status.txt; do
      if [ -f "$file" ]; then printf '%s\0' "$file"; fi
    done
  ) > "$run/review-files.list"
  tar -czf "${run}-review.tar.gz" -C "$run" --null -T "$run/review-files.list"
  printf '\nExit code: %s\nReview archive: %s-review.tar.gz\n' "$code" "$run"
  exit "$code"
}
trap finish EXIT
git -c safe.directory=/home/nclab/Yizhen/src/CoDrivingLLM-Thesis rev-parse HEAD > "$run/git-commit.txt"
git -c safe.directory=/home/nclab/Yizhen/src/CoDrivingLLM-Thesis status --porcelain=v1 > "$run/git-status.txt"
if [ -s "$run/git-status.txt" ]; then printf 'Checkout has edits; preserve and stop.\n'; exit 1; fi
export PYTHONDONTWRITEBYTECODE=1
/home/nclab/Yizhen/envs/memory-chroma0415-py312/bin/python -B \
  validation/compare_m25_exact_search.py --run-dir "$run" --repeats 5 \
  2>&1 | tee "$run/console.txt"
