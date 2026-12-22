from functools import cache

from pydantic import Field, HttpUrl
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    # 検証エラーは起動のログに出るので、認証情報を含みうる URL を載せない。
    model_config = SettingsConfigDict(hide_input_in_errors=True)

    prometheus_url: HttpUrl | None = Field(
        default=None,
        description=(
            "洗濯の記録を読む Prometheus (同じ HTTP API を持つものを含む) の URL (例: http://prometheus:9090)。"
            "この API の /api/metrics を scrape しているものを指す。未設定なら記録を出さない"
        ),
    )


@cache
def get_settings() -> Settings:
    return Settings()
