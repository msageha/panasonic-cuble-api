class CubleError(Exception):
    """Panasonic のクラウドとの通信の失敗。"""


class CubleAuthError(CubleError):
    """Auth0 が ID とパスワードを拒否したか CAPTCHA を求めたか、refresh token を拒否した。"""


class CubleApiError(CubleError):
    """クラウドの API がエラーを返したか、応答を解釈できなかった。"""


class CubleTimeoutError(CubleApiError):
    """クラウドの API か Auth0 が、期限までに応答しなかった。"""


class CubleLoginDeferredError(CubleError):
    """ログインが一時的な理由で失敗した後で、次に試してよい時刻まで Auth0 に要求を送らなかった。"""

    def __init__(self, *, retry_after_seconds: int) -> None:
        super().__init__(
            f"logging in failed recently; the next attempt is in {retry_after_seconds} seconds"
        )
        self.retry_after_seconds = retry_after_seconds


class CubleApplianceNotFoundError(CubleError):
    """アカウントにその ID の機器が登録されていない。"""
