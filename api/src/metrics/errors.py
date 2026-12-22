class PrometheusError(Exception):
    """Prometheus との通信・応答の失敗。"""


class PrometheusConnectionError(PrometheusError):
    """Prometheus へ到達できないか、期限までに応答しない。"""
