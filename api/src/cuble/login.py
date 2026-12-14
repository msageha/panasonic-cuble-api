"""ブラウザでのログインで token を得て、CUBLE_TOKEN_FILE に保存する CLI。"""

import asyncio
import re
import sys

import httpx

from cuble.auth import LoginRequest, TokenStore, complete_login, start_login
from cuble.errors import CubleError
from cuble.settings import get_settings

# Console の行 (Failed to launch '<URL>' because ...) ごと貼られても、URL だけを取り出す。
_CALLBACK_URL = re.compile(r"auth0://[^\s'\"]+")


async def _exchange(
    *, request: LoginRequest, callback_url: str, store: TokenStore
) -> None:
    async with httpx.AsyncClient() as http:
        tokens = await complete_login(http, request=request, callback_url=callback_url)
    store.save(tokens)


def main() -> None:
    store = TokenStore(get_settings().token_file)
    request = start_login()
    print(f"""\
1. ブラウザで開発者ツールの Console を開いてから、次の URL を開いて Panasonic のアカウントでログインしてください。

{request.authorize_url}

2. ログインの後、ブラウザは auth0:// の URL を開けずに止まり、Console に次の形のエラーが出ます。
   Failed to launch 'auth0://auth.digital.panasonic.com/...?code=...&state=...'
   その行 (または auth0:// から始まる URL) を貼り付けてください。
""")  # noqa: T201 - CLI の利用者への案内
    pasted = _CALLBACK_URL.search(input("URL: "))
    if pasted is None:
        sys.exit("login failed: no auth0:// URL in the input")
    try:
        asyncio.run(
            _exchange(request=request, callback_url=pasted.group(), store=store)
        )
    except CubleError as e:
        sys.exit(f"login failed: {e}")
    print(f"token を {store.path} に保存しました。")  # noqa: T201 - CLI の利用者への案内


if __name__ == "__main__":
    main()
