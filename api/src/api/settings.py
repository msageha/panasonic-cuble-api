from functools import cache
from typing import Annotated

from pydantic import Field, StringConstraints, field_validator
from pydantic_settings import BaseSettings, NoDecode

# port や scheme を付けた値は Host のホスト名と一致しえないので、設定の誤りとして起動時に拒む。
type _HostName = Annotated[
    str, StringConstraints(to_lower=True, pattern=r"^[A-Za-z0-9._-]+$")
]


class Settings(BaseSettings):
    allowed_hosts: Annotated[list[_HostName], NoDecode] = Field(
        default=[],
        description=(
            "IP アドレスと localhost のほかに受け付ける、このサーバーの URL のホスト名 (`,` 区切り、port と scheme を除く)。"
            "reverse proxy の公開名や、ほかのコンテナから呼ぶときのコンテナ名を書く"
        ),
    )

    @field_validator("allowed_hosts", mode="before")
    @classmethod
    def _split_hosts(cls, value: object) -> object:
        if isinstance(value, str):
            return [host.strip() for host in value.split(",") if host.strip()]
        return value


@cache
def get_settings() -> Settings:
    return Settings()
