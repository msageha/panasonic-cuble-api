from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, Request, status
from fastapi.responses import JSONResponse, RedirectResponse, Response

from api import WebFiles, router
from cuble.auth import Authenticator
from cuble.client import CubleClient
from cuble.errors import (
    CubleApiError,
    CubleApplianceNotFoundError,
    CubleAuthError,
    CubleLoginDeferredError,
    CubleTimeoutError,
)
from cuble.settings import get_settings


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
    settings = get_settings()
    async with httpx.AsyncClient() as http:
        # 起動時にはログインせず、token が最初に要る要求でログインする。起動のたびにログインすると、
        # 失敗する ID・パスワードのまま起動し直させる運用 (restart policy・--reload) で失敗が重なり、
        # Auth0 がアカウントをブロックする。
        auth = Authenticator(
            http=http, user_id=settings.user_id, password=settings.password
        )
        app.state.cuble = CubleClient(http=http, auth=auth)
        yield


app = FastAPI(
    title="Panasonic cuble API",
    version="0.1.0",
    description="Panasonic のドラム式洗濯機 cuble の状態を、Panasonic のクラウドから読む API。",
    lifespan=lifespan,
)
app.include_router(router)


@app.exception_handler(CubleApplianceNotFoundError)
async def appliance_not_found(
    _request: Request, exc: CubleApplianceNotFoundError
) -> JSONResponse:
    return JSONResponse(
        {"detail": f"appliance {exc} is not registered to the account"},
        status_code=status.HTTP_404_NOT_FOUND,
    )


@app.exception_handler(CubleAuthError)
async def auth_failed(_request: Request, exc: CubleAuthError) -> JSONResponse:
    # サーバーの設定 (ID・パスワード) か、ログイン画面が CAPTCHA を求めたことによる失敗で、要求を変えても直らない。
    return JSONResponse(
        {"detail": f"cannot log in to the Panasonic cloud: {exc}"},
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
    )


@app.exception_handler(CubleLoginDeferredError)
async def login_deferred(
    _request: Request, exc: CubleLoginDeferredError
) -> JSONResponse:
    return JSONResponse(
        {"detail": f"cannot log in to the Panasonic cloud for now: {exc}"},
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
