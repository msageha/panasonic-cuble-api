from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel

router = APIRouter(prefix="/api")


class Health(BaseModel):
    status: Literal["ok"]


@router.get("/health", tags=["system"])
async def health() -> Health:
    """本体に触れずに、サーバーが応答できることを返す。"""
    return Health(status="ok")
