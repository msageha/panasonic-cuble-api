import asyncio
from collections.abc import Awaitable
from typing import Annotated, Any, Literal, cast

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request, status
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel

from cuble.client import CubleClient
from cuble.errors import CubleTimeoutError
from cuble.models import (
    Appliance,
    ApplianceModel,
    ApplianceStatus,
    Courses,
    MyHomeCourseInput,
    MyHomeCourses,
    MyHomeOptions,
    NoticeRead,
    Notices,
    Operation,
    SupplyBrands,
    SupplySettings,
)
from metrics.client import PrometheusClient
from metrics.exposition import CONTENT_TYPE, render
from metrics.models import RunRange, Runs

router = APIRouter(prefix="/api")

# appliance_id は base64 で `/` を含みうるので、path の convertor で `/` も受け付ける。
_APPLIANCE = "/appliances/{appliance_id:path}"
_MY_HOME_COURSE = f"{_APPLIANCE}/courses/{{course_code}}/my-home-courses"
# main の exception handler が cuble の例外から変換する status。
_CLOUD_ERRORS: dict[int | str, dict[str, Any]] = {
    500: {
        "description": "Auth0 がログインで ID とパスワードを拒否したか、CAPTCHA を求めた (以後はサーバーを起動し直すまで同じ)"
    },
    502: {
        "description": "Panasonic のクラウドか Auth0 とつながらないか、エラーを返したか、応答を解釈できない"
    },
    503: {
        "description": "ログインか token の更新が一時的な理由で失敗した後、次に試すまでの間 (`Retry-After` の秒数の後に試し直せる)"
    },
    504: {"description": "Panasonic のクラウドか Auth0 が期限までに応答しない"},
}
# web UI (`web/src/api/fetcher.ts`) は要求を 30 秒で打ち切る。クラウドへの問い合わせは 1 回ごとに 30 秒まで待ち、
# 1 つの要求で token の更新を含めて何回か続くので、全体をこれで区切り、UI が打ち切る前に 504 を返す。
_CLOUD_DEADLINE_SECONDS = 25
_APPLIANCE_ERRORS: dict[int | str, dict[str, Any]] = {
    404: {"description": "アカウントにその ID の機器が登録されていない"},
    **_CLOUD_ERRORS,
}
_WRITE_ERRORS: dict[int | str, dict[str, Any]] = {
    **_APPLIANCE_ERRORS,
    502: {
        "description": "Panasonic のクラウドか Auth0 とつながらないか、エラーを返したか、応答を解釈できないか、機器が要求を受け付けなかった"
    },
    504: {
        "description": "Panasonic のクラウドか Auth0 が期限までに応答しない。要求が反映されたかは分からないので、読み直して確かめる"
    },
}
_OPERATION_ERRORS: dict[int | str, dict[str, Any]] = {
    **_WRITE_ERRORS,
    404: {
        "description": "アカウントにその ID の機器が登録されていないか、指定したわが家流コースが登録されていない"
    },
    409: {
        "description": "機器の今の状態がその操作を受け付けない (本体で遠隔操作を許可していない・運転の前の待機中でない・予約中でない等)"
    },
    422: {
        "description": "本文の形が誤っているか、コースが無い・アプリから始められない・予約できない、わが家流の設定が受け付けられない、終了時刻が早すぎる・24 時間以上先、機種がその property を書けない"
    },
}
_MY_HOME_ERRORS: dict[int | str, dict[str, Any]] = {
    **_APPLIANCE_ERRORS,
    422: {"description": "コースが機種に無いか、わが家流のコースでない"},
}
_MY_HOME_WRITE_ERRORS: dict[int | str, dict[str, Any]] = {
    **_WRITE_ERRORS,
    404: {
        "description": "アカウントにその ID の機器が登録されていないか、そのわが家流コースが登録されていない"
    },
    422: {
        "description": "本文の形が誤っているか、コースが機種に無い・わが家流のコースでない、設定の値や組み合わせが受け付けられない"
    },
}
_SETTING_ERRORS: dict[int | str, dict[str, Any]] = {
    **_WRITE_ERRORS,
    422: {
        "description": "本文の形が誤っているか、銘柄が一覧に無い・量を指定できない銘柄に量を指定した・機種がその設定を書けない"
    },
}
_CourseCode = Annotated[
    str,
    Path(
        pattern=r"^[0-9A-Fa-f]{2}$",
        description="コースの値 (`GET .../courses` の code)",
    ),
]


class Health(BaseModel):
    status: Literal["ok"]


def _cuble(request: Request) -> CubleClient:
    # app.state は型を持たないので、main の lifespan が置いた型をここで宣言する。
    return cast("CubleClient", request.app.state.cuble)


Cuble = Annotated[CubleClient, Depends(_cuble)]


def _prometheus(request: Request) -> PrometheusClient:
    # main の lifespan が、PROMETHEUS_URL があれば PrometheusClient を、無ければ None を置く。
    prometheus = cast("PrometheusClient | None", request.app.state.prometheus)
    if prometheus is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="The laundry record is unavailable: PROMETHEUS_URL is not set",
        )
    return prometheus


Prometheus = Annotated[PrometheusClient, Depends(_prometheus)]


async def _within_deadline[T](call: Awaitable[T]) -> T:
    try:
        async with asyncio.timeout(_CLOUD_DEADLINE_SECONDS):
            return await call
    except TimeoutError as e:
        msg = f"no response within {_CLOUD_DEADLINE_SECONDS} seconds"
        raise CubleTimeoutError(msg) from e


@router.get("/health", tags=["system"])
async def health() -> Health:
    """本体に触れずに、サーバーが応答できることを返す。"""
    return Health(status="ok")


@router.get("/appliances", tags=["appliances"], responses=_CLOUD_ERRORS)
async def list_appliances(cuble: Cuble) -> list[Appliance]:
    """Panasonic のアカウントに登録した洗濯機の一覧を返す。"""
    return await _within_deadline(cuble.appliances())


@router.get(
    f"{_APPLIANCE}/status",
    tags=["appliances"],
    responses={
        **_APPLIANCE_ERRORS,
        502: {
            "description": "Panasonic のクラウドか Auth0 とつながらないか、エラーを返したか、応答を解釈できないか、`live` で機器から直接読めない"
        },
    },
)
async def get_status(
    *,
    appliance_id: str,
    cuble: Cuble,
    live: Annotated[
        bool,
        Query(
            description="クラウドが持つ状態ではなく、クラウドを通して機器から直接読む。クラウドがその時点で機器と通信できないときは、クラウドが拒んで 502 になる"
        ),
    ] = False,
) -> ApplianceStatus:
    """洗濯機の今の状態 (運転の状態・工程・コース・残り時間・扉・洗剤の残量等) を返す。"""
    return await _within_deadline(cuble.status(appliance_id, live=live))


@router.get(
    f"{_APPLIANCE}/runs",
    tags=["appliances"],
    responses={
        404: {"description": "`PROMETHEUS_URL` が未設定で、記録を読めない"},
        502: {
            "description": "Prometheus がエラーか不完全な結果を返したか、応答を解釈できない"
        },
        504: {"description": "Prometheus に接続できないか、期限までに応答しない"},
    },
)
async def list_runs(
    *,
    appliance_id: str,
    prometheus: Prometheus,
    period: Annotated[
        RunRange, Query(alias="range", description="今から遡る期間")
    ] = RunRange.DAYS_7,
) -> Runs:
    """
    洗濯機の運転の記録 (いつ・どのコースを・どれだけ運転したか) を、`/api/metrics` を scrape している Prometheus から読む。

    Panasonic のクラウドには問い合わせないので、アカウントに無い機器の ID には 404 ではなく、記録の無い空の一覧を返す。
    """
    return await prometheus.runs(appliance_id, period=period)


@router.get(f"{_APPLIANCE}/model", tags=["appliances"], responses=_APPLIANCE_ERRORS)
async def get_model(*, appliance_id: str, cuble: Cuble) -> ApplianceModel:
    """洗濯機の機種の仕様 (扱う property と、その値の意味) を返す。"""
    return await _within_deadline(cuble.model(appliance_id))


@router.get(f"{_APPLIANCE}/notices", tags=["appliances"], responses=_APPLIANCE_ERRORS)
async def list_notices(
    *,
    appliance_id: str,
    cuble: Cuble,
    offset: Annotated[int, Query(ge=0, description="先頭から飛ばす件数")] = 0,
    limit: Annotated[int, Query(ge=1, le=100, description="返す最大の件数")] = 20,
) -> Notices:
    """アプリの「お知らせ」を、クラウドが返す順に返す。"""
    return await _within_deadline(
        cuble.notices(appliance_id, offset=offset, limit=limit)
    )


@router.get(
    "/metrics",
    tags=["appliances"],
    response_class=PlainTextResponse,
    responses={200: {"content": {CONTENT_TYPE: {}}}, **_CLOUD_ERRORS},
)
async def prometheus_metrics(cuble: Cuble) -> PlainTextResponse:
    """アカウントの洗濯機ごとに、運転中か (運転中はそのコース) を Prometheus の text format で返す。"""

    async def read() -> dict[str, ApplianceStatus]:
        appliances = await cuble.appliances()
        return {a.appliance_id: await cuble.status(a.appliance_id) for a in appliances}

    statuses = await _within_deadline(read())
    return PlainTextResponse(render(statuses), media_type=CONTENT_TYPE)


@router.get("/supply-brands", tags=["supplies"], responses=_CLOUD_ERRORS)
async def list_supply_brands(cuble: Cuble) -> SupplyBrands:
    """洗剤・柔軟剤の自動投入に設定できる銘柄の一覧を返す。"""
    return await _within_deadline(cuble.supply_brands())


@router.post(
    f"{_APPLIANCE}/supply-settings",
    tags=["supplies"],
    status_code=status.HTTP_204_NO_CONTENT,
    responses=_SETTING_ERRORS,
)
async def update_supply_settings(
    *, appliance_id: str, settings: SupplySettings, cuble: Cuble
) -> None:
    """
    洗剤・柔軟剤の自動投入の銘柄と量、すすぎの回数を変える。

    銘柄は `GET /api/supply-brands` の一覧から ID で選ぶ。銘柄を変えると、公式アプリと同じく投入モードも変わる
    (「未設定」なら手動投入、ほかの銘柄なら設定した量での自動投入)。
    """
    await _within_deadline(
        cuble.update_supply_settings(appliance_id, settings=settings)
    )


@router.post(
    f"{_APPLIANCE}/notices/read",
    tags=["appliances"],
    status_code=status.HTTP_204_NO_CONTENT,
    responses={
        **_WRITE_ERRORS,
        422: {"description": "本文の形が誤っているか、お知らせの ID が `.`・`..`"},
    },
)
async def mark_notice_read(
    *, appliance_id: str, notice: NoticeRead, cuble: Cuble
) -> None:
    """アプリの「お知らせ」を既読にする。そのお知らせが無いときは、クラウドが拒んで 502 になる。"""
    await _within_deadline(
        cuble.mark_notice_read(appliance_id, notice_id=notice.notice_id)
    )


@router.get(f"{_APPLIANCE}/courses", tags=["operation"], responses=_APPLIANCE_ERRORS)
async def list_courses(*, appliance_id: str, cuble: Cuble) -> Courses:
    """機種のコースと、アプリから始められるか・予約で空ける時間・わが家流の設定を指定できるかを返す。"""
    return await _within_deadline(cuble.courses(appliance_id))


@router.post(
    f"{_APPLIANCE}/operation",
    tags=["operation"],
    status_code=status.HTTP_204_NO_CONTENT,
    responses=_OPERATION_ERRORS,
)
async def operate(*, appliance_id: str, operation: Operation, cuble: Cuble) -> None:
    """
    運転を始める・予約する・予約した運転をすぐ始める・予約を取り消す・予約の終了時刻を変える。

    `action` で操作を選ぶ。予約の取り消し以外は、本体で遠隔操作を許可している
    (本体の「遠隔」が点灯している) ときだけ受け付ける。洗濯機を実際に動かすので、送る前に洗濯物と扉を確かめる。
    """
    await _within_deadline(cuble.operate(appliance_id, operation=operation))


@router.get(
    f"{_APPLIANCE}/courses/{{course_code}}/my-home-options",
    tags=["operation"],
    responses=_MY_HOME_ERRORS,
)
async def get_my_home_options(
    *, appliance_id: str, course_code: _CourseCode, cuble: Cuble
) -> MyHomeOptions:
    """わが家流のコースで、運転の細かい設定 (洗い・すすぎ・脱水・乾燥等) に選べる項目と値を返す。"""
    return await _within_deadline(
        cuble.my_home_options(appliance_id, course_code=course_code)
    )


@router.get(_MY_HOME_COURSE, tags=["operation"], responses=_MY_HOME_ERRORS)
async def list_my_home_courses(
    *, appliance_id: str, course_code: _CourseCode, cuble: Cuble
) -> MyHomeCourses:
    """わが家流のコースに登録したわが家流コースを返す。"""
    return await _within_deadline(
        cuble.my_home_courses(appliance_id, course_code=course_code)
    )


@router.post(
    _MY_HOME_COURSE,
    tags=["operation"],
    status_code=status.HTTP_204_NO_CONTENT,
    responses=_MY_HOME_WRITE_ERRORS,
)
async def create_my_home_course(
    *,
    appliance_id: str,
    course_code: _CourseCode,
    course: MyHomeCourseInput,
    cuble: Cuble,
) -> None:
    """わが家流コースを登録する。登録したコースの ID は、一覧を読み直して確かめる。"""
    await _within_deadline(
        cuble.create_my_home_course(
            appliance_id, course_code=course_code, course=course
        )
    )


@router.put(
    f"{_MY_HOME_COURSE}/{{course_id}}",
    tags=["operation"],
    status_code=status.HTTP_204_NO_CONTENT,
    responses=_MY_HOME_WRITE_ERRORS,
)
async def update_my_home_course(
    *,
    appliance_id: str,
    course_code: _CourseCode,
    course_id: str,
    course: MyHomeCourseInput,
    cuble: Cuble,
) -> None:
    """わが家流コースの名前と設定を変える。"""
    await _within_deadline(
        cuble.update_my_home_course(
            appliance_id, course_code=course_code, course_id=course_id, course=course
        )
    )


@router.delete(
    f"{_MY_HOME_COURSE}/{{course_id}}",
    tags=["operation"],
    status_code=status.HTTP_204_NO_CONTENT,
    responses=_MY_HOME_WRITE_ERRORS,
)
async def delete_my_home_course(
    *, appliance_id: str, course_code: _CourseCode, course_id: str, cuble: Cuble
) -> None:
    """わが家流コースを削除する。"""
    await _within_deadline(
        cuble.delete_my_home_course(
            appliance_id, course_code=course_code, course_id=course_id
        )
    )
