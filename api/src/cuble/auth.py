"""
Panasonic のアカウント (CLUB Panasonic) の Auth0 での認証。

公式アプリ「スマホで洗濯」の Auth0 client として Authorization Code + PKCE で token を得る。
この client は redirect URI にアプリの custom scheme (auth0://) しか受け付けず、ログイン画面は
CAPTCHA を要求しうるので、最初のログインは人がブラウザで行う (`cuble.login`)。
以後は refresh token で access token を更新し、token はファイルに保存する。
"""

import asyncio
import base64
import hashlib
import logging
import os
import secrets
import tempfile
from contextlib import suppress
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import NamedTuple
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx
from pydantic import ValidationError

from cuble.errors import CubleApiError, CubleAuthError, CubleTimeoutError
from cuble.models import TokenResponse, Tokens

_logger = logging.getLogger(__name__)

_CLIENT_ID = "2wSeRcOi0MoAv5ByV1tSUusr5VW3CP4v"
_AUTH0_URL = "https://auth.digital.panasonic.com"
_REDIRECT_URI = (
    "auth0://auth.digital.panasonic.com/android/com.panasonic.SmartLaundry/callback"
)
_SCOPE = "openid offline_access smartlaundry.control"
_AUDIENCE = f"https://club.panasonic.jp/{_CLIENT_ID}/api/v1/"
# httpx の timeout は接続や受信の間隔ごとにかかり、要求の全体にはかからないので、全体の待ち時間をこれで区切る。
REQUEST_TIMEOUT_SECONDS = 30
# 期限の直前に使うと、API に届くまでに失効しうるので、この余裕を残して更新する。
_REFRESH_MARGIN = timedelta(minutes=5)


class LoginRequest(NamedTuple):
    """ブラウザで開く認可 URL と、その callback を token に交換するときに照合・送信する値。"""

    authorize_url: str
    state: str
    code_verifier: str


def start_login() -> LoginRequest:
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
    return LoginRequest(
        authorize_url=f"{_AUTH0_URL}/authorize?{query}",
        state=state,
        code_verifier=code_verifier,
    )


async def complete_login(
    http: httpx.AsyncClient, *, request: LoginRequest, callback_url: str
) -> Tokens:
    """
    ブラウザが開こうとした callback URL (`auth0://...?code=...&state=...`) の code を token に交換する。

    Raises:
        CubleAuthError: callback URL が `request` に対応しないか、Auth0 が交換を拒否したとき。
        CubleTimeoutError: Auth0 が期限までに応答しないとき。
        CubleApiError: Auth0 と通信できないか、応答を解釈できないとき。

    """
    if not callback_url.startswith(_REDIRECT_URI + "?"):
        msg = f"callback URL must start with {_REDIRECT_URI}?"
        raise CubleAuthError(msg)
    query = parse_qs(urlsplit(callback_url).query)
    if query.get("state") != [request.state]:
        msg = "state of the callback URL does not match this login"
        raise CubleAuthError(msg)
    if "code" not in query:
        msg = f"callback URL has no code: {query.get('error_description', query.get('error'))}"
        raise CubleAuthError(msg)
    response = await _request_token(
        http,
        form={
            "grant_type": "authorization_code",
            "client_id": _CLIENT_ID,
            "code": query["code"][0],
            "code_verifier": request.code_verifier,
            "redirect_uri": _REDIRECT_URI,
        },
    )
    if response.refresh_token is None:
        msg = "Auth0 returned no refresh token"
        raise CubleAuthError(msg)
    return _tokens(response, refresh_token=response.refresh_token)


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
    if response.is_error:
        # 応答の本文は API の応答に載るので、想定外の内容を出さないよう status だけを出す。
        msg = f"Auth0 rejected the token request with HTTP {response.status_code}; run `mise run login` again"
        raise CubleAuthError(msg)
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


class TokenStore:
    """token を JSON で保存するファイル。refresh token を含むので、所有者だけが読める権限で書く。"""

    def __init__(self, path: Path) -> None:
        self.path = path

    def load(self) -> Tokens:
        """
        保存した token を読む。

        Raises:
            CubleAuthError: ファイルが無いか、読めないとき。

        """
        try:
            return Tokens.model_validate_json(self.path.read_bytes())
        except FileNotFoundError as e:
            msg = f"token file {self.path} does not exist; run `mise run login`"
            raise CubleAuthError(msg) from e
        except OSError as e:
            msg = f"cannot read token file {self.path}: {e}"
            raise CubleAuthError(msg) from e
        except ValidationError as e:
            msg = f"token file {self.path} is invalid at {_error_fields(e)}; run `mise run login` again"
            raise CubleAuthError(msg) from None

    def check_writable(self) -> None:
        """
        token を保存できることを確かめる。

        Raises:
            CubleAuthError: 保存先のディレクトリに書けないとき。

        """
        # Auth0 は refresh のたびに refresh token を差し替えるので、更新した後に保存できないと
        # 古い refresh token しか残らず、ログインし直すまで使えなくなる。更新の前に確かめる。
        if not os.access(self.path.parent, os.W_OK):
            msg = f"cannot write to the directory of token file {self.path}"
            raise CubleAuthError(msg)

    def save(self, tokens: Tokens) -> None:
        """
        token を保存する。

        Raises:
            CubleAuthError: 保存できないとき。

        """
        # 書きかけのファイルを読ませないよう、同じディレクトリの一時ファイルに書いてから置き換える。
        # ファイルだけを bind mount した場所は置き換えられないので、ディレクトリごと mount する。
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=self.path.parent, prefix=".token-")
        except OSError as e:
            msg = f"cannot save token file {self.path}: {e}; fix the location and run `mise run login`"
            raise CubleAuthError(msg) from e
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(tokens.model_dump_json().encode())
            Path(tmp).replace(self.path)
        except OSError as e:
            # 後片付けの失敗で、保存の失敗を隠さない。
            with suppress(OSError):
                Path(tmp).unlink(missing_ok=True)
            msg = f"cannot save token file {self.path}: {e}; fix the location and run `mise run login`"
            raise CubleAuthError(msg) from e
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise


class Authenticator:
    """
    保存した token から有効な access token を返し、期限が近ければ refresh token で更新して保存し直す。

    token は呼ぶたびにファイルから読む。サーバーを動かしたまま `cuble.login` でログインし直したときに、
    その token を使うため。
    """

    def __init__(self, *, http: httpx.AsyncClient, store: TokenStore) -> None:
        self._http = http
        self._store = store
        # 実行中の更新。同時の要求が並んで refresh すると、rotation された refresh token の一方が無効になるので、
        # 更新中に来た要求は同じ更新を待つ。
        self._refresh: asyncio.Task[str] | None = None

    async def access_token(self) -> str:
        """
        有効な access token を返す。

        呼び出し元が待つのをやめても (期限による cancel など)、始めた更新は最後まで行って保存する。

        Raises:
            CubleAuthError: token が無いか、更新を Auth0 が拒否したとき。
            CubleTimeoutError: Auth0 が期限までに応答しないとき。
            CubleApiError: Auth0 と通信できないか、応答を解釈できないとき。

        """
        tokens = self._store.load()
        if datetime.now(UTC) < tokens.expires_at - _REFRESH_MARGIN:
            return tokens.access_token
        if self._refresh is None:
            self._refresh = asyncio.create_task(self._refresh_tokens(tokens))
            self._refresh.add_done_callback(self._forget_refresh)
        # Auth0 が refresh token を差し替えた後に更新を止めると、新しい token を保存できず、ログインし直すまで
        # 使えなくなる。呼び出し元の cancel が更新に及ばないよう shield する。
        return await asyncio.shield(self._refresh)

    async def wait_for_refresh(self) -> None:
        """実行中の更新があれば、終わるまで待つ。更新の失敗は投げない (`_forget_refresh` が記録する)。"""
        if self._refresh is not None:
            await asyncio.wait([self._refresh])

    def _forget_refresh(self, task: asyncio.Task[str]) -> None:
        self._refresh = None
        # 待っていた呼び出し元がみな期限でやめた後に失敗すると、ほかに受け取る者がいないので、失敗はすべてここで記録する。
        if not task.cancelled() and (error := task.exception()) is not None:
            _logger.warning("access token refresh failed: %s", error)

    async def _refresh_tokens(self, tokens: Tokens) -> str:
        self._store.check_writable()
        response = await _request_token(
            self._http,
            form={
                "grant_type": "refresh_token",
                "client_id": _CLIENT_ID,
                "refresh_token": tokens.refresh_token,
            },
        )
        refreshed = _tokens(response, refresh_token=tokens.refresh_token)
        # 更新の間に `cuble.login` が新しい token を保存していれば、それを上書きしない。
        current = self._store.load()
        if current.refresh_token != tokens.refresh_token:
            return current.access_token
        self._store.save(refreshed)
        return refreshed.access_token
