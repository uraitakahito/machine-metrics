# machine-metrics

この機械（macOS）の CPU・メモリ・load・swap・memory pressure と、Apple の container ごとの負荷を 15〜30 秒ごとに取り、Prometheus に 90 日ぶん保存する。host では node_exporter・Prometheus の agent・container の値を取る job が動き、保存は container の Prometheus がする。作りかけです。

Collects this macOS machine's CPU, memory, load, swap and memory pressure, and the load of each Apple container, every 15–30 seconds, and keeps 90 days of it in Prometheus. On the host, node_exporter, a Prometheus agent and a job that reads the containers run; a Prometheus in a container stores the data. Work in progress.
