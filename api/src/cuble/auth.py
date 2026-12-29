"""
Panasonic のアカウント (CLUB Panasonic) の Auth0 での認証。

公式アプリ「スマホで洗濯」の Auth0 client として、token が最初に要るときに、ログイン画面と同じ要求で
ID とパスワードを送り、Authorization Code + PKCE で token を得る。以後は refresh token で access token を
更新し、refresh token が拒否されたらログインし直す。token はメモリにだけ持つ。
"""

import asyncio
import base64
import hashlib
import logging
import math
import re
import secrets
import time
from datetime import UTC, datetime, timedelta
from html.parser import HTMLParser
from typing import override
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit

import httpx
from pydantic import BaseModel, Field, SecretStr, ValidationError

from cuble.errors import (
    CubleApiError,
    CubleAuthDeferredError,
    CubleAuthError,
    CubleError,
    CubleTimeoutError,
)
from cuble.models import TokenResponse, Tokens

_logger = logging.getLogger(__name__)

_CLIENT_ID = "2wSeRcOi0MoAv5ByV1tSUusr5VW3CP4v"
_AUTH0_URL = "https://auth.digital.panasonic.com"
# この client は redirect URI にアプリの custom scheme しか受け付けない。サーバーはこの URL へ
# redirect されたところで止め、query の code を token に交換する。
_REDIRECT_URI = (
    "auth0://auth.digital.panasonic.com/android/com.panasonic.SmartLaundry/callback"
)
_SCOPE = "openid offline_access smartlaundry.control"
_AUDIENCE = f"https://club.panasonic.jp/{_CLIENT_ID}/api/v1/"
# ログイン画面が ID とパスワードを照合させる Auth0 の connection。
_CONNECTION = "CLUBPanasonic-Authentication"
# Auth0 の Bot Detection は、httpx の既定の User-Agent (python-httpx/<版>) からのログインには
# CAPTCHA を求めて拒否するので、ブラウザの User-Agent を送る。
_LOGIN_USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
# ログイン画面の redirect の連なりは数回で終わるので、それを超えたら異常として止める。
_MAX_LOGIN_REDIRECTS = 10
# httpx の timeout は接続や受信の間隔ごとにかかり、要求の全体にはかからないので、全体の待ち時間をこれで区切る。
REQUEST_TIMEOUT_SECONDS = 30
# ログインが一時的な理由 (429・通信の失敗等) で失敗したら、次に試すまでこの間隔を空け、
# 失敗が続くたびに倍にして上限で止める。要求のたびに試すと、アクセスが集中したときにログインが
# Auth0 へ繰り返し飛び、試行の制限を長引かせたり、アカウントのブロックにつながったりする。
_LOGIN_RETRY_INITIAL_SECONDS = 60.0
_LOGIN_RETRY_MAX_SECONDS = 3600.0
# refresh が一時的な理由で失敗したら、次に Auth0 に送るまでこの間隔を空ける。refresh の失敗はアカウントのブロックに
# つながらないので、ログインと違って間隔を延ばさず、障害が解けたら早く復帰させる。
_REFRESH_RETRY_SECONDS = 60.0
# クラウドが拒否した access token を取り直すのは、得てからこの時間がたったものだけにする。得たばかりの token も拒否される
# とき (規約の再同意の要求やクラウドの障害等) は取り直しても直らないので、要求のたびに Auth0 へ refresh を送らない。
_REJECTED_TOKEN_MIN_AGE_SECONDS = 300.0
# Auth0 のエラーコード (invalid_user_password 等) の形。応答の値は API の応答とログに載るので、この形のものだけを出す。
_ERROR_CODE = re.compile(r"[a-z0-9_]{1,64}")
# 期限が切れる前に更新を終えるよう、この余裕を残して始める。
_REFRESH_MARGIN = timedelta(minutes=5)


class _LoginPageConfig(BaseModel):
    """ログイン画面が auth0.js に渡す設定のうち、ID とパスワードの送信に要る値。"""

    tenant: str = Field(alias="auth0Tenant")
    # state・_csrf など、認可の要求に結び付けて送り返す値。
    internal_options: dict[str, str] = Field(alias="internalOptions")


class _CallbackFormParser(HTMLParser):
    """ID とパスワードの照合の後に Auth0 が返す、自動で送信される form の送信先と hidden の値を集める。"""

    def __init__(self) -> None:
        super().__init__()
        self.action: str | None = None
        self.fields: dict[str, str] = {}
        self._in_form = False
        self._form_seen = False

    @override
    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = dict(attrs)
        if tag == "form" and not self._form_seen:
            self._form_seen = self._in_form = True
            self.action = values.get("action")
        elif (
            tag == "input"
            and self._in_form
            and (name := values.get("name")) is not None
        ):
            self.fields[name] = values.get("value") or ""

    @override
    def handle_endtag(self, tag: str) -> None:
        if tag == "form":
            self._in_form = False


async def _password_login(*, user_id: str, password: SecretStr) -> Tokens:
    """
    ログイン画面と同じ要求で ID とパスワードを送り、token を得る。

    Raises:
        CubleAuthError: Auth0 が ID とパスワードを拒否したか、CAPTCHA を求めたとき。
        CubleTimeoutError: Auth0 が期限までに応答しないとき。
        CubleApiError: Auth0 と通信できないか、応答を解釈できないとき。

    """
    code_verifier = secrets.token_urlsafe(64)
    code_challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(code_verifier.encode()).digest())
        .decode()
        .rstrip("=")
    )
    state = secrets.token_urlsafe(16)
    query = urlencode(
        {
            "response_type": "code",
            "client_id": _CLIENT_ID,
            "redirect_uri": _REDIRECT_URI,
            "scope": _SCOPE,
            "audience": _AUDIENCE,
            "code_challenge": code_challenge,
            "code_challenge_method": "S256",
            "state": state,
        }
    )
    # ログイン画面の cookie (_csrf 等) を、クラウドの API の要求と混ぜないよう、ログインごとに client を分ける。
    async with httpx.AsyncClient(headers={"User-Agent": _LOGIN_USER_AGENT}) as http:
        callback_url = await _submit_credentials(
            http,
            authorize_url=f"{_AUTH0_URL}/authorize?{query}",
            user_id=user_id,
            password=password,
        )
        callback = parse_qs(urlsplit(callback_url).query)
        if callback.get("state") != [state]:
            msg = "state of the login callback does not match the login request"
            raise CubleApiError(msg)
        if "code" not in callback:
            error = _error_code(callback.get("error", [None])[0])
            msg = f"Auth0 returned no authorization code ({error})"
            # RFC 6749 の 4.1.2.1 で、server_error と temporarily_unavailable は Auth0 側の一時的な障害を表す。
            # エラーコードの無い応答は、ログインの拒否とは判断できない。
            if error is None or error in {"server_error", "temporarily_unavailable"}:
                raise CubleApiError(msg)
            raise CubleAuthError(msg)
        # ID とパスワードは受け付けられているので、ここからの失敗はログインの拒否として扱わない。
        try:
            response = await _request_token(
                http,
                form={
                    "grant_type": "authorization_code",
                    "client_id": _CLIENT_ID,
                    "code": callback["code"][0],
                    "code_verifier": code_verifier,
                    "redirect_uri": _REDIRECT_URI,
                },
            )
        except CubleAuthError as e:
            raise CubleApiError(str(e)) from None
    if response.refresh_token is None:
        msg = "Auth0 returned no refresh token"
        raise CubleApiError(msg)
    return _tokens(response, refresh_token=response.refresh_token)


async def _submit_credentials(
    http: httpx.AsyncClient, *, authorize_url: str, user_id: str, password: SecretStr
) -> str:
    """ログイン画面を開いて ID とパスワードを送り、Auth0 が redirect する redirect URI (code を含む) を返す。"""
    try:
        async with asyncio.timeout(REQUEST_TIMEOUT_SECONDS):
            page = await http.get(authorize_url, follow_redirects=True)
            page.raise_for_status()
            if not str(page.url).startswith(_AUTH0_URL + "/"):
                msg = "Auth0 authorize did not redirect to its login page"
                raise CubleApiError(msg)
            config = _login_page_config(page.text)
            response = await http.post(
                f"{_AUTH0_URL}/usernamepassword/login",
                json={
                    **config.internal_options,
                    "client_id": _CLIENT_ID,
                    "redirect_uri": _REDIRECT_URI,
                    "tenant": config.tenant,
                    "connection": _CONNECTION,
                    "username": user_id,
                    "password": password.get_secret_value(),
                },
            )
            # Auth0 は ID とパスワードの誤りと CAPTCHA の要求を、エラーコード付きの 4xx で返す。
            # コードの無い 4xx と、時間がたてば解ける 429 (試行の制限) は、ログインの拒否として扱わない。
            code = _error_code(_json_field(response, name="code"))
            if (
                response.is_client_error
                and response.status_code != httpx.codes.TOO_MANY_REQUESTS
                and code is not None
            ):
                msg = f"Auth0 rejected the login with HTTP {response.status_code} ({code})"
                raise CubleAuthError(msg)
            response.raise_for_status()
            return await _follow_callback(http, login=response)
    except (httpx.TimeoutException, TimeoutError) as e:
        msg = "Auth0 login timed out"
        raise CubleTimeoutError(msg) from e
    except httpx.HTTPStatusError as e:
        # 元の例外は URL の query (state 等) を含むので、連鎖させない。
        msg = f"Auth0 login failed with HTTP {e.response.status_code} from {e.request.url.path}"
        raise CubleApiError(msg) from None
    except httpx.HTTPError as e:
        msg = f"Auth0 login failed: {e!r}"
        raise CubleApiError(msg) from e
    except ValueError, httpx.InvalidURL:
        # form の送信先や redirect の先の URL が壊れている。URL は state 等を含むので出さない。
        msg = "Auth0 login returned an invalid URL"
        raise CubleApiError(msg) from None


def _login_page_config(html: str) -> _LoginPageConfig:
    # ログイン画面は設定の JSON を base64 にして window.atob('<base64>') で読む。
    start = html.find("window.atob('")
    end = html.find("')", start)
    if start == -1 or end == -1:
        msg = "Auth0 login page has no configuration"
        raise CubleApiError(msg)
    encoded = html[start + len("window.atob('") : end]
    try:
        return _LoginPageConfig.model_validate_json(base64.b64decode(encoded))
    except ValidationError as e:
        # 検証エラーの文字列は入力値 (state 等) を含むので、項目の名前だけを出す。
        msg = f"Auth0 login page has an unexpected configuration: {_error_fields(e)}"
        raise CubleApiError(msg) from None
    except ValueError:
        msg = "Auth0 login page has a configuration that is not base64 JSON"
        raise CubleApiError(msg) from None


def _json_field(response: httpx.Response, *, name: str) -> object:
    try:
        body = response.json()
    except ValueError:
        return None
    return body.get(name) if isinstance(body, dict) else None


def _error_code(value: object) -> str | None:
    if isinstance(value, str) and _ERROR_CODE.fullmatch(value):
        return value
    return None


async def _follow_callback(http: httpx.AsyncClient, *, login: httpx.Response) -> str:
    """ID とパスワードの照合の後の form を送り、redirect を辿って redirect URI (code を含む) を返す。"""
    form = _CallbackFormParser()
    form.feed(login.text)
    # form は Auth0 の認証の結果を含み、redirect の先は認可の途中の状態を受け取るので、Auth0 以外へは送らない。
    if form.action is None:
        msg = "Auth0 login response has no form"
        raise CubleApiError(msg)
    url = urljoin(str(login.url), form.action)
    if not url.startswith(_AUTH0_URL + "/"):
        msg = "Auth0 login form posts outside Auth0"
        raise CubleApiError(msg)
    response = await http.post(url, data=form.fields)
    for _ in range(_MAX_LOGIN_REDIRECTS):
        if not response.is_redirect:
            response.raise_for_status()
            break
        location = response.headers.get("Location")
        if location is None:
            break
        url = urljoin(str(response.url), location)
        # httpx は custom scheme の URL へ進めないので、redirect URI は自分で受け取る。
        if url.startswith(_REDIRECT_URI + "?"):
            return url
        if not url.startswith(_AUTH0_URL + "/"):
            msg = "Auth0 login redirected outside Auth0"
            raise CubleApiError(msg)
        response = await http.get(url)
    msg = "Auth0 login did not redirect to the app"
    raise CubleApiError(msg)


async def _request_token(
    http: httpx.AsyncClient, *, form: dict[str, str]
) -> TokenResponse:
    try:
        async with asyncio.timeout(REQUEST_TIMEOUT_SECONDS):
            response = await http.post(f"{_AUTH0_URL}/oauth/token", data=form)
    except (httpx.TimeoutException, TimeoutError) as e:
        msg = "Auth0 token request timed out"
        raise CubleTimeoutError(msg) from e
    except httpx.HTTPError as e:
        msg = f"Auth0 token request failed: {e!r}"
        raise CubleApiError(msg) from e
    if (
        response.status_code == httpx.codes.TOO_MANY_REQUESTS
        or response.is_server_error
    ):
        # 一時的な障害で、ログインし直しても直らない。
        msg = f"Auth0 token request failed with HTTP {response.status_code}"
        raise CubleApiError(msg)
    # invalid_grant は、refresh token か authorization code が失効・取り消し・誤りで使えないことを表す。
    # ほかの 4xx (client の設定の誤り等) は、ログインし直しても直らない。
    if response.is_error and _json_field(response, name="error") == "invalid_grant":
        msg = f"Auth0 rejected the token request with HTTP {response.status_code} (invalid_grant)"
        raise CubleAuthError(msg)
    if response.is_error:
        msg = f"Auth0 token request failed with HTTP {response.status_code}"
        raise CubleApiError(msg)
    try:
        return TokenResponse.model_validate_json(response.content)
    except ValidationError as e:
        # pydantic の検証エラーの文字列は入力値 (token) を含むので、項目の名前だけを出す。
        msg = f"Auth0 returned an unexpected token response: {_error_fields(e)}"
        raise CubleApiError(msg) from None


def _error_fields(error: ValidationError) -> list[str]:
    return [".".join(map(str, e["loc"])) for e in error.errors()]


def _tokens(response: TokenResponse, *, refresh_token: str) -> Tokens:
    return Tokens(
        access_token=response.access_token,
        refresh_token=response.refresh_token or refresh_token,
        obtained_at=time.monotonic(),
        expires_at=datetime.now(UTC) + timedelta(seconds=response.expires_in),
    )


class Authenticator:
    """ID とパスワードでログインして得た token をメモリに持ち、有効な access token を返す。"""

    def __init__(
        self, *, http: httpx.AsyncClient, user_id: str, password: SecretStr
    ) -> None:
        self._http = http
        self._user_id = user_id
        self._password = password
        # ログインするまでは None。
        self._tokens: Tokens | None = None
        # Auth0 がログインを拒否した理由。失敗が続くと Auth0 がアカウントをブロックするので、
        # 一度拒否されたら、再起動 (ID・パスワードを直した後) まで Auth0 に要求を送らずに同じ失敗を返す。
        self._login_rejection: str | None = None
        # 一時的な理由でログインか refresh に失敗した後、次に試してよい時刻 (time.monotonic)。
        self._retry_at = 0.0
        self._login_retry_interval = _LOGIN_RETRY_INITIAL_SECONDS
        # 実行中の token の更新 (refresh かログイン)。同時の要求が並んで refresh すると、rotation された
        # refresh token の一方が無効になるので、更新中に来た要求は同じ更新を待つ。
        self._update: asyncio.Task[str] | None = None

    async def access_token(self) -> str:
        """
        有効な access token を返す。

        token が無いか期限が切れていれば、ログインか refresh token での更新を待つ。期限が近いだけなら、更新を始めて、
        終わるのを待たずに今の token を返す。refresh token が拒否されたら、更新の中でログインし直す。

        Raises:
            CubleAuthError: Auth0 が ID とパスワードを拒否したか、CAPTCHA を求めたとき (以後は再起動まで同じ失敗を返す)。
            CubleAuthDeferredError: ログインか token の更新が一時的な理由で失敗した後、次に試すまでの間 (Auth0 に要求を送らない)。
            CubleTimeoutError: Auth0 が期限までに応答しないとき。
            CubleApiError: Auth0 と通信できないか、応答を解釈できないとき。

        """
        tokens = self._tokens
        now = datetime.now(UTC)
        if tokens is not None and now < tokens.expires_at - _REFRESH_MARGIN:
            return tokens.access_token
        retry_wait = self._retry_at - time.monotonic()
        if self._update is None and retry_wait <= 0:
            self._update = asyncio.create_task(self._update_tokens())
            self._update.add_done_callback(self._report_update_failure)
        if tokens is not None and now < tokens.expires_at:
            return tokens.access_token
        if self._update is None:
            raise CubleAuthDeferredError(retry_after_seconds=math.ceil(retry_wait))
        # 更新は Auth0 への要求の timeout だけで区切り、呼び出し元の cancel (要求の期限等) が及ばないよう shield する。
        # Auth0 が refresh token を差し替えた後に止めると新しい token を失い、ログインの途中で止めると失敗として
        # 記録されないので、次の要求が間隔を空けずにログインを試し直す。
        return await asyncio.shield(self._update)

    def discard(self, access_token: str) -> bool:
        """
        クラウドが拒否した access token を捨て、次の access_token() で取り直させる。

        得たばかりの token は、取り直しても拒否されるとみて捨てない。同時に拒否された要求の一方が先に取り直した token も捨てない。

        Returns:
            access_token() が、拒否された token とは別の token を返すか。

        """
        if self._tokens is None or self._tokens.access_token != access_token:
            return True
        age = time.monotonic() - self._tokens.obtained_at
        if age < _REJECTED_TOKEN_MIN_AGE_SECONDS:
            return False
        self._tokens = self._tokens.model_copy(update={"expires_at": datetime.now(UTC)})
        return True

    async def _update_tokens(self) -> str:
        try:
            tokens = None
            if self._tokens is not None and self._tokens.refresh_token is not None:
                tokens = await self._refresh(self._tokens.refresh_token)
                if tokens is None:
                    # access token は期限まで使えるので、ログインが終わるまで残す。
                    self._tokens = self._tokens.model_copy(
                        update={"refresh_token": None}
                    )
            if tokens is None:
                tokens = await self._log_in()
            self._tokens = tokens
            return tokens.access_token
        finally:
            # 終わった更新を、この後に来た要求に待たせない (その要求は、更新が残した状態から判断する)。
            self._update = None

    def _report_update_failure(self, task: asyncio.Task[str]) -> None:
        # 期限が近いだけのときの更新と、待っていた呼び出し元がみな cancel された更新の失敗は、ほかに受け取る者がいない。
        # CubleError は、_log_in と _refresh が記録して後の要求に反映するので、取り出すだけにする。
        if task.cancelled():
            return
        error = task.exception()
        if error is not None and not isinstance(error, CubleError):
            _logger.error("access token update failed unexpectedly", exc_info=error)

    async def _refresh(self, refresh_token: str) -> Tokens | None:
        """refresh token で token を更新する。Auth0 が refresh token を拒否したら None を返す。"""
        try:
            response = await _request_token(
                self._http,
                form={
                    "grant_type": "refresh_token",
                    "client_id": _CLIENT_ID,
                    "refresh_token": refresh_token,
                },
            )
        except CubleAuthError:
            # refresh token が失効したか取り消された。
            return None
        except CubleApiError as e:
            # 次に試すまでの間の要求には、理由ではなく秒数だけを返すので、ログにも残す。
            self._retry_at = time.monotonic() + _REFRESH_RETRY_SECONDS
            _logger.warning(
                "token refresh failed; retrying in %d seconds: %s",
                _REFRESH_RETRY_SECONDS,
                e,
            )
            raise
        return _tokens(response, refresh_token=refresh_token)

    async def _log_in(self) -> Tokens:
        if self._login_rejection is not None:
            raise CubleAuthError(self._login_rejection)
        try:
            tokens = await _password_login(
                user_id=self._user_id, password=self._password
            )
        # 失敗の理由は、要求の期限で呼び出し元がみな打ち切られた後も運用者に届くよう、ログにも残す
        # (以後の要求は、Auth0 に送らずに同じ拒否か、次に試すまでの秒数だけを返す)。
        except CubleAuthError as e:
            self._login_rejection = str(e)
            _logger.error("login rejected; not retrying until restart: %s", e)  # noqa: TRY400 - 例外の文字列が原因のすべてで、traceback は要らない
            raise
        except CubleApiError as e:
            self._retry_at = time.monotonic() + self._login_retry_interval
            _logger.warning(
                "login failed; retrying in %d seconds: %s",
                self._login_retry_interval,
                e,
            )
            self._login_retry_interval = min(
                self._login_retry_interval * 2, _LOGIN_RETRY_MAX_SECONDS
            )
            raise
        self._login_retry_interval = _LOGIN_RETRY_INITIAL_SECONDS
        return tokens
