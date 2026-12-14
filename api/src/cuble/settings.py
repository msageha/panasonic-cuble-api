from functools import cache
from pathlib import Path
from typing import Annotated

from pydantic import BeforeValidator, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


def _not_empty(value: object) -> object:
    if value == "":
        msg = "must not be empty"
        raise ValueError(msg)
    return value


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="CUBLE_")

    # 空の文字列は Path にすると "." になり、起動した後に読めないディレクトリとして失敗するので、起動時に拒否する。
    token_file: Annotated[Path, BeforeValidator(_not_empty)] = Field(
        description="ログインで得た token を保存するファイル。refresh token を含むので、ほかのユーザーが読めない場所に置く"
    )


@cache
def get_settings() -> Settings:
    return Settings()
