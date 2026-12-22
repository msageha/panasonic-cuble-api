"""
洗濯の記録の応答モデルと、Prometheus の HTTP API の応答の形。

Runs は PrometheusClient が返す値で、FastAPI の応答にそのまま使える。
QueryResponse・QueryErrorResponse は Prometheus の /api/v1/query の成功・失敗の応答の形で、
PrometheusClient が応答の検証に使う。
"""

from datetime import timedelta
from enum import StrEnum
from typing import Literal

from pydantic import AwareDatetime, BaseModel, Field

from cuble.models import CourseKind


class RunRange(StrEnum):
    """記録を読む期間 (今から遡る長さ)。"""

    HOURS_24 = "24h"
    DAYS_7 = "7d"
    DAYS_30 = "30d"

    @property
    def duration(self) -> timedelta:
        return _DURATIONS[self]


_DURATIONS = {
    RunRange.HOURS_24: timedelta(hours=24),
    RunRange.DAYS_7: timedelta(days=7),
    RunRange.DAYS_30: timedelta(days=30),
}


class Run(BaseModel):
    """
    1 回の運転 (運転中と記録した sample の連なり)。

    時刻は scrape した時刻なので、実際の開始・終了より、最大で scrape の間隔だけ遅い。
    """

    course_code: str | None = Field(
        description="コースの値 (16 進 2 桁)。機器が示していなければ null"
    )
    course: str | None = Field(description="コースの名前。機器の仕様に無い値なら null")
    course_kind: CourseKind | None = Field(
        description="コースの種類。値が既知の範囲に無ければ null"
    )
    started_at: AwareDatetime = Field(description="運転中と記録した最初の時刻 (UTC)")
    ended_at: AwareDatetime | None = Field(
        description="運転を終えた (運転していないか、別のコースで運転中と記録した最初の) 時刻 (UTC)。運転中か、記録が途切れて終わりが分からなければ null"
    )
    ongoing: bool = Field(description="今も運転中 (最後の記録が運転中で、新しい)")
    duration_minutes: int = Field(
        description="運転の時間 (分、切り捨て)。終わりが分からなければ、運転中と記録した最後の時刻まで"
    )


class Runs(BaseModel):
    """期間に記録のある運転。始まりの新しい順。"""

    start: AwareDatetime = Field(description="期間の始まり (UTC)")
    end: AwareDatetime = Field(description="期間の終わり (UTC)")
    runs: list[Run] = Field(
        description="期間に運転していた時刻を含む運転。期間の前に始まった運転も含む"
    )


class _MatrixSeries(BaseModel):
    metric: dict[str, str]
    # Prometheus は [UNIX 時刻 (秒), 値の文字列] で返し、pydantic が時刻と float に変換する。値は NaN・±Inf のこともある。
    values: list[tuple[AwareDatetime, float]]


class _MatrixData(BaseModel):
    result_type: Literal["matrix"] = Field(alias="resultType")
    result: list[_MatrixSeries]


class QueryResponse(BaseModel):
    """
    range vector を求めた /api/v1/query の成功の応答
    (https://prometheus.io/docs/prometheus/latest/querying/api/#instant-queries)。
    """

    status: Literal["success"]
    data: _MatrixData
    # 結果が不完全かもしれないことを示す (remote read の失敗・Thanos の部分応答等)。
    warnings: list[str] = []


class QueryErrorResponse(BaseModel):
    """/api/v1/query の失敗の応答。"""

    status: Literal["error"]
    error_type: str = Field(alias="errorType")
    error: str
