from collections.abc import Awaitable, Callable

from fastapi import FastAPI, Request
from fastapi.responses import RedirectResponse, Response

from api import WebFiles, router

app = FastAPI(
    title="Panasonic cuble API",
    version="0.1.0",
    description="Panasonic のドラム式洗濯機 cuble の監視・操作 API。",
)
app.include_router(router)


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
