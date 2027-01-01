# 動かす

2 つの物を入れる。先に container の Prometheus（保存の側）を起こし、次に host の常駐（値を取って送る側）を入れる。

| 物 | 誰が打つ | 置き場所 |
|---|---|---|
| container の Prometheus（`machine-metrics.box`） | DevOps Engineer メンバー（共有の環境。`.claude/roles/config.jsonc` の `infra` の `machine-metrics`） | volume `machine-metrics-data-v1`。host には `127.0.0.1:8810` にだけ出す |
| host の常駐の 3 つ | HUMAN（自分の terminal で） | `~/Library/LaunchAgents/io.github.uraitakahito.machine-metrics.*.plist`・`~/Library/Application Support/machine-metrics/`・`~/Library/Logs/machine-metrics/` |

口: node_exporter `127.0.0.1:9100`・agent `127.0.0.1:9095`・container の Prometheus `127.0.0.1:8810`（container の中は 9090）。lightboard など同じ網の container からは `http://machine-metrics.box:9090` で読む。

## container の Prometheus を起こす

image は `quay.io/prometheus/prometheus:v3.17.0`（linux/arm64 の digest で留める）。設定（`container/prometheus.yml`）は、本体の checkout の `container/` を読むだけで mount する。本体の checkout は main のまま置く前提（ほかの branch に替える・動かす・消すと、次に起こし直した時（`roster setup`・バージョンを上げる時）にその設定で起きるか、起きない。作業は worktree でする）。

1. volume を作り、image の user（nobody。65534）が書けるかを見る。

   ```sh
   container volume create machine-metrics-data-v1
   container run --rm -v machine-metrics-data-v1:/prometheus --entrypoint sh \
     quay.io/prometheus/prometheus:v3.17.0@sha256:edf14390f821ce04e6544c7e32624348af1e366f896774009b22ca626f8fc6e7 \
     -c 'id && touch /prometheus/.w && rm /prometheus/.w && echo 書ける'
   ```

   `書ける` が出なければ、持ち主を nobody にしてから、もう 1 度見る。

   ```sh
   container run --rm --user 0 -v machine-metrics-data-v1:/prometheus --entrypoint chown \
     quay.io/prometheus/prometheus:v3.17.0@sha256:edf14390f821ce04e6544c7e32624348af1e366f896774009b22ca626f8fc6e7 \
     -R 65534:65534 /prometheus
   ```

2. 起こす。受けの口に合言葉は無い（127.0.0.1 と container の網の中だけ）ので、`--web.enable-lifecycle`（`/-/quit` で止められる）と `--web.enable-admin-api`（系列を消せる）は付けない。`--web.cors.origin` は既定の `.*` だとどの源にも `Access-Control-Allow-Origin` を返し、ブラウザで開いたほかの源のページから読み書き（remote write の受け口も含む）されうるので、`http://127.0.0.1:8810` だけに絞る（ブラウザから直に読む物は無く、読むのは server だけ）。

   ```sh
   container run -d --name machine-metrics.box -p 127.0.0.1:8810:9090 \
     -v machine-metrics-data-v1:/prometheus \
     -v /Users/takahito/projects/machine-metrics-team/machine-metrics/container:/etc/machine-metrics:ro \
     quay.io/prometheus/prometheus:v3.17.0@sha256:edf14390f821ce04e6544c7e32624348af1e366f896774009b22ca626f8fc6e7 \
     --config.file=/etc/machine-metrics/prometheus.yml \
     --storage.tsdb.path=/prometheus \
     --storage.tsdb.retention.time=90d \
     --storage.tsdb.retention.size=5GB \
     --web.enable-remote-write-receiver \
     --web.cors.origin='http://127\.0\.0\.1:8810'
   ```

3. 確かめる。

   ```sh
   curl -s http://127.0.0.1:8810/-/healthy        # Prometheus Server is Healthy.
   curl -s http://127.0.0.1:8810/api/v1/status/flags | grep -E 'retention|remote-write-receiver|cors|lifecycle|admin'
   ```

   網の中から名で届くか（lightboard が読む道）は、使い捨ての container で 1 度見る:
   `container run --rm --entrypoint wget quay.io/prometheus/prometheus:v3.17.0@sha256:edf14390f821ce04e6544c7e32624348af1e366f896774009b22ca626f8fc6e7 -qO- http://machine-metrics.box:9090/-/healthy`

host を起こし直した後は、HUMAN の `roster setup` が `container start machine-metrics.box` で起こす（宣言の `start`）。止まっていた間の値は、host の agent が 24 時間まで貯めて後から送る。

## host に入れる（HUMAN の手）

本体の checkout で打つ。

```sh
brew install prometheus node_exporter && brew pin prometheus node_exporter
/Users/takahito/projects/machine-metrics-team/machine-metrics/host/install.sh
```

`install.sh` は、job と agent の設定を `~/Library/Application Support/machine-metrics/` に写し、plist を `~/Library/LaunchAgents/` に置いて `launchctl bootstrap` で起こす。打ち直してよい（起こし直す）。job は macOS の `/usr/bin/python3`（Command Line Tools）で動く。Command Line Tools が無いと、入れる案内の窓が出て job が進まない。

確かめる:

```sh
launchctl print gui/$(id -u)/io.github.uraitakahito.machine-metrics.agent | grep -E 'state|last exit'
curl -s http://127.0.0.1:9100/metrics | grep -c '^machine_metrics_'        # 0 より大きい
curl -s http://127.0.0.1:9095/metrics | grep '^prometheus_remote_storage_samples_total'   # 増えていく
curl -s 'http://127.0.0.1:8810/api/v1/query?query=up' | grep -o '"job":"[a-z]*"'           # node と agent
curl -s 'http://127.0.0.1:8810/api/v1/query?query=count(machine_metrics_container_cpu_seconds_total)'
```

入ったバージョンを見る（container の Prometheus の v3.17.0 と違えば、結果のページに書き、「バージョンを上げる」でそろえる）:

```sh
prometheus --version | head -1
node_exporter --version | head -1
```

log は `~/Library/Logs/machine-metrics/`。job は、部分が読めなくなった初めの回と、また読めた回だけ書く（続く回の数は `machine_metrics_job_errors_total`）。agent は送り先が止まっている間、試し直すたびに書く。log を回す仕組みは無い（newsyslog は root の設定）ので、大きくなったら消す（常駐は書き続けてよい）。

## バージョンを上げる

- container の Prometheus: 新しいバージョンの digest を引き（`roster image digest quay.io/prometheus/prometheus:<tag>`）、この file（linux/arm64 の digest）と `ci/images.env`（CI の promtool。linux/amd64 の digest を写しの 3 つとも）を替える PR を出す。merge の後に DevOps Engineer メンバーが `container stop machine-metrics.box`・`container rm machine-metrics.box` を打ち、「起こす」の 2 を新しい digest で打つ（volume はそのまま）。
- host: `brew pin` で留めてある。上げる時は、container の Prometheus と同じバージョンにそろえて、HUMAN が `brew unpin prometheus node_exporter && brew upgrade prometheus node_exporter && brew pin prometheus node_exporter` と `host/install.sh` を打つ。入ったバージョンは `prometheus --version`・`node_exporter --version` で見る。

## 値の写しを取る（DevOps Engineer メンバー）

container を止めてから、使い捨ての container で volume の中身を host の folder へ写し、また起こす（止めている間の値は agent が貯めて、起こした後に送る。24 時間まで）。lifecycle と admin の API を付けていないので、動かしたまま snapshot は取らない。

```sh
container stop machine-metrics.box
container run --rm -v machine-metrics-data-v1:/prometheus:ro -v "<写しの folder>:/out" --user 0 --entrypoint sh \
  quay.io/prometheus/prometheus:v3.17.0@sha256:edf14390f821ce04e6544c7e32624348af1e366f896774009b22ca626f8fc6e7 \
  -c 'test -z "$(ls -A /out)" && cp -a /prometheus/. /out/'
container start machine-metrics.box
```

戻す時は、止めて、volume の中身を消して写しを入れ、持ち主を nobody にしてから起こす（`cp -a /in/. /prometheus/ && chown -R 65534:65534 /prometheus`）。

## 止める・戻す

- host: `host/uninstall.sh`（3 つを止めて plist を消す。値と log は残す）。Homebrew の物も外すなら `brew unpin prometheus node_exporter && brew uninstall prometheus node_exporter`。置いた物を消すなら `~/Library/Application Support/machine-metrics` と `~/Library/Logs/machine-metrics` を消す。
- container の Prometheus（DevOps Engineer メンバー）: `container stop machine-metrics.box` と `container rm machine-metrics.box`。値も捨てるなら `container volume rm machine-metrics-data-v1`（90 日ぶんを失う）。
