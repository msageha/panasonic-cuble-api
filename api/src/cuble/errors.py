class CubleError(Exception):
    """Panasonic のクラウドとの通信の失敗。"""


class CubleAuthError(CubleError):
    """Auth0 が ID とパスワードを拒否したか CAPTCHA を求めたか、refresh token を拒否した。"""


class CubleApiError(CubleError):
    """クラウドの API がエラーを返したか、応答を解釈できなかった。"""


class CubleTimeoutError(CubleApiError):
    """クラウドの API か Auth0 が、期限までに応答しなかった。"""


class CubleApplianceNotFoundError(CubleError):
    """アカウントにその ID の機器が登録されていない。"""
