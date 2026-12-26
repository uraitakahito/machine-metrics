"""試験の入力（tests/fixtures）から job の出力を作って stdout に出す（CI の promtool check metrics が読む）。"""
import os
import sys

here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(here, "..", "job"))
import machine_metrics_job as job  # noqa: E402

fixtures = os.path.join(here, "..", "tests", "fixtures")
with open(os.path.join(fixtures, "stats.json"), encoding="utf-8") as f:
    containers = job.parse_stats(f.read())
with open(os.path.join(fixtures, "ps.txt"), encoding="utf-8") as f:
    procs, _ = job.parse_ps(f.read())
state = job.update_processes({}, procs, 0)
procs2 = [(k, n, c + 1.0) for k, n, c in procs]
state = job.update_processes(state, procs2, 30)
sys.stdout.write(
    job.render(
        containers,
        1,
        state["totals"],
        {"last_success": {p: 30.0 for p in job.PARTS}, "duration": {p: 0.1 for p in job.PARTS}, "errors": {}},
    )
)
