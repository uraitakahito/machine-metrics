# machine-metrics

この機械（macOS）と Apple の container の負荷を Prometheus に保存する仕組み。計画は roster の置き場の t-zekm の plan-3。

## 作り

- host（launchd の常駐）: node_exporter（127.0.0.1:9100）・Prometheus の agent（127.0.0.1:9095。24 時間貯める）・container の値を取る job（30 秒ごと）。job は node_exporter の textfile の folder に `.prom` を書く。
- 保存: container の Prometheus（`machine-metrics.box`。host には 127.0.0.1:8810 にだけ出す。90 日・上限 5 GB）。共有の環境なので、起こす・止める・バージョンを上げるのは DevOps Engineer メンバー（`.claude/roles/config.jsonc` の `infra`）。
- 値の名は `machine_metrics_` で始める。単位を名の終わりに付ける（`_seconds_total`・`_bytes`）。

## 決まり

- job は python3 で、標準の物だけを使う。host では macOS の `/usr/bin/python3`（Command Line Tools の 3.9）で動くので、3.9 で動く字だけを書く。試験も 3.9 で流す（`roster push` は `/usr/bin/python3`、CI は python 3.9 の image）。
- 試験は `tests/` に unittest で書く。macOS の命令（`container`・`ps`・`sysctl`）の出力は、記録した字を試験の入力にし、試験から命令を呼ばない（CI は ubuntu で流れる）。
- macOS の runner は使わない。launchd と container の確かめは、入れた後に手元でする。
- action は commit の SHA で、image は digest で留める。image は Docker Hub でなく ECR Public か quay.io から取る。
- 共有の環境（container の Prometheus）と host の常駐は、メンバーが勝手に起こす・止めない。手元で試す口は、共有の環境の口と重ならない物にする。
- worktree は `../machine-metrics-worktrees/<branch の / を - に>` に置く。push は `roster push`。
