import ipaddress
import logging
import time
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, Request, status
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.openapi.docs import get_swagger_ui_html
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response

from api import WebFiles, router
from api.settings import get_settings as get_api_settings
from cuble.auth import Authenticator
from cuble.client import CubleClient
from cuble.errors import (
    CubleApiError,
    CubleApplianceNotFoundError,
    CubleAuthDeferredError,
    CubleAuthError,
    CubleMyHomeCourseNotFoundError,
    CubleSettingError,
    CubleStateError,
    CubleTimeoutError,
)
from cuble.settings import get_settings
from metrics.client import PrometheusClient
from metrics.errors import PrometheusConnectionError, PrometheusError
from metrics.settings import get_settings as get_metrics_settings


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
    # uvicorn は自分の logger にだけ出力先を設定するので、ほかの logger (cuble 等) の出力先と形式をここで決める。
    # level は既定の WARNING のままにする。INFO にすると、httpx が要求ごとに URL (Auth0 の state 等の query を含む) を出す。
    # 時刻は、起動環境の timezone (Docker では UTC、手元では local) によらず同じ時点を示すよう、UTC の RFC 3339 で出す。
    formatter = logging.Formatter(
        "%(asctime)s.%(msecs)03dZ %(levelname)s %(name)s: %(message)s",
        datefmt="%Y-%m-%dT%H:%M:%S",
    )
    formatter.converter = time.gmtime
    handler = logging.StreamHandler()
    handler.setFormatter(formatter)
    logging.basicConfig(handlers=[handler])
    settings = get_settings()
    prometheus_url = get_metrics_settings().prometheus_url
    # 要求の検査で使う設定の誤りも、最初の要求ではなく起動時に出す。
    get_api_settings()
    async with httpx.AsyncClient() as http:
        # 起動時にはログインせず、token が最初に要る要求でログインする。起動のたびにログインすると、
        # 失敗する ID・パスワードのまま起動し直させる運用 (restart policy・--reload) で失敗が重なり、
        # Auth0 がアカウントをブロックする。
        auth = Authenticator(
            http=http, user_id=settings.user_id, password=settings.password
        )
        app.state.cuble = CubleClient(http=http, auth=auth)
        app.state.prometheus = (
            None
            if prometheus_url is None
            else PrometheusClient(http=http, url=str(prometheus_url))
        )
        yield


app = FastAPI(
    title="Panasonic cuble API",
    version="0.1.0",
    description="Panasonic のドラム式洗濯機 cuble の状態を読み、運転の開始・予約と、わが家流コース・洗剤と柔軟剤の自動投入の設定を扱う API。Panasonic のクラウドを経由する。",
    lifespan=lifespan,
    # 既定の /docs と /redoc は、版も中身も固定しない CDN の script を API と同じ origin で動かすので使わない。
    # /docs は下の swagger_ui が返し、web UI のビルドに含めた Swagger UI を読む。
    docs_url=None,
    redoc_url=None,
)
app.include_router(router)


@app.exception_handler(RequestValidationError)
async def invalid_request(
    _request: Request, exc: RequestValidationError
) -> JSONResponse:
    # 既定の応答は各エラーに入力値を付けるが、NaN や孤立した surrogate のように JSON の応答に
    # 書けない値では応答の生成が失敗して 500 になるので除く。
    errors = [
        {key: value for key, value in error.items() if key != "input"}
        for error in exc.errors()
    ]
    return JSONResponse(
        {"detail": jsonable_encoder(errors)},
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
    )


@app.exception_handler(CubleApplianceNotFoundError)
async def appliance_not_found(
    _request: Request, exc: CubleApplianceNotFoundError
) -> JSONResponse:
    return JSONResponse(
        {"detail": f"appliance {exc} is not registered to the account"},
        status_code=status.HTTP_404_NOT_FOUND,
    )


@app.exception_handler(CubleMyHomeCourseNotFoundError)
async def my_home_course_not_found(
    _request: Request, exc: CubleMyHomeCourseNotFoundError
) -> JSONResponse:
    return JSONResponse(
        {"detail": f"my-home course {exc} is not registered"},
        status_code=status.HTTP_404_NOT_FOUND,
    )


@app.exception_handler(CubleStateError)
async def state_conflict(_request: Request, exc: CubleStateError) -> JSONResponse:
    return JSONResponse(
        {"detail": f"the appliance cannot take the operation now: {exc}"},
        status_code=status.HTTP_409_CONFLICT,
    )


@app.exception_handler(CubleSettingError)
async def setting_rejected(_request: Request, exc: CubleSettingError) -> JSONResponse:
    return JSONResponse(
        {"detail": f"cannot apply the request to the appliance: {exc}"},
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
    )


@app.exception_handler(CubleAuthError)
async def auth_failed(_request: Request, exc: CubleAuthError) -> JSONResponse:
    # サーバーの設定 (ID・パスワード) か、ログイン画面が CAPTCHA を求めたことによる失敗で、要求を変えても直らない。
    return JSONResponse(
        {"detail": f"cannot log in to the Panasonic cloud: {exc}"},
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
    )


@app.exception_handler(CubleAuthDeferredError)
async def auth_deferred(_request: Request, exc: CubleAuthDeferredError) -> JSONResponse:
    return JSONResponse(
        {"detail": f"cannot authenticate to the Panasonic cloud for now: {exc}"},
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        headers={"Retry-After": str(exc.retry_after_seconds)},
    )


@app.exception_handler(CubleApiError)
async def cloud_failed(_request: Request, exc: CubleApiError) -> JSONResponse:
    return JSONResponse(
        {"detail": f"the Panasonic cloud failed: {exc}"},
        status_code=status.HTTP_502_BAD_GATEWAY,
    )


@app.exception_handler(CubleTimeoutError)
async def cloud_timed_out(_request: Request, exc: CubleTimeoutError) -> JSONResponse:
    return JSONResponse(
        {"detail": f"the Panasonic cloud did not respond in time: {exc}"},
        status_code=status.HTTP_504_GATEWAY_TIMEOUT,
    )


@app.exception_handler(PrometheusConnectionError)
async def prometheus_unreachable(
    _request: Request, exc: PrometheusConnectionError
) -> JSONResponse:
    return JSONResponse(
        {"detail": str(exc)}, status_code=status.HTTP_504_GATEWAY_TIMEOUT
    )


@app.exception_handler(PrometheusError)
async def prometheus_failed(_request: Request, exc: PrometheusError) -> JSONResponse:
    return JSONResponse({"detail": str(exc)}, status_code=status.HTTP_502_BAD_GATEWAY)


def _is_allowed_host_name(name: str) -> bool:
    if name == "localhost" or name in get_api_settings().allowed_hosts:
        return True
    try:
        ipaddress.ip_address(name)
    except ValueError:
        return False
    return True


@app.middleware("http")
async def reject_unknown_hosts(  # noqa: PLR0917 - Starlette が位置引数で呼ぶ
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    # DNS rebinding (攻撃者のドメインをこのサーバーの IP アドレスに向ける) では、攻撃者のページがこのサーバーと同じ origin に
    # なり、ブラウザの同一 origin policy も JSON の本文の要求も効かずに洗濯機を操作できる。このとき Host は攻撃者の
    # ドメインになるので、知らない名前を拒む。IP アドレスで開いたページの origin は攻撃者が作れないので、設定なしで受け付ける。
    # Starlette の TrustedHostMiddleware は、IP アドレスをまとめて許可できないので使わない。
    # Host が無い・複数ある・不正な要求も拒む (RFC 9112 3.2)。このとき request.url は、server の IP アドレスか先頭の Host だけで
    # 組み立てられ、Host と一致しない。
    hosts = request.headers.getlist("host")
    if hosts != [request.url.netloc] or not _is_allowed_host_name(
        request.url.hostname or ""
    ):
        # reverse proxy が Host を書き換えると、ブラウザで開いた URL の名前と違うので、届いた値を示す。
        return JSONResponse(
            {
                "detail": f"Host {', '.join(hosts)!r} is not allowed: if a reverse proxy rewrote it, make the proxy forward the original Host; "
                "otherwise add the host name without the port to ALLOWED_HOSTS"
            },
            status_code=status.HTTP_400_BAD_REQUEST,
        )
    return await call_next(request)


@app.middleware("http")
async def add_security_headers(  # noqa: PLR0917 - Starlette が位置引数で呼ぶ
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    # web UI と /docs の Swagger UI からは API を呼べるので、別のサイトのページに埋め込ませない (clickjacking の防止)。
    # web UI の <meta> の CSP では frame-ancestors を指定できないので、ヘッダで付ける。
    # nosniff は、応答を Content-Type と違う種類 (JSON を script など) としてブラウザに解釈させない。
    # Starlette は後に登録した middleware を外側で動かすので、最後に登録し、ほかの middleware が返す応答にも付ける。
    response = await call_next(request)
    response.headers["Content-Security-Policy"] = "frame-ancestors 'none'"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


app.mount("/static", WebFiles())


@app.get("/", include_in_schema=False)
async def root() -> RedirectResponse:
    return RedirectResponse("/static/")


# FastAPI の既定の /docs と同じく HEAD も受ける。
@app.api_route("/docs", methods=["GET", "HEAD"], include_in_schema=False)
async def swagger_ui() -> HTMLResponse:
    return get_swagger_ui_html(
        openapi_url="/openapi.json",
        title=f"{app.title} - Swagger UI",
        swagger_js_url="/static/swagger-ui/swagger-ui-bundle.js",
        swagger_css_url="/static/swagger-ui/swagger-ui.css",
        swagger_favicon_url="/static/favicon.svg",
    )
