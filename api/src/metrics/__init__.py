"""
この API が出す Prometheus のメトリクスと、それを Prometheus から読み戻す洗濯の記録。FastAPI 層には依存しない。

メトリクスの名前と意味はこのパッケージが決める。記録は、/api/metrics を scrape している Prometheus に
その名前で問い合わせて読むので、Prometheus 側の設定 (job・ラベル・exporter) には依存しない。
"""
