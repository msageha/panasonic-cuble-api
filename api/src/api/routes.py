from typing import Annotated, Literal, cast

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel

from cuble.client import CubleClient
from cuble.models import Appliance, ApplianceModel, ApplianceStatus, Notices

router = APIRouter(prefix="/api")

# appliance_id は base64 で `/` を含みうるので、path の convertor で `/` も受け付ける。
_APPLIANCE = "/appliances/{appliance_id:path}"


class Health(BaseModel):
    status: Literal["ok"]


def _cuble(request: Request) -> CubleClient:
    # app.state は型を持たないので、main の lifespan が置いた型をここで宣言する。
    return cast("CubleClient", request.app.state.cuble)


Cuble = Annotated[CubleClient, Depends(_cuble)]


@router.get("/health", tags=["system"])
async def health() -> Health:
    """本体に触れずに、サーバーが応答できることを返す。"""
    return Health(status="ok")


@router.get("/appliances", tags=["appliances"])
async def list_appliances(cuble: Cuble) -> list[Appliance]:
    """Panasonic のアカウントに登録した洗濯機の一覧を返す。"""
    return await cuble.appliances()


@router.get(f"{_APPLIANCE}/status", tags=["appliances"])
async def get_status(*, appliance_id: str, cuble: Cuble) -> ApplianceStatus:
    """洗濯機の今の状態 (運転の状態・工程・コース・残り時間・扉・洗剤の残量等) を返す。"""
    return await cuble.status(appliance_id)


@router.get(f"{_APPLIANCE}/model", tags=["appliances"])
async def get_model(*, appliance_id: str, cuble: Cuble) -> ApplianceModel:
    """洗濯機の機種の仕様 (扱う property と、その値の意味) を返す。"""
    return await cuble.model(appliance_id)


@router.get(f"{_APPLIANCE}/notices", tags=["appliances"])
async def list_notices(
    *,
    appliance_id: str,
    cuble: Cuble,
    offset: Annotated[int, Query(ge=0, description="先頭から飛ばす件数")] = 0,
    limit: Annotated[int, Query(ge=1, le=100, description="返す最大の件数")] = 20,
) -> Notices:
    """アプリの「お知らせ」を、クラウドが返す順に返す。"""
    return await cuble.notices(appliance_id, offset=offset, limit=limit)
