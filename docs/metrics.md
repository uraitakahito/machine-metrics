# 値の名と読み方

## node_exporter の値

host の CPU・load・メモリ・swap・disk・網・filesystem は node_exporter の `node_*`（darwin の collector）。読む時の注:

- メモリを積み上げる時は、`purgeable` を入れない（active・inactive の中の数で、足すと重なる）。
- swap は `node_memory_swap_used_bytes` で見る。swap の出入りの数（`swapped_in`・`swapped_out`）は誤る（node_exporter の issue #3931）。
- 網の値は、container の仮想の口（`vmenet*`・`bridge*`）を除いてある（container ごとの網は下の値で見る）。

## job が書く値（`machine_metrics_*`）

job（`job/machine_metrics_job.py`）が 30 秒ごとに textfile に書き、node_exporter が出す。

| 名 | 型 | label | 中身 |
|---|---|---|---|
| `machine_metrics_container_cpu_seconds_total` | counter | `id` | container の CPU 時間の累計（秒。`container stats` の `cpuUsageUsec`） |
| `machine_metrics_container_memory_usage_bytes` | gauge | `id` | container の使っているメモリ |
| `machine_metrics_container_memory_limit_bytes` | gauge | `id` | container のメモリの上限 |
| `machine_metrics_container_processes` | gauge | `id` | container の中の process の数 |
| `machine_metrics_container_network_bytes_total` | counter | `id`・`direction`（`rx`・`tx`） | container の網の byte |
| `machine_metrics_container_block_bytes_total` | counter | `id`・`direction`（`read`・`write`） | container の disk の byte |
| `machine_metrics_memory_pressure_level` | gauge | — | macOS の memory pressure（1 = 普通・2 = 警告・4 = 危うい）。間引いて読む時は `max_over_time` |
| `machine_metrics_process_cpu_seconds_total` | counter | `name` | process の名ごとの CPU 時間（下の注） |
| `machine_metrics_job_last_success_timestamp_seconds` | gauge | `part`（`container`・`pressure`・`process`） | 部分ごとに、最後に読めた時刻 |
| `machine_metrics_job_duration_seconds` | gauge | `part` | この回の読みにかかった秒 |
| `machine_metrics_job_errors_total` | counter | `part` | 読めなかった回の累計 |
| `machine_metrics_job_bad_lines_total` | counter | — | `ps` の出力のうち、読めずに飛ばした行の累計（その行の process だけを数えない） |
| `machine_metrics_job_skipped_total` | counter | — | 前の回がまだ動いていて飛ばした回の累計（次に動いた回が出す） |

`id` は container の名。

### process ごとの CPU（`machine_metrics_process_cpu_seconds_total`）

- `ps -A`（root を含む全ての process）の CPU 時間を、process ごとに前の回との差で数える。process は pid と起きた時刻の組で見分ける（同じ pid が別の process に替わっても取り違えない）。初めて見た process は、次の回から数える。
- 名は `comm` の path の最後の部分（64 字まで）。
- 毎回、増えの上位 10 の名と、もう counter を持つ名は自分の counter に、ほかは `name="other"` に足す。だから名の counter は「その名が初めて上位 10 に入ってからの CPU」で、全ての名の和が host の process の CPU の和になる。どの counter も減らない。本物の `other` という名の process は `other` に入る。
- 1 時間上位に入らなかった名は、系列を出さなくなる（その後の増えは `other` に入る。また入れば 0 から数え直す。`rate()` は 0 戻りとして扱う）。
- process の部分が読めなかった回も、前の回の counter を書き続ける（系列が消えて戻ると `rate()` が乱れるため）。
- 状態は `--state` の file に持つ。無い・壊れた時は 0 から数え直す。

### 欠けの見方

- 部分ごとの読みの欠け: `time() - machine_metrics_job_last_success_timestamp_seconds` が 60 秒を大きく越える。読めない部分の値は書かず（系列が欠ける）、ほかの部分は書き続ける。
- 値が保存の側に届いていない: container の Prometheus で `time() - max_over_time(timestamp(up{job="node"})[1d:1m])`（瞬時の問いは 5 分より古い点を見ないので、`timestamp(up)` だけでは 5 分を過ぎると値が無くなる）。
