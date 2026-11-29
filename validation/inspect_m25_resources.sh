#!/usr/bin/env bash
# Read-only shared-host snapshot. Never stops/restarts services or modifies peers.
set -euo pipefail
report=$(mktemp -d /home/nclab/Yizhen/runs/M25-resource-check-XXXXXX)
{
  date -Is
  hostname
  uptime
  free -h
  df -h /home/nclab/Yizhen
  nvidia-smi
  ps -eo pid,ppid,pcpu,pmem,rss,etime,comm --sort=-rss | head -n 31 || true
  vmstat 1 5
  for metric in cpu memory io; do
    printf '\nPressure: %s\n' "$metric"
    cat "/proc/pressure/$metric"
  done
  printf '\nListening experiment ports (read-only)\n'
  ss -ltn '( sport = :18080 or sport = :18082 )'
} > "$report/resources.txt" 2>&1
cat "$report/resources.txt"
tar -czf "${report}.tar.gz" -C "$report" resources.txt
printf '\nResource archive: %s.tar.gz\n' "$report"
