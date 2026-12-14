"""
Panasonic のクラウド (公式アプリ「スマホで洗濯」の API) から洗濯機の情報を読むクライアント。

洗濯機は LAN に API を開いておらず、クラウドとだけ通信するので、状態はクラウドを経由して読む。
"""

import asyncio
from datetime import UTC, datetime

import httpx
from pydantic import BaseModel, ValidationError

from cuble.auth import REQUEST_TIMEOUT_SECONDS, Authenticator
from cuble.errors import CubleApiError, CubleApplianceNotFoundError, CubleTimeoutError
from cuble.models import (
    Appliance,
    ApplianceModel,
    ApplianceStatus,
    CloudAppliance,
    CloudAppliances,
    CloudModels,
    CloudNotices,
    CloudStatus,
    Features,
    Notice,
    Notices,
    Purchase,
)
from cuble.status import decode_status, describe_model

_API_URL = "https://app.wad.apws.panasonic.com/laundry/v5/"


class CubleClient:
    def __init__(self, *, http: httpx.AsyncClient, auth: Authenticator) -> None:
        self._http = http
        self._auth = auth
        # 機器の機種の仕様は変わらないので、取った仕様を機器ごとに保持する。
        self._models: dict[str, ApplianceModel] = {}

    async def appliances(self) -> list[Appliance]:
        """
        アカウントに登録した機器を返す。

        Raises:
            CubleAuthError: Auth0 が ID とパスワードを拒否したか、CAPTCHA を求めたとき。
            CubleLoginDeferredError: ログインが一時的な理由で失敗した後、次に試すまでの間。
            CubleTimeoutError: クラウドか Auth0 が期限までに応答しないとき。
            CubleApiError: クラウドがエラーを返したか、応答を解釈できないとき。

        """
        appliances = await self._cloud_appliances()
        try:
            return [_appliance(a) for a in appliances.devices]
        except ValueError as e:
            msg = f"cannot read the purchase date of the appliance: {e}"
            raise CubleApiError(msg) from e

    async def model(self, appliance_id: str) -> ApplianceModel:
        """
        機器の機種の仕様を返す。

        Raises:
            CubleApplianceNotFoundError: アカウントにその機器が無いとき。
            CubleAuthError: Auth0 が ID とパスワードを拒否したか、CAPTCHA を求めたとき。
            CubleLoginDeferredError: ログインが一時的な理由で失敗した後、次に試すまでの間。
            CubleTimeoutError: クラウドか Auth0 が期限までに応答しないとき。
            CubleApiError: クラウドがエラーを返したか、応答を解釈できないとき。

        """
        appliance = await self._cloud_appliance(appliance_id)
        if appliance_id not in self._models:
            models = await self._get(
                "device/info",
                response_type=CloudModels,
                params={
                    "product_number": appliance.product_code,
                    "com_id": appliance.com_id,
                },
            )
            if len(models.devices) != 1:
                msg = f"device/info returned {len(models.devices)} models for {appliance.product_code}"
                raise CubleApiError(msg)
            self._models[appliance_id] = describe_model(models.devices[0])
        return self._models[appliance_id]

    async def status(self, appliance_id: str) -> ApplianceStatus:
        """
        機器の今の状態を返す。

        Raises:
            CubleApplianceNotFoundError: アカウントにその機器が無いとき。
            CubleAuthError: Auth0 が ID とパスワードを拒否したか、CAPTCHA を求めたとき。
            CubleLoginDeferredError: ログインが一時的な理由で失敗した後、次に試すまでの間。
            CubleTimeoutError: クラウドか Auth0 が期限までに応答しないとき。
            CubleApiError: クラウドがエラーを返したか、応答を解釈できないとき。

        """
        # 状態は繰り返し読まれるので、機種の仕様を取った後の機器は、機器の一覧で登録を確かめ直さずに 1 回の要求で読む。
        # そのため、登録を外した後の機器には CubleApplianceNotFoundError ではなく CubleApiError を送出する。
        model = self._models.get(appliance_id)
        if model is None:
            model = await self.model(appliance_id)
        status = await self._get(
            "device/status",
            response_type=CloudStatus,
            headers={"X-ApplianceId": appliance_id},
        )
        try:
            return decode_status(properties=status.status, model=model)
        except ValueError as e:
            msg = f"cannot decode the status of the appliance: {e}"
            raise CubleApiError(msg) from e

    async def notices(self, appliance_id: str, *, offset: int, limit: int) -> Notices:
        """
        機器に届いたお知らせを返す。

        Raises:
            CubleApplianceNotFoundError: アカウントにその機器が無いとき。
            CubleAuthError: Auth0 が ID とパスワードを拒否したか、CAPTCHA を求めたとき。
            CubleLoginDeferredError: ログインが一時的な理由で失敗した後、次に試すまでの間。
            CubleTimeoutError: クラウドか Auth0 が期限までに応答しないとき。
            CubleApiError: クラウドがエラーを返したか、応答を解釈できないとき。

        """
        # クラウドは、登録していない機器の ID に、ほかの入力の誤りと区別できない 400 を返すので、先に機器があるかを確かめる。
        await self._cloud_appliance(appliance_id)
        notices = await self._get(
            "notices",
            response_type=CloudNotices,
            params={"from_index": offset, "limit": limit},
            headers={"X-ApplianceId": appliance_id},
        )
        return Notices(
            notices=[
                Notice(
                    id=n.id,
                    title=n.title,
                    summary=n.description,
                    type=n.type,
                    content_html=n.content,
                    link_url=_link_url(n.payload),
                    read=n.read_state,
                    published_at=n.timestamp,
                )
                for n in notices.notices
            ],
            total=notices.pagination_info.total,
        )

    async def _cloud_appliances(self) -> CloudAppliances:
        return await self._get("user/devices", response_type=CloudAppliances)

    async def _cloud_appliance(self, appliance_id: str) -> CloudAppliance:
        for appliance in (await self._cloud_appliances()).devices:
            if appliance.appliance_id == appliance_id:
                return appliance
        raise CubleApplianceNotFoundError(appliance_id)

    async def _get[T: BaseModel](
        self,
        path: str,
        *,
        response_type: type[T],
        params: dict[str, str | int] | None = None,
        headers: dict[str, str] | None = None,
    ) -> T:
        token = await self._auth.access_token()
        response = await self._send(path, token=token, params=params, headers=headers)
        # クラウドは使えない access token を 401 で拒否する。期限の前に使えなくなった token を期限まで
        # 使い続けないよう、取り直して 1 回だけ送り直す。
        if response.status_code == httpx.codes.UNAUTHORIZED:
            self._auth.discard(token)
            token = await self._auth.access_token()
            response = await self._send(
                path, token=token, params=params, headers=headers
            )
        if response.is_error:
            msg = f"GET {path} returned HTTP {response.status_code}: {response.text}"
            raise CubleApiError(msg)
        try:
            return response_type.model_validate_json(response.content)
        except ValidationError as e:
            msg = f"GET {path} returned an unexpected body: {e}"
            raise CubleApiError(msg) from e

    async def _send(
        self,
        path: str,
        *,
        token: str,
        params: dict[str, str | int] | None,
        headers: dict[str, str] | None,
    ) -> httpx.Response:
        # X-Timestamp が無いと、クラウドは 400 を返す。
        request_headers = {
            "Authorization": f"Bearer {token}",
            "X-Timestamp": datetime.now(UTC).strftime("%Y%m%d%H%M%S%z"),
            **(headers or {}),
        }
        try:
            async with asyncio.timeout(REQUEST_TIMEOUT_SECONDS):
                return await self._http.get(
                    _API_URL + path, params=params, headers=request_headers
                )
        except (httpx.TimeoutException, TimeoutError) as e:
            msg = f"GET {path} timed out"
            raise CubleTimeoutError(msg) from e
        except httpx.HTTPError as e:
            msg = f"GET {path} failed: {e!r}"
            raise CubleApiError(msg) from e


def _appliance(appliance: CloudAppliance) -> Appliance:
    purchase = appliance.purchase_info
    setting = appliance.laundry_setting
    return Appliance(
        appliance_id=appliance.appliance_id,
        nickname=appliance.nickname,
        product_number=appliance.product_code,
        model_number=appliance.com_id,
        image_url=appliance.icon_info.base_url,
        purchase=Purchase(
            purchased_on=datetime.strptime(purchase.purchase_date, "%Y%m%d%z").date()
            if purchase.purchase_date
            else None,
            shop_category=purchase.shop_category_name,
            shop_area=purchase.shop_area_name,
            shop_name=purchase.shop_name,
            memo=purchase.memo,
        ),
        features=Features(
            laundry_type=setting.laundry_type,
            drying=setting.drying_supported,
            drytime_prediction=setting.drytime_prediction_supported,
            customer_course=setting.customer_course_setting_supported,
            cloud_reservation=setting.cloud_reservation_supported,
        ),
    )


def _link_url(payload: dict[str, object] | None) -> str | None:
    url = (payload or {}).get("url_link")
    return url if isinstance(url, str) and url else None
