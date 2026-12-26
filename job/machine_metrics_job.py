#!/usr/bin/python3
"""container の値・memory pressure・process ごとの CPU を読み、node_exporter の textfile の file に書く。

launchd が 30 秒ごとに起こす（StartInterval）。1 回で 1 度読んで書き、終わる。
host の /usr/bin/python3（Command Line Tools の 3.9）で動くので、3.9 で動く字と標準の物だけを使う。
"""

import argparse
import fcntl
import json
import os
import subprocess
import sys
import time

PREFIX = "machine_metrics_"
PARTS = ("container", "pressure", "process")
TOP_N = 10
# 上位から外れた名の counter を残す長さ。過ぎると状態から消し、系列も出さない。
KEEP_SECONDS = 3600
NAME_MAX = 64
COMMAND_TIMEOUT = 25


# --- 読む -------------------------------------------------------------------


def parse_stats(text):
    """`container stats --no-stream --format json` の字を、container ごとの dict の list にする。"""
    rows = json.loads(text)
    if not isinstance(rows, list):
        raise ValueError("container stats の出力が list でない")
    out = []
    for row in rows:
        out.append(
            {
                "id": str(row["id"]),
                "cpu_seconds": int(row["cpuUsageUsec"]) / 1e6,
                "memory_usage_bytes": int(row["memoryUsageBytes"]),
                "memory_limit_bytes": int(row["memoryLimitBytes"]),
                "processes": int(row["numProcesses"]),
                "network_rx_bytes": int(row["networkRxBytes"]),
                "network_tx_bytes": int(row["networkTxBytes"]),
                "block_read_bytes": int(row["blockReadBytes"]),
                "block_write_bytes": int(row["blockWriteBytes"]),
            }
        )
    return out


def parse_pressure(text):
    """`sysctl -n kern.memorystatus_vm_pressure_level` の字（1・2・4）を数にする。"""
    level = int(text.strip())
    if level not in (1, 2, 4):
        raise ValueError("知らない memory pressure の値: %d" % level)
    return level


def parse_cputime(text):
    """ps の time の字を秒にする。

    macOS は `分:秒.cc` で、分は 60 を越えても時に繰り上げない（`1179:48.94`）。
    ほかの形（`時:分:秒`・`日-時:分:秒`。小数は有っても無くてもよい）も読む。
    """
    days = 0
    rest = text
    if "-" in text:
        head, rest = text.split("-", 1)
        days = int(head)
    parts = rest.split(":")
    if not 1 <= len(parts) <= 3:
        raise ValueError("知らない time の形: %r" % text)
    seconds = 0.0
    for part in parts:
        seconds = seconds * 60 + float(part)
    return days * 86400 + seconds


def short_name(comm):
    """comm（path のことがある）の最後の部分を、label に使う名にする。"""
    name = comm.rstrip("/").rsplit("/", 1)[-1] or comm
    return name[:NAME_MAX]


def parse_ps(text):
    """`LC_ALL=C ps -A -o pid=,lstart=,time=,comm=` の字を ((key, name, cpu 秒) の list, 読めない行の数) にする。

    key は pid と起きた時刻の組（同じ pid が別の process に替わっても取り違えない）。
    lstart は `Sun Dec 20 02:16:41 2026` の 5 語。comm は空白を含みうるので、残りを丸ごと取る。
    読めない行（語が足りない・time の字が知らない形）は飛ばして数える（1 行で process の部分をみな落とさない）。
    """
    out = []
    bad = 0
    for line in text.splitlines():
        if not line.strip():
            continue
        words = line.split(None, 7)
        try:
            if len(words) < 8:
                raise ValueError("語が足りない")
            cpu = parse_cputime(words[6])
        except ValueError:
            bad += 1
            continue
        start = " ".join(words[1:6])
        out.append(("%s|%s" % (words[0], start), short_name(words[7].strip()), cpu))
    return out, bad


# --- process の counter -----------------------------------------------------


def update_processes(state, procs, now):
    """前の回の状態と今の ps から、名ごとの CPU の counter を進める。

    - process ごとの増えは、同じ key（pid と起きた時刻）の前の回の CPU 時間との差。初めて見た key は 0。
    - 名ごとに増えを足し、この回の増えの上位 TOP_N の名と、もう counter を持つ名は自分の counter に、
      ほかは "other" に足す。どの counter も減らない。上位に入った名の counter は、入った時の増えから数え始める。
    - 上位に KEEP_SECONDS の間入らなかった名は、状態から消す（系列も出さなくなる）。
    新しい状態を返す。
    """
    prev = state.get("procs", {})
    totals = dict(state.get("totals", {}))
    seen = dict(state.get("seen", {}))

    deltas = {}
    cur = {}
    for key, name, cpu in procs:
        cur[key] = cpu
        before = prev.get(key)
        if before is None:
            continue
        delta = cpu - before
        if delta > 0:
            deltas[name] = deltas.get(name, 0.0) + delta

    ranked = sorted(deltas.items(), key=lambda kv: (-kv[1], kv[0]))
    top = [name for name, _ in ranked if name != "other"][:TOP_N]
    own = set(top) | set(n for n in deltas if n in totals and n != "other")
    other = sum(d for name, d in ranked if name not in own)
    for name in own:
        totals[name] = totals.get(name, 0.0) + deltas[name]
    for name in top:
        seen[name] = now
    totals["other"] = totals.get("other", 0.0) + other

    for name in list(totals):
        if name != "other" and now - seen.get(name, now) > KEEP_SECONDS:
            del totals[name]
            seen.pop(name, None)

    return {"procs": cur, "totals": totals, "seen": seen}


# --- 書く -------------------------------------------------------------------


def escape_label(value):
    return value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


def fmt(value):
    if isinstance(value, float):
        return repr(value)
    return str(value)


class Writer:
    def __init__(self):
        self.lines = []
        self.declared = set()

    def metric(self, name, kind, help_text, value, labels=None):
        full = PREFIX + name
        if full not in self.declared:
            self.declared.add(full)
            self.lines.append("# HELP %s %s" % (full, help_text))
            self.lines.append("# TYPE %s %s" % (full, kind))
        if labels:
            inner = ",".join('%s="%s"' % (k, escape_label(v)) for k, v in labels)
            self.lines.append("%s{%s} %s" % (full, inner, fmt(value)))
        else:
            self.lines.append("%s %s" % (full, fmt(value)))

    def text(self):
        return "\n".join(self.lines) + "\n"


def render(containers, pressure, totals, job):
    """取れた物を textfile の字にする。取れなかった部分（None）は、その部分の値を書かない。"""
    w = Writer()
    for c in containers or []:
        cid = [("id", c["id"])]
        w.metric("container_cpu_seconds_total", "counter", "container の CPU 時間の累計（秒）。", c["cpu_seconds"], cid)
    for c in containers or []:
        w.metric("container_memory_usage_bytes", "gauge", "container の使っているメモリ（byte）。", c["memory_usage_bytes"], [("id", c["id"])])
    for c in containers or []:
        w.metric("container_memory_limit_bytes", "gauge", "container のメモリの上限（byte）。", c["memory_limit_bytes"], [("id", c["id"])])
    for c in containers or []:
        w.metric("container_processes", "gauge", "container の中の process の数。", c["processes"], [("id", c["id"])])
    for c in containers or []:
        for direction, key in (("rx", "network_rx_bytes"), ("tx", "network_tx_bytes")):
            w.metric("container_network_bytes_total", "counter", "container の網の byte の累計。", c[key], [("id", c["id"]), ("direction", direction)])
    for c in containers or []:
        for direction, key in (("read", "block_read_bytes"), ("write", "block_write_bytes")):
            w.metric("container_block_bytes_total", "counter", "container の disk の byte の累計。", c[key], [("id", c["id"]), ("direction", direction)])
    if pressure is not None:
        w.metric("memory_pressure_level", "gauge", "macOS の memory pressure（1 = 普通・2 = 警告・4 = 危うい）。", pressure)
    if totals is not None:
        for name in sorted(totals):
            w.metric("process_cpu_seconds_total", "counter", "process の名ごとの CPU 時間の累計（秒。毎回の増えの上位 10 の名と other）。", round(totals[name], 2), [("name", name)])
    for part in PARTS:
        if part in job["last_success"]:
            w.metric("job_last_success_timestamp_seconds", "gauge", "部分ごとに、最後に読めた時刻（UNIX 秒）。", job["last_success"][part], [("part", part)])
    for part in PARTS:
        if part in job["duration"]:
            w.metric("job_duration_seconds", "gauge", "部分ごとに、この回の読みにかかった秒。", job["duration"][part], [("part", part)])
    for part in PARTS:
        w.metric("job_errors_total", "counter", "部分ごとに、読めなかった回の累計。", job["errors"].get(part, 0), [("part", part)])
    w.metric("job_bad_lines_total", "counter", "ps の出力のうち、読めずに飛ばした行の累計。", job.get("bad_lines", 0))
    w.metric("job_skipped_total", "counter", "前の回がまだ動いていて飛ばした回の累計。", job.get("skipped", 0))
    return w.text()


def write_atomic(path, text):
    """同じ folder の .prom でない名に書いてから rename する（node_exporter が書きかけを読まないように）。"""
    folder, base = os.path.split(path)
    tmp = os.path.join(folder, "." + base + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, path)


def load_state(path):
    """状態の file を読む。無い・壊れた時は空から始める（counter は 0 から数え直し、rate() が 0 戻りとして扱う）。"""
    try:
        with open(path, encoding="utf-8") as f:
            state = json.load(f)
        if not isinstance(state, dict):
            raise ValueError("状態が dict でない")
        return state
    except (OSError, ValueError) as e:
        if not isinstance(e, FileNotFoundError):
            print("状態の file を読めないので空から始める: %s" % e, file=sys.stderr)
        return {}


def skipped_path(state_path):
    return state_path + ".skipped"


def read_skipped(state_path):
    """飛ばした回の数（lock を取れなかった回が、状態の file でなく別の file に足す）。"""
    try:
        with open(skipped_path(state_path), encoding="utf-8") as f:
            return int(f.read().strip() or 0)
    except (OSError, ValueError):
        return 0


def count_skipped(state_path):
    write_atomic(skipped_path(state_path), "%d\n" % (read_skipped(state_path) + 1))


# --- 1 回 -------------------------------------------------------------------


def run_command(args):
    return subprocess.run(
        args,
        check=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        universal_newlines=True,
        timeout=COMMAND_TIMEOUT,
        env=dict(os.environ, LC_ALL="C"),
    ).stdout


DEFAULT_READERS = {
    "container": lambda: parse_stats(run_command(["container", "stats", "--no-stream", "--format", "json"])),
    "pressure": lambda: parse_pressure(run_command(["sysctl", "-n", "kern.memorystatus_vm_pressure_level"])),
    "process": lambda: parse_ps(run_command(["ps", "-A", "-o", "pid=,lstart=,time=,comm="])),
}


def once(textfile, state_path, readers=None, clock=time.time):
    """1 回読んで書く。部分ごとに読み、読めない部分は数えて飛ばす（ほかの部分は書く）。"""
    readers = readers or DEFAULT_READERS
    state = load_state(state_path)
    job = state.get("job", {})
    job = {
        "last_success": dict(job.get("last_success", {})),
        "errors": dict(job.get("errors", {})),
        "bad_lines": int(job.get("bad_lines", 0)),
        "failing": list(job.get("failing", [])),
        "skipped": read_skipped(state_path),
        "duration": {},
    }
    got = {}
    for part in PARTS:
        began = clock()
        try:
            got[part] = readers[part]()
        except Exception as e:  # noqa: BLE001 部分ごとに飛ばし、ほかの部分は書く
            job["errors"][part] = job["errors"].get(part, 0) + 1
            # log に書くのは、読めなくなった初めの回だけ（続く回の数は job_errors_total で分かる。log を増やし続けない）。
            if part not in job["failing"]:
                job["failing"].append(part)
                print("%s を読めない（直るまで、続く回は log に書かない）: %s: %s" % (part, type(e).__name__, e), file=sys.stderr)
            continue
        if part in job["failing"]:
            job["failing"].remove(part)
            print("%s をまた読めた" % part, file=sys.stderr)
        ended = clock()
        job["duration"][part] = ended - began
        job["last_success"][part] = ended

    proc_state = state.get("process", {})
    totals = None
    if "process" in got:
        procs, bad = got["process"]
        job["bad_lines"] += bad
        proc_state = update_processes(proc_state, procs, clock())
        totals = proc_state["totals"]
    elif proc_state.get("totals"):
        totals = proc_state["totals"]

    write_atomic(textfile, render(got.get("container"), got.get("pressure"), totals, job))
    new_state = {
        "process": proc_state,
        "job": {
            "last_success": job["last_success"],
            "errors": job["errors"],
            "bad_lines": job["bad_lines"],
            "failing": job["failing"],
        },
    }
    write_atomic(state_path, json.dumps(new_state, ensure_ascii=False, sort_keys=True))
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--textfile", required=True, help="書く .prom の path（node_exporter の textfile の folder の中）")
    p.add_argument("--state", required=True, help="状態の file の path")
    args = p.parse_args(argv)
    lock_path = args.state + ".lock"
    with open(lock_path, "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            # 前の回がまだ動いている（30 秒を越えた）。この回は飛ばす。
            print("前の回がまだ動いているので、この回は飛ばす", file=sys.stderr)
            count_skipped(args.state)
            return 0
        return once(args.textfile, args.state)


if __name__ == "__main__":
    sys.exit(main())
