class CubleError(Exception):
    """Panasonic のクラウドとの通信の失敗。"""


class CubleAuthError(CubleError):
    """Auth0 が ID とパスワードを拒否したか CAPTCHA を求めたか、refresh token を拒否した。"""


class CubleApiError(CubleError):
    """クラウドの API がエラーを返したか、応答を解釈できなかった。"""


class CubleTimeoutError(CubleApiError):
    """クラウドの API か Auth0 が、期限までに応答しなかった。"""


class CubleAuthDeferredError(CubleError):
    """ログインか token の更新が一時的な理由で失敗した後で、次に試してよい時刻まで Auth0 に要求を送らなかった。"""

    def __init__(self, *, retry_after_seconds: int) -> None:
        super().__init__(
            f"getting an access token failed recently; the next attempt is in {retry_after_seconds} seconds"
        )
        self.retry_after_seconds = retry_after_seconds


class CubleApplianceNotFoundError(CubleError):
    """アカウントにその ID の機器が登録されていない。"""


class CubleSettingError(CubleError):
    """要求を、その機器に送れる値にできない (一覧に無い銘柄・コース・受け付けない設定や時刻・機種が書けない property 等)。"""


class CubleStateError(CubleError):
    """機器の今の状態が、その操作を受け付けない (本体で遠隔操作を許可していない・待機中や予約中でない等)。"""


class CubleMyHomeCourseNotFoundError(CubleError):
    """そのわが家流のコースに、その ID のわが家流コースが登録されていない。"""
