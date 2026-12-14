"""
Panasonic のアカウント (CLUB Panasonic) の Auth0 での認証。

公式アプリ「スマホで洗濯」の Auth0 client として、ログイン画面と同じ要求で ID とパスワードを送り、
Authorization Code + PKCE で token を得る。以後は refresh token で access token を更新し、
refresh token が拒否されたらログインし直す。token はメモリにだけ持つ。
"""

import asyncio
import base64
import hashlib
import re
import secrets
import time
from datetime import UTC, datetime, timedelta
from html.parser import HTMLParser
from typing import Self, override
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit

import httpx
from pydantic import BaseModel, SecretStr, ValidationError

from cuble.errors import CubleApiError, CubleAuthError, CubleTimeoutError
from cuble.models import TokenResponse, Tokens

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
# ほかの要求の更新を待つ上限。更新は refresh・ログイン・code の交換の 3 段で、それぞれを
# REQUEST_TIMEOUT_SECONDS で区切るので、その合計を待つ。
_LOCK_WAIT_SECONDS = REQUEST_TIMEOUT_SECONDS * 3
# ログインし直しが一時的な理由 (429・通信の失敗等) で失敗したら、次に試すまでこの間隔を空け、
# 失敗が続くたびに倍にして上限で止める。要求のたびに試すと、アクセスが集中したときにログインが
# Auth0 へ繰り返し飛び、試行の制限を長引かせたり、アカウントのブロックにつながったりする。
_LOGIN_RETRY_INITIAL_SECONDS = 60.0
_LOGIN_RETRY_MAX_SECONDS = 3600.0
# Auth0 のエラーコード (invalid_user_password 等) の形。応答の値は API の応答とログに載るので、この形のものだけを出す。
_ERROR_CODE = re.compile(r"[a-z0-9_]{1,64}")
# 期限の直前に使うと、API に届くまでに失効しうるので、この余裕を残して更新する。
_REFRESH_MARGIN = timedelta(minutes=5)


class _LoginPageConfig(BaseModel):
    """ログイン画面が auth0.js に渡す設定のうち、ID とパスワードの送信に要る値。"""

    auth0Tenant: str  # noqa: N815 - ログイン画面の JSON の名前
    # state・_csrf など、認可の要求に結び付けて送り返す値。
    internalOptions: dict[str, str]  # noqa: N815 - ログイン画面の JSON の名前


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


async def _login(*, user_id: str, password: SecretStr) -> Tokens:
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
            # RFC 6749 の 4.1.2.1 で、この 2 つは Auth0 側の一時的な障害を表す。
            if error in {"server_error", "temporarily_unavailable"}:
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
                    **config.internalOptions,
                    "client_id": _CLIENT_ID,
                    "redirect_uri": _REDIRECT_URI,
                    "tenant": config.auth0Tenant,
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
        expires_at=datetime.now(UTC) + timedelta(seconds=response.expires_in),
    )


class Authenticator:
    """ログインで得た token をメモリに持ち、有効な access token を返す。"""

    def __init__(
        self,
        *,
        http: httpx.AsyncClient,
        user_id: str,
        password: SecretStr,
        tokens: Tokens,
    ) -> None:
        self._http = http
        self._user_id = user_id
        self._password = password
        self._tokens = tokens
        # Auth0 がログインし直しを拒否した理由。失敗が続くと Auth0 がアカウントをブロックするので、
        # 一度拒否されたら、再起動 (ID・パスワードを直した後) まで Auth0 に要求を送らずに同じ失敗を返す。
        self._login_rejection: str | None = None
        # 一時的な理由でログインし直しに失敗した後、次に試してよい時刻 (time.monotonic) と、その次の間隔。
        self._login_retry_at: float | None = None
        self._login_retry_interval = _LOGIN_RETRY_INITIAL_SECONDS
        # 同時の要求が並んで refresh すると、rotation された refresh token の一方が無効になる。
        self._lock = asyncio.Lock()

    @classmethod
    async def login(
        cls, *, http: httpx.AsyncClient, user_id: str, password: SecretStr
    ) -> Self:
        """
        ログインし、得た token を持つ Authenticator を返す。

        Raises:
            CubleAuthError: Auth0 が ID とパスワードを拒否したか、CAPTCHA を求めたとき。
            CubleTimeoutError: Auth0 が期限までに応答しないとき。
            CubleApiError: Auth0 と通信できないか、応答を解釈できないとき。

        """
        tokens = await _login(user_id=user_id, password=password)
        return cls(http=http, user_id=user_id, password=password, tokens=tokens)

    async def access_token(self) -> str:
        """
        有効な access token を返す。期限が近ければ refresh token で更新し、それが拒否されたらログインし直す。

        Raises:
            CubleAuthError: ログインし直しても、Auth0 が拒否したとき (以後は再起動まで同じ失敗を返す)。
            CubleTimeoutError: Auth0 が期限までに応答しないとき。
            CubleApiError: Auth0 と通信できないか、応答を解釈できないとき。ログインし直しが一時的な理由で
                失敗した後、次に試すまでの間 (Auth0 に要求を送らない) を含む。

        """
        # ほかの要求が token を更新し終えるのを待つ時間を区切る。更新そのものは、Auth0 への要求の
        # timeout だけで区切る (Auth0 が refresh token を差し替えた後に止めると、新しい token を失う)。
        try:
            async with asyncio.timeout(_LOCK_WAIT_SECONDS):
                await self._lock.acquire()
        except TimeoutError as e:
            msg = "timed out waiting for another request to refresh the access token"
            raise CubleApiError(msg) from e
        try:
            if self._login_rejection is not None:
                raise CubleAuthError(self._login_rejection)
            if datetime.now(UTC) >= self._tokens.expires_at - _REFRESH_MARGIN:
                self._tokens = await self._refresh()
            return self._tokens.access_token
        finally:
            self._lock.release()

    async def _refresh(self) -> Tokens:
        # ログインし直しを待っている間は、refresh token が拒否済みなので送らない。
        if self._login_retry_at is not None:
            return await self._login_again()
        try:
            response = await _request_token(
                self._http,
                form={
                    "grant_type": "refresh_token",
                    "client_id": _CLIENT_ID,
                    "refresh_token": self._tokens.refresh_token,
                },
            )
        except CubleAuthError:
            # refresh token が失効したか取り消された。
            return await self._login_again()
        return _tokens(response, refresh_token=self._tokens.refresh_token)

    async def _login_again(self) -> Tokens:
        if self._login_retry_at is not None:
            wait = self._login_retry_at - time.monotonic()
            if wait > 0:
                msg = f"logging in again failed recently; the next attempt is in {wait:.0f} seconds"
                raise CubleApiError(msg)
        try:
            tokens = await _login(user_id=self._user_id, password=self._password)
        except CubleAuthError as e:
            self._login_rejection = str(e)
            raise
        except CubleApiError:
            self._login_retry_at = time.monotonic() + self._login_retry_interval
            self._login_retry_interval = min(
                self._login_retry_interval * 2, _LOGIN_RETRY_MAX_SECONDS
            )
            raise
        self._login_retry_at = None
        self._login_retry_interval = _LOGIN_RETRY_INITIAL_SECONDS
        return tokens
