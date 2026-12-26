import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "job"))
import machine_metrics_job as job  # noqa: E402

HERE = os.path.dirname(__file__)


def fixture(name):
    with open(os.path.join(HERE, "fixtures", name), encoding="utf-8") as f:
        return f.read()


def ps_line(pid, start, cpu, comm):
    return "%5d %s %13s %s" % (pid, start, cpu, comm)


START_A = "Sat Dec 26 10:00:00 2026"
START_B = "Sat Dec 26 11:00:00 2026"


class ParseTest(unittest.TestCase):
    def test_stats(self):
        rows = job.parse_stats(fixture("stats.json"))
        self.assertEqual([r["id"] for r in rows], ["web.box", "db"])
        self.assertAlmostEqual(rows[0]["cpu_seconds"], 203.398022)
        self.assertEqual(rows[1]["memory_limit_bytes"], 1073741824)
        self.assertEqual(rows[0]["processes"], 148)

    def test_stats_missing_field(self):
        with self.assertRaises(KeyError):
            job.parse_stats('[{"id": "x"}]')

    def test_stats_not_list(self):
        with self.assertRaises(ValueError):
            job.parse_stats("{}")

    def test_pressure(self):
        self.assertEqual(job.parse_pressure("2\n"), 2)
        with self.assertRaises(ValueError):
            job.parse_pressure("3")

    def test_cputime_forms(self):
        self.assertAlmostEqual(job.parse_cputime("0:00.03"), 0.03)
        # macOS は分を時に繰り上げない。
        self.assertAlmostEqual(job.parse_cputime("111:51.84"), 111 * 60 + 51.84)
        self.assertAlmostEqual(job.parse_cputime("1179:48.94"), 1179 * 60 + 48.94)
        self.assertAlmostEqual(job.parse_cputime("01:02:03.50"), 3723.5)
        self.assertAlmostEqual(job.parse_cputime("2-01:02:03"), 2 * 86400 + 3723)
        with self.assertRaises(ValueError):
            job.parse_cputime("1:2:3:4")

    def test_ps(self):
        rows, bad = job.parse_ps(fixture("ps.txt"))
        self.assertEqual((len(rows), bad), (7, 0))
        key, name, cpu = rows[0]
        self.assertEqual(key, "1|Sun Dec 20 02:16:41 2026")
        self.assertEqual(name, "launchd")
        self.assertAlmostEqual(cpu, 112 * 60 + 16.60)
        # 空白を含む path は最後の部分、path でない名はそのまま。
        self.assertEqual(rows[3][1], "Some App")
        self.assertEqual(rows[4][1], "Core Audio Driver (Example.driver)")

    def test_ps_bad_line_skipped(self):
        text = fixture("ps.txt") + "  999 Sat Dec 26 10:00:00 2026 1:2:3:4 weird\n  998 short\n"
        rows, bad = job.parse_ps(text)
        self.assertEqual((len(rows), bad), (7, 2))

    def test_short_name_limit(self):
        self.assertEqual(len(job.short_name("/x/" + "a" * 300)), job.NAME_MAX)


class ProcessCounterTest(unittest.TestCase):
    def test_first_round_counts_nothing(self):
        state = job.update_processes({}, [("1|" + START_A, "a", 10.0)], 0)
        self.assertEqual(state["totals"], {"other": 0.0})

    def test_delta_by_name(self):
        s = job.update_processes({}, [("1|" + START_A, "node", 1.0), ("2|" + START_A, "node", 2.0)], 0)
        s = job.update_processes(s, [("1|" + START_A, "node", 1.5), ("2|" + START_A, "node", 3.0)], 30)
        self.assertAlmostEqual(s["totals"]["node"], 1.5)

    def test_pid_reused_with_other_start(self):
        # 同じ pid が別の process に替わった: 前の値と比べない（負にならず、ほかの名に付かない）。
        s = job.update_processes({}, [("7|" + START_A, "old", 100.0)], 0)
        s = job.update_processes(s, [("7|" + START_B, "new", 1.0)], 30)
        self.assertEqual(s["totals"], {"other": 0.0})
        s = job.update_processes(s, [("7|" + START_B, "new", 3.0)], 60)
        self.assertAlmostEqual(s["totals"]["new"], 2.0)

    def test_top_n_and_other_never_decrease(self):
        names = ["p%02d" % i for i in range(15)]
        first = [("%d|%s" % (i, START_A), n, 0.0) for i, n in enumerate(names)]
        s = job.update_processes({}, first, 0)
        second = [("%d|%s" % (i, START_A), n, float(i + 1)) for i, n in enumerate(names)]
        s = job.update_processes(s, second, 30)
        top = sorted(k for k in s["totals"] if k != "other")
        self.assertEqual(top, sorted(names[5:]))
        self.assertAlmostEqual(s["totals"]["other"], 1 + 2 + 3 + 4 + 5)
        # 上位が入れ替わっても、counter は減らない。
        before = dict(s["totals"])
        third = [("%d|%s" % (i, START_A), n, float(i + 1) + (100 if i < 5 else 0)) for i, n in enumerate(names)]
        s = job.update_processes(s, third, 60)
        for name, value in before.items():
            self.assertGreaterEqual(s["totals"][name], value)
        self.assertAlmostEqual(sum(s["totals"].values()), sum(before.values()) + 500)

    def test_name_with_counter_keeps_own_outside_top(self):
        names = ["p%02d" % i for i in range(12)]
        keys = ["%d|%s" % (i, START_A) for i in range(12)]
        s = job.update_processes({}, [(k, n, 0.0) for k, n in zip(keys, names)], 0)
        # p00 だけが増えて上位に入り、counter を持つ。
        s = job.update_processes(s, [(k, n, 5.0 if n == "p00" else 0.0) for k, n in zip(keys, names)], 30)
        self.assertAlmostEqual(s["totals"]["p00"], 5.0)
        # 次の回、p00 は 11 位（ほかの 11 の名が多く増えた）でも、自分の counter に足す。
        s = job.update_processes(s, [(k, n, 6.0 if n == "p00" else 10.0) for k, n in zip(keys, names)], 60)
        self.assertAlmostEqual(s["totals"]["p00"], 6.0)
        self.assertAlmostEqual(s["totals"]["other"], 10.0)

    def test_real_other_name_goes_to_other(self):
        s = job.update_processes({}, [("1|" + START_A, "other", 0.0)], 0)
        s = job.update_processes(s, [("1|" + START_A, "other", 2.0)], 30)
        self.assertEqual(s["totals"], {"other": 2.0})

    def test_forget_after_keep_seconds(self):
        s = job.update_processes({}, [("1|" + START_A, "a", 0.0)], 0)
        s = job.update_processes(s, [("1|" + START_A, "a", 1.0)], 30)
        self.assertIn("a", s["totals"])
        s = job.update_processes(s, [("1|" + START_A, "a", 1.0)], 30 + job.KEEP_SECONDS + 1)
        self.assertNotIn("a", s["totals"])


class RenderTest(unittest.TestCase):
    def test_escape(self):
        self.assertEqual(job.escape_label('a"b\\c\nd'), 'a\\"b\\\\c\\nd')

    def test_render(self):
        text = job.render(
            job.parse_stats(fixture("stats.json")),
            2,
            {"node": 1.5, 'we"ird': 0.5, "other": 3.0},
            {"last_success": {"container": 100.0}, "duration": {"container": 5.5}, "errors": {"pressure": 1}},
        )
        self.assertIn('machine_metrics_container_cpu_seconds_total{id="web.box"} 203.398022\n', text)
        self.assertIn('machine_metrics_container_network_bytes_total{id="db",direction="tx"} 20\n', text)
        self.assertIn("machine_metrics_memory_pressure_level 2\n", text)
        self.assertIn('machine_metrics_process_cpu_seconds_total{name="we\\"ird"} 0.5\n', text)
        self.assertIn('machine_metrics_job_errors_total{part="pressure"} 1\n', text)
        self.assertIn('machine_metrics_job_errors_total{part="process"} 0\n', text)
        # HELP と TYPE は名ごとに 1 度だけ。
        self.assertEqual(text.count("# TYPE machine_metrics_container_cpu_seconds_total counter"), 1)

    def test_render_missing_parts(self):
        text = job.render(None, None, None, {"last_success": {}, "duration": {}, "errors": {}})
        self.assertNotIn("container_cpu", text)
        self.assertNotIn("memory_pressure_level", text)


class OnceTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.textfile = os.path.join(self.dir.name, "machine_metrics.prom")
        self.state = os.path.join(self.dir.name, "state.json")
        self.now = [1000.0]

    def tearDown(self):
        self.dir.cleanup()

    def clock(self):
        return self.now[0]

    def readers(self, ps_text, fail=()):
        def boom():
            raise RuntimeError("読めない")

        r = {
            "container": lambda: job.parse_stats(fixture("stats.json")),
            "pressure": lambda: job.parse_pressure("1"),
            "process": lambda: job.parse_ps(ps_text),
        }
        for part in fail:
            r[part] = boom
        return r

    def read(self):
        with open(self.textfile, encoding="utf-8") as f:
            return f.read()

    def test_two_rounds(self):
        ps1 = ps_line(5, START_A, "0:01.00", "/usr/bin/worker")
        ps2 = ps_line(5, START_A, "0:04.00", "/usr/bin/worker")
        job.once(self.textfile, self.state, self.readers(ps1), self.clock)
        self.now[0] += 30
        job.once(self.textfile, self.state, self.readers(ps2), self.clock)
        text = self.read()
        self.assertIn('machine_metrics_process_cpu_seconds_total{name="worker"} 3.0\n', text)
        self.assertIn('machine_metrics_job_last_success_timestamp_seconds{part="process"} 1030.0\n', text)
        self.assertEqual(os.listdir(self.dir.name).count(".machine_metrics.prom.tmp"), 0)

    def test_part_fails_others_written(self):
        ps1 = ps_line(5, START_A, "0:01.00", "w")
        job.once(self.textfile, self.state, self.readers(ps1), self.clock)
        self.now[0] += 30
        job.once(self.textfile, self.state, self.readers(ps1, fail=("container",)), self.clock)
        text = self.read()
        self.assertNotIn("container_cpu_seconds_total{", text)
        self.assertIn('machine_metrics_job_errors_total{part="container"} 1\n', text)
        # 読めなかった部分の last_success は前の回のまま（古さで欠けが分かる）。
        self.assertIn('machine_metrics_job_last_success_timestamp_seconds{part="container"} 1000.0\n', text)
        self.assertIn("machine_metrics_memory_pressure_level 1\n", text)

    def test_process_fails_keeps_previous_totals(self):
        ps1 = ps_line(5, START_A, "0:01.00", "w")
        ps2 = ps_line(5, START_A, "0:03.00", "w")
        job.once(self.textfile, self.state, self.readers(ps1), self.clock)
        self.now[0] += 30
        job.once(self.textfile, self.state, self.readers(ps2), self.clock)
        self.now[0] += 30
        job.once(self.textfile, self.state, self.readers(ps2, fail=("process",)), self.clock)
        # 落ちた回も counter を書き続ける（消えて戻ると rate() が乱れる）。
        text = self.read()
        self.assertIn('machine_metrics_process_cpu_seconds_total{name="w"} 2.0\n', text)
        self.assertIn('machine_metrics_job_errors_total{part="process"} 1\n', text)
        self.now[0] += 30
        job.once(self.textfile, self.state, self.readers(ps_line(5, START_A, "0:04.00", "w")), self.clock)
        self.assertIn('machine_metrics_process_cpu_seconds_total{name="w"} 3.0\n', self.read())

    def test_error_logged_once_until_recovered(self):
        import contextlib
        import io

        ps1 = ps_line(5, START_A, "0:01.00", "w")

        def run(fail):
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                job.once(self.textfile, self.state, self.readers(ps1, fail=fail), self.clock)
            return err.getvalue()

        self.assertIn("container を読めない", run(("container",)))
        self.assertEqual(run(("container",)), "")
        self.assertIn('machine_metrics_job_errors_total{part="container"} 2\n', self.read())
        self.assertIn("container をまた読めた", run(()))
        self.assertIn("container を読めない", run(("container",)))

    def test_bad_lines_counted(self):
        text = ps_line(5, START_A, "0:01.00", "w") + "\n  6 broken\n"
        job.once(self.textfile, self.state, self.readers(text), self.clock)
        self.assertIn("machine_metrics_job_bad_lines_total 1\n", self.read())

    def test_broken_state_starts_over(self):
        with open(self.state, "w") as f:
            f.write("{壊れた")
        job.once(self.textfile, self.state, self.readers(ps_line(5, START_A, "0:01.00", "w")), self.clock)
        with open(self.state, encoding="utf-8") as f:
            self.assertIn("process", json.load(f))

    def test_skip_while_previous_runs(self):
        import fcntl

        with open(self.state + ".lock", "w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            rc = job.main(["--textfile", self.textfile, "--state", self.state])
            rc2 = job.main(["--textfile", self.textfile, "--state", self.state])
        self.assertEqual((rc, rc2), (0, 0))
        self.assertFalse(os.path.exists(self.textfile))
        # 飛ばした回は、次に動いた回が数えて出す。
        job.once(self.textfile, self.state, self.readers(ps_line(5, START_A, "0:01.00", "w")), self.clock)
        self.assertIn("machine_metrics_job_skipped_total 2\n", self.read())


if __name__ == "__main__":
    unittest.main()
