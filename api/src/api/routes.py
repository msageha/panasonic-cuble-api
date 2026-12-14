import asyncio
from collections.abc import Awaitable
from typing import Annotated, Any, Literal, cast

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel

from cuble.client import CubleClient
from cuble.errors import CubleTimeoutError
from cuble.models import Appliance, ApplianceModel, ApplianceStatus, Notices

router = APIRouter(prefix="/api")

# appliance_id は base64 で `/` を含みうるので、path の convertor で `/` も受け付ける。
_APPLIANCE = "/appliances/{appliance_id:path}"
# main の exception handler が cuble の例外から変換する status。
_CLOUD_ERRORS: dict[int | str, dict[str, Any]] = {
    500: {
        "description": "Auth0 がログインで ID とパスワードを拒否したか、CAPTCHA を求めた (以後はサーバーを起動し直すまで同じ)"
    },
    502: {
        "description": "Panasonic のクラウドか Auth0 とつながらないか、エラーを返したか、応答を解釈できない"
    },
    503: {
        "description": "ログインが一時的な理由で失敗した後、次に試すまでの間 (`Retry-After` の秒数の後に試し直せる)"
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


class Health(BaseModel):
    status: Literal["ok"]


def _cuble(request: Request) -> CubleClient:
    # app.state は型を持たないので、main の lifespan が置いた型をここで宣言する。
    return cast("CubleClient", request.app.state.cuble)


Cuble = Annotated[CubleClient, Depends(_cuble)]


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


@router.get(f"{_APPLIANCE}/status", tags=["appliances"], responses=_APPLIANCE_ERRORS)
async def get_status(*, appliance_id: str, cuble: Cuble) -> ApplianceStatus:
    """洗濯機の今の状態 (運転の状態・工程・コース・残り時間・扉・洗剤の残量等) を返す。"""
    return await _within_deadline(cuble.status(appliance_id))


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
