"""/api/metrics が返す Prometheus のメトリクスの定義と、text format への変換。"""

from collections.abc import Mapping

from cuble.models import ApplianceStatus, OperationState

# Prometheus の text format (0.0.4)。
CONTENT_TYPE = "text/plain; version=0.0.4; charset=utf-8"

# 運転中なら 1 で、コースをラベルに持つ。運転していなければ 0 で、機器の ID だけをラベルに持つ。
# 運転していない間も sample を出すので、記録の途切れ (sample が無い) と運転の終わり (0) を見分けられる。
OPERATING = "cuble_operating"
APPLIANCE_LABEL = "appliance_id"
COURSE_CODE_LABEL = "course_code"
COURSE_LABEL = "course"
COURSE_KIND_LABEL = "course_kind"
# 一時停止は運転の途中なので、運転中に含める。
_OPERATING_STATES = {OperationState.RUNNING, OperationState.PAUSED}
# 運転しているかを判定できない状態。異常は運転の途中で起きて復帰することがあり (U11 等)、要約からは運転が続いているかを
# 判定できない。0 にすると運転の途中で一時的にこうなっただけで運転が終わったことになるので、sample を出さず、記録の空きとして扱わせる。
_UNDETERMINED_STATES = {
    OperationState.UNAVAILABLE,
    OperationState.UNKNOWN,
    OperationState.ERROR,
}


def render(statuses: Mapping[str, ApplianceStatus]) -> str:
    """機器の ID ごとの状態を text format にする。"""
    samples = "".join(
        _sample(appliance_id, status=status)
        for appliance_id, status in statuses.items()
    )
    return (
        f"# HELP {OPERATING} 洗濯機が運転中 (一時停止中を含む) なら 1、そうでなければ 0。運転中はコースをラベルに持つ。運転しているかを判定できないときは出さない\n"
        f"# TYPE {OPERATING} gauge\n"
        f"{samples}"
    )


def _sample(appliance_id: str, *, status: ApplianceStatus) -> str:
    if status.state in _UNDETERMINED_STATES:
        return ""
    labels = {APPLIANCE_LABEL: appliance_id}
    operating = status.state in _OPERATING_STATES
    if operating:
        # 値が無いラベルは、Prometheus が空の値と同じく、ラベルが無いものとして扱う。
        labels |= {
            COURSE_CODE_LABEL: status.course_code or "",
            COURSE_LABEL: status.course or "",
            COURSE_KIND_LABEL: status.course_kind or "",
        }
    text = ",".join(f'{name}="{_escape(value)}"' for name, value in labels.items())
    return f"{OPERATING}{{{text}}} {int(operating)}\n"


def _escape(value: str) -> str:
    """ラベルの値を text format の引用符の中に書ける形にする。"""
    return value.replace("\\", r"\\").replace('"', r"\"").replace("\n", r"\n")
