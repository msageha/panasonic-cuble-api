from functools import cache

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    # 検証エラーは起動のログに出るので、パスワードを含む入力値を載せない。
    model_config = SettingsConfigDict(env_prefix="CUBLE_", hide_input_in_errors=True)

    user_id: str = Field(
        min_length=1,
        description="Panasonic のアカウント (CLUB Panasonic) にログインするメールアドレス",
    )
    password: SecretStr = Field(
        min_length=1, description="Panasonic のアカウントのパスワード"
    )


@cache
def get_settings() -> Settings:
    return Settings()
