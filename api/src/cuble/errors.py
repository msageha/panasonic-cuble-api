class CubleError(Exception):
    """Panasonic のクラウドとの通信の失敗。"""


class CubleAuthError(CubleError):
    """token が無い・読めない・保存できないか、Auth0 が認証や token の更新を拒否した。"""


class CubleApiError(CubleError):
    """クラウドの API がエラーを返したか、応答を解釈できなかった。"""


class CubleTimeoutError(CubleApiError):
    """クラウドの API か Auth0 が、期限までに応答しなかった。"""


class CubleApplianceNotFoundError(CubleError):
    """アカウントにその ID の機器が登録されていない。"""
