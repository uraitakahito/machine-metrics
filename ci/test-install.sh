#!/usr/bin/env bash
# host/install.sh を --root で一時の folder に流し、置いた file を確かめる（launchd と brew には触らない）。
set -euo pipefail
cd "$(dirname "$0")/.."
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
root="$tmp/home dir"
mkdir -p "$root"
host/install.sh --root "$root" >/dev/null
data="$root/Library/Application Support/machine-metrics"
test -x "$data/bin/machine_metrics_job.py"
test -f "$data/agent.yml"
test -d "$data/textfile"
python3 - "$root" <<'PY'
import plistlib, sys, os
root = sys.argv[1]
agents = os.path.join(root, "Library", "LaunchAgents")
names = sorted(os.listdir(agents))
assert names == [
    "io.github.uraitakahito.machine-metrics.agent.plist",
    "io.github.uraitakahito.machine-metrics.job.plist",
    "io.github.uraitakahito.machine-metrics.node-exporter.plist",
], names
for n in names:
    with open(os.path.join(agents, n), "rb") as f:
        p = plistlib.load(f)
    assert p["Label"] + ".plist" == n, n
    assert p["RunAtLoad"] is True, n
    args = " ".join(p["ProgramArguments"])
    for k in ("@BREW@", "@DATA@", "@LOGS@"):
        assert k not in args and k not in p["StandardErrorPath"], (n, k)
    if n.endswith(".job.plist"):
        assert p["StartInterval"] == 30 and "KeepAlive" not in p, n
    else:
        assert p["KeepAlive"] is True, n
        assert "127.0.0.1:" in args, n
print("plist が 3 つ、みな読めた")
PY
# 打ち直しても通る。
host/install.sh --root "$root" >/dev/null
echo "install.sh の試験が通った"
