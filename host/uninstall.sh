#!/usr/bin/env bash
# host の常駐の 3 つを止めて外す。貯めた値・状態・log（~/Library/Application Support/machine-metrics と
# ~/Library/Logs/machine-metrics）は残す（消すなら手で）。Homebrew の物は外さない（docs/run.md の「戻す」）。
set -euo pipefail

agents="$HOME/Library/LaunchAgents"
prefix=io.github.uraitakahito.machine-metrics
uid=$(id -u)
for name in job agent node-exporter; do
  launchctl bootout "gui/$uid/$prefix.$name" 2>/dev/null || true
  rm -f "$agents/$prefix.$name.plist"
done
echo "止めて外した（値と log は残した）"
