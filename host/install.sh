#!/usr/bin/env bash
# host の常駐の 3 つ（node_exporter・Prometheus の agent・container の値を取る job）を入れて起こす。
# 先に `brew install prometheus node_exporter` と `brew pin prometheus node_exporter` を打っておく（docs/run.md）。
# 打ち直してよい（置いた file を書き直し、動いている常駐は起こし直す）。
#
#   host/install.sh            本当に入れる（~/Library の下に置き、launchctl で起こす）
#   host/install.sh --root D   D を home と見て file を置くだけ（brew と launchctl を見ない・打たない。試験用）
set -euo pipefail

here=$(cd "$(dirname "$0")" && pwd)
root=""
if [ "${1:-}" = "--root" ]; then
  root=${2:?--root の後に folder を書く}
elif [ $# -gt 0 ]; then
  echo "知らない引数: $*" >&2
  exit 2
fi

home=${root:-$HOME}
data="$home/Library/Application Support/machine-metrics"
logs="$home/Library/Logs/machine-metrics"
agents="$home/Library/LaunchAgents"
labels=(node-exporter agent job)
prefix=io.github.uraitakahito.machine-metrics

if [ -z "$root" ]; then
  brew_prefix=$(brew --prefix)
  for bin in prometheus node_exporter; do
    if [ ! -x "$brew_prefix/bin/$bin" ]; then
      echo "$brew_prefix/bin/$bin が無い。先に brew install prometheus node_exporter を打つ" >&2
      exit 1
    fi
  done
else
  brew_prefix=/opt/homebrew
fi

mkdir -p "$data/bin" "$data/textfile" "$data/agent-data" "$logs" "$agents"
install -m 0755 "$here/../job/machine_metrics_job.py" "$data/bin/machine_metrics_job.py"
install -m 0644 "$here/agent.yml" "$data/agent.yml"

# plist のひな形の @BREW@・@DATA@・@LOGS@ を埋める（path は XML の字に入るので、& < > を含む path は断る）。
case "$home" in *[\&\<\>]*) echo "home の path に & < > が在るので plist に書けない: $home" >&2; exit 1 ;; esac
for name in "${labels[@]}"; do
  out="$agents/$prefix.$name.plist"
  sed -e "s|@BREW@|$brew_prefix|g" -e "s|@DATA@|$data|g" -e "s|@LOGS@|$logs|g" \
    "$here/launchd/$name.plist.in" >"$out.tmp"
  mv "$out.tmp" "$out"
  if [ -z "$root" ]; then
    plutil -lint "$out" >/dev/null
  fi
done

if [ -n "$root" ]; then
  echo "置いた（起こしていない）: $home"
  exit 0
fi

uid=$(id -u)
# 動いていれば外してから入れ直す（plist の変更を読ませるため）。bootout は、launchd が外し終える前に返ることがあり、
# 直後の bootstrap が「Bootstrap failed: 5: Input/output error」で落ちうるので、外れるまで待ち、bootstrap も間を置いて試し直す。
# 1 つが入らなくても、残りは入れてから、入らなかった物を出して 1 で終わる。
failed=()
for name in "${labels[@]}"; do
  target="gui/$uid/$prefix.$name"
  launchctl bootout "$target" 2>/dev/null || true
  for _ in $(seq 1 20); do
    launchctl print "$target" >/dev/null 2>&1 || break
    sleep 0.5
  done
  ok=""
  for try in 1 2 3; do
    if launchctl bootstrap "gui/$uid" "$agents/$prefix.$name.plist"; then
      ok=1
      break
    fi
    echo "$name の bootstrap が落ちた（$try 度目）。2 秒待って試し直す" >&2
    sleep 2
  done
  [ -n "$ok" ] || failed+=("$name")
done
if [ "${#failed[@]}" -gt 0 ]; then
  echo "入らなかった: ${failed[*]}（launchctl print ${prefix}… で様子を見て、install.sh を打ち直す）" >&2
  exit 1
fi
echo "入れて起こした: ${labels[*]}（確かめは docs/run.md の「host に入れる」）"
