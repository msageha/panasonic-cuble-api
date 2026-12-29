"""PrometheusClient: Prometheus の HTTP API から、/api/metrics が出した運転の記録を読み、運転ごとにまとめる。"""

import asyncio
import logging
import math
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from typing import NamedTuple

import httpx
from pydantic import ValidationError

from cuble.models import CourseKind
from metrics.errors import PrometheusConnectionError, PrometheusError
from metrics.exposition import (
    APPLIANCE_LABEL,
    COURSE_CODE_LABEL,
    COURSE_KIND_LABEL,
    COURSE_LABEL,
    OPERATING,
)
from metrics.models import QueryErrorResponse, QueryResponse, Run, RunRange, Runs

_logger = logging.getLogger(__name__)
# 1 回の問い合わせを待つ上限 (秒)。httpx の timeout は送受信の間隔ごとに効くので、全体をこれで区切る。
_QUERY_TIMEOUT_SECONDS = 10
# 期間の始まりの前に始まった運転の開始時刻を読むため、期間の前のこれだけの記録も読む (洗濯乾燥の運転より長くする)。
_LOOKBACK = timedelta(hours=12)
# 隣り合う sample がこれ以上離れていれば、その間は記録が途切れている (この API か Prometheus が止まっていた) として、
# 運転を続いたものとしてつながない。scrape の間隔はこれより短くする。
_MAX_GAP = timedelta(minutes=10)


class _Course(NamedTuple):
    code: str | None
    name: str | None
    kind: CourseKind | None


class _Sample(NamedTuple):
    at: datetime
    # 運転中ならそのコース、運転していなければ None。
    course: _Course | None


class PrometheusClient:
    """1 つの Prometheus に対するクライアント。"""

    def __init__(self, *, http: httpx.AsyncClient, url: str) -> None:
        self._http = http
        self._url = url.rstrip("/")

    async def runs(self, appliance_id: str, *, period: RunRange) -> Runs:
        """
        今から period だけ遡った期間に運転していた、機器の運転を読む。

        Raises:
            PrometheusConnectionError: Prometheus へ到達できないか、期限までに応答しない。
            PrometheusError: Prometheus がエラーか不完全な結果を返した、または応答が記録の問い合わせの結果の形をしていない。
        """
        end = datetime.now(UTC)
        start = end - period.duration
        # 運転の境目を scrape の時刻の精度で知るため、間引かない sample (range vector) を読む。
        # appliance_id は利用者が URL に書く値なので、PromQL に埋め込まずに、応答のラベルで選ぶ。
        seconds = int((period.duration + _LOOKBACK).total_seconds())
        response = await self._query(f"{OPERATING}[{seconds}s]", at=end)
        samples = _samples(response, appliance_id=appliance_id)
        runs = [
            _run(span, now=end)
            for span in reversed(_spans(samples))
            if (span.ended_at or span.last_at) >= start
        ]
        return Runs(start=start, end=end, runs=runs)

    async def _query(self, query: str, *, at: datetime) -> QueryResponse:
        """
        range vector の PromQL を、時刻 at で評価した結果を読む。

        Raises:
            PrometheusConnectionError: Prometheus へ到達できないか、期限までに応答しない。
            PrometheusError: Prometheus がエラーか不完全な結果を返した、または応答が range vector の結果の形をしていない。
        """
        # 例外の文は認証の無い API が detail にそのまま返すので、PROMETHEUS_URL に入りうる認証情報を含みうるもの
        # (要求の URL を含みうる httpx の例外の文と、Prometheus の前の reverse proxy が要求の path を書きうる応答の本文) は入れない。
        # Prometheus のエラーの文は、原因を確かめられるよう、サーバーのログにだけ出す。
        try:
            async with asyncio.timeout(_QUERY_TIMEOUT_SECONDS):
                resp = await self._http.get(
                    f"{self._url}/api/v1/query",
                    params={"query": query, "time": at.timestamp()},
                )
        except (httpx.TransportError, TimeoutError) as err:
            msg = f"Cannot reach Prometheus: {type(err).__name__}"
            raise PrometheusConnectionError(msg) from err
        except httpx.HTTPError as err:
            # 届いた応答を読めない (圧縮の解き方が誤っている等)。
            msg = f"Unreadable response from Prometheus: {type(err).__name__}"
            raise PrometheusError(msg) from err
        if not resp.is_success:
            try:
                failure = QueryErrorResponse.model_validate_json(resp.content)
            except ValidationError:
                pass
            else:
                _logger.warning(
                    "Prometheus rejected the query: %s: %s",
                    failure.error_type,
                    failure.error,
                )
            msg = f"HTTP {resp.status_code} from Prometheus"
            raise PrometheusError(msg)
        try:
            result = QueryResponse.model_validate_json(resp.content)
        except ValidationError as err:
            msg = "Unexpected query response from Prometheus"
            raise PrometheusError(msg) from err
        # この問い合わせは関数を使わないので、warning は sample の欠けた結果を意味する。欠けた記録から運転を組み立てない。
        if result.warnings:
            _logger.warning("Prometheus returned a partial result: %s", result.warnings)
            msg = "Partial result from Prometheus"
            raise PrometheusError(msg)
        return result


def _course(labels: dict[str, str]) -> _Course:
    kind = labels.get(COURSE_KIND_LABEL, "")
    return _Course(
        code=labels.get(COURSE_CODE_LABEL) or None,
        name=labels.get(COURSE_LABEL) or None,
        # 記録は CourseKind に今は無い値も含みうるので、そうした値で記録全体を読めなくせず、種類を不明とする。
        kind=CourseKind(kind) if kind in CourseKind else None,
    )


def _samples(response: QueryResponse, *, appliance_id: str) -> list[_Sample]:
    """応答の系列から機器の sample を選び、時刻の順の 1 本にする。"""
    # 同じ機器を job やラベルを変えて scrape し直すと別の系列になるので、時刻の順に 1 本にまとめる。
    # 同じ時刻に複数の系列の sample があれば、系列を返す順によらないよう、_precedence の大きい 1 つを残す。
    by_time: dict[datetime, _Course | None] = {}
    for series in response.data.result:
        if series.metric.get(APPLIANCE_LABEL) != appliance_id:
            continue
        course = _course(series.metric)
        for at, value in series.values:
            # この API は NaN を出さないので、NaN は記録の無い時刻として扱う。
            if math.isnan(value):
                continue
            observed = course if value > 0 else None
            if at not in by_time or _precedence(observed) > _precedence(by_time[at]):
                by_time[at] = observed
    return [_Sample(at, by_time[at]) for at in sorted(by_time)]


def _precedence(course: _Course | None) -> tuple[str, ...]:
    """同じ時刻の sample から残すものの順位。運転中を優先し、その中はコースの値で決める。"""
    if course is None:
        return ()
    return ("operating", course.code or "", course.name or "", course.kind or "")


class _Span(NamedTuple):
    """運転中の sample の連なり。"""

    course: _Course
    first_at: datetime
    last_at: datetime
    # 連なりの直後の、運転していない (か別のコースの) sample の時刻。記録が途切れたか、今も運転中なら None。
    ended_at: datetime | None


def _course_changed(course: _Course, *, previous: _Course) -> bool:
    # 運転の途中でコースの値だけを読めない sample があっても運転を分けないよう、値の無いコースは別のコースとみなさない。
    if course.code is None or previous.code is None:
        return False
    return course.code != previous.code


def _spans(samples: Iterable[_Sample]) -> list[_Span]:
    """時刻の順の sample を、運転中の sample の連なりに分ける。古い順。"""
    spans: list[_Span] = []
    current: _Span | None = None
    for sample in samples:
        if current is not None:
            gap = sample.at - current.last_at >= _MAX_GAP
            if (
                gap
                or sample.course is None
                or _course_changed(sample.course, previous=current.course)
            ):
                spans.append(current._replace(ended_at=None if gap else sample.at))
                current = None
            else:
                known = sample.course if current.course.code is None else current.course
                current = current._replace(course=known, last_at=sample.at)
        if current is None and sample.course is not None:
            current = _Span(sample.course, sample.at, sample.at, None)
    if current is not None:
        spans.append(current)
    return spans


def _run(span: _Span, *, now: datetime) -> Run:
    until = span.last_at if span.ended_at is None else span.ended_at
    return Run(
        course_code=span.course.code,
        course=span.course.name,
        course_kind=span.course.kind,
        started_at=span.first_at,
        ended_at=span.ended_at,
        # 記録が途切れた連なりは、次の sample が _MAX_GAP 以上後にあるので、ここで今も運転中にはならない。
        ongoing=span.ended_at is None and now - span.last_at < _MAX_GAP,
        duration_minutes=(until - span.first_at) // timedelta(minutes=1),
    )
