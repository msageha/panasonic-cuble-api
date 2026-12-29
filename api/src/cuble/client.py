"""
Panasonic のクラウド (公式アプリ「スマホで洗濯」の API) を通して、洗濯機の情報を読み、運転を始め、設定を変えるクライアント。

洗濯機は LAN に API を開いておらず、クラウドとだけ通信するので、状態の読み取りも運転の操作も設定の変更もクラウドを経由する。
"""

import asyncio
import logging
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import overload
from urllib.parse import quote

import httpx
from pydantic import BaseModel, ValidationError

from cuble import epc
from cuble.auth import REQUEST_TIMEOUT_SECONDS, Authenticator
from cuble.courses import (
    MY_HOME_ORIGINAL,
    describe_courses,
    encode_cancel_reservation,
    encode_reschedule,
    encode_start,
    encode_start_now,
)
from cuble.errors import (
    CubleApiError,
    CubleApplianceNotFoundError,
    CubleError,
    CubleMyHomeCourseNotFoundError,
    CubleSettingError,
    CubleTimeoutError,
)
from cuble.models import (
    Appliance,
    ApplianceModel,
    ApplianceStatus,
    CancelReservationOperation,
    CloudAppliance,
    CloudAppliances,
    CloudCommandInfos,
    CloudControlResult,
    CloudControlResults,
    CloudCourseInfo,
    CloudCustomerCourse,
    CloudCustomerCourses,
    CloudCustomView,
    CloudModels,
    CloudNotices,
    CloudReadProperty,
    CloudStatus,
    CloudSupplies,
    Courses,
    Features,
    MyHomeCourseInput,
    MyHomeCourses,
    MyHomeOptions,
    Notice,
    Notices,
    Operation,
    Purchase,
    RescheduleOperation,
    StartNowOperation,
    StartOperation,
    SupplyBrands,
    SupplySettings,
)
from cuble.my_home import (
    describe_my_home_course,
    describe_my_home_options,
    encode_my_home_settings,
)
from cuble.status import decode_status, describe_model
from cuble.supplies import describe_supply_brands, encode_supply_settings

_logger = logging.getLogger(__name__)

_API_URL = "https://app.wad.apws.panasonic.com/laundry/v5/"
# device/control の cmd_type。
_WRITE = "02"
_READ = "03"
# 状態を返すときに、銘柄の一覧を待つ秒数の上限。一覧が応答しなくても、状態を返すのをこれより遅らせない。
_SUPPLY_CATALOG_DEADLINE_SECONDS = 5.0
# わが家流コースの登録の api_type と、検査に使う画面の定義の view_id (公式アプリと同じ値)。
_REGISTER = 1
_UPDATE = 2
_DELETE = 3
_REGISTER_VIEW = "11300"
_EDIT_VIEW = "11310"


class CubleClient:
    def __init__(self, *, http: httpx.AsyncClient, auth: Authenticator) -> None:
        self._http = http
        self._auth = auth
        # 機器の機種の仕様とコースの情報は変わらないので、取ったものを機器ごとに保持する。
        self._models: dict[str, ApplianceModel] = {}
        self._courses: dict[str, list[CloudCourseInfo]] = {}
        # 状態の銘柄を商品名にする一覧。めったに変わらないので、最後に読んだものを使い、一覧を読むたびに入れ替える。
        self._supplies: CloudSupplies | None = None

    async def appliances(self) -> list[Appliance]:
        """
        アカウントに登録した機器を返す。

        Raises:
            CubleAuthError: Auth0 が ID とパスワードを拒否したか、CAPTCHA を求めたとき。
            CubleAuthDeferredError: ログインか token の更新が一時的な理由で失敗した後、次に試すまでの間。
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
            CubleAuthDeferredError: ログインか token の更新が一時的な理由で失敗した後、次に試すまでの間。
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

    async def status(self, appliance_id: str, *, live: bool = False) -> ApplianceStatus:
        """
        機器の今の状態を返す。

        銘柄の一覧を読めないときは、銘柄を商品名にせず、機器の表示のまま返す。

        Args:
            appliance_id: 機器の ID。
            live: クラウドが持つ状態ではなく、クラウドを通して機器から直接読む。

        Raises:
            CubleApplianceNotFoundError: アカウントにその機器が無いとき。
            CubleAuthError: Auth0 が ID とパスワードを拒否したか、CAPTCHA を求めたとき。
            CubleAuthDeferredError: ログインか token の更新が一時的な理由で失敗した後、次に試すまでの間。
            CubleTimeoutError: クラウドか Auth0 が期限までに応答しないとき。
            CubleApiError: クラウドがエラーを返したか、応答を解釈できないか、機器から直接読めないとき。

        """
        # 状態は繰り返し読まれるので、機種の仕様を取った後の機器は、機器の一覧で登録を確かめ直さずに 1 回の要求で読む。
        # そのため、登録を外した後の機器には CubleApplianceNotFoundError ではなく CubleApiError を送出する。
        model = self._models.get(appliance_id)
        if model is None:
            model = await self.model(appliance_id)
        # 一覧を待つ時間を状態の読み取りに足すと、route の期限を超えて、読めた状態を返せないことがあるので、並べて読む。
        properties, brands = await asyncio.gather(
            self._live_properties(appliance_id, model=model)
            if live
            else self._cloud_properties(appliance_id),
            self._supply_catalog(),
        )
        return decode_status(properties=properties, model=model, brands=brands)

    async def notices(self, appliance_id: str, *, offset: int, limit: int) -> Notices:
        """
        機器に届いたお知らせを返す。

        Raises:
            CubleApplianceNotFoundError: アカウントにその機器が無いとき。
            CubleAuthError: Auth0 が ID とパスワードを拒否したか、CAPTCHA を求めたとき。
            CubleAuthDeferredError: ログインか token の更新が一時的な理由で失敗した後、次に試すまでの間。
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

    async def mark_notice_read(self, appliance_id: str, *, notice_id: str) -> None:
        """
        お知らせを既読にする。

        Raises:
            CubleApplianceNotFoundError: アカウントにその機器が無いとき。
            CubleSettingError: お知らせの ID が `.`・`..` のとき。
            CubleAuthError: Auth0 が ID とパスワードを拒否したか、CAPTCHA を求めたとき。
            CubleAuthDeferredError: ログインか token の更新が一時的な理由で失敗した後、次に試すまでの間。
            CubleTimeoutError: クラウドか Auth0 が期限までに応答しないとき。
            CubleApiError: クラウドがエラーを返したか、そのお知らせが無いとき。

        """
        # ID はクラウドの URL のパスに入れるので、1 つの segment にし、URL の正規化で上の階層を指さないようにする。
        if notice_id in {".", ".."}:
            msg = f"invalid notice id {notice_id!r}"
            raise CubleSettingError(msg)
        await self._cloud_appliance(appliance_id)
        request = self._http.build_request(
            "POST",
            _API_URL + "notices/" + quote(notice_id, safe=""),
            headers={"X-ApplianceId": appliance_id},
            json={"read_state": True},
        )
        await self._call(request, response_type=None)

    async def courses(self, appliance_id: str) -> Courses:
        """
        機種のコースを返す。

        Raises:
            CubleApplianceNotFoundError: アカウントにその機器が無いとき。
            CubleAuthError: Auth0 が ID とパスワードを拒否したか、CAPTCHA を求めたとき。
            CubleAuthDeferredError: ログインか token の更新が一時的な理由で失敗した後、次に試すまでの間。
            CubleTimeoutError: クラウドか Auth0 が期限までに応答しないとき。
            CubleApiError: クラウドがエラーを返したか、応答を解釈できないとき。

        """
        model = await self.model(appliance_id)
        infos = await self._course_infos(appliance_id, model=model)
        return describe_courses(model, infos=infos)

    async def operate(self, appliance_id: str, *, operation: Operation) -> None:
        """
        運転を始める・予約する・予約した運転をすぐ始める・予約を取り消す・予約の終了時刻を変える。

        Raises:
            CubleApplianceNotFoundError: アカウントにその機器が無いとき。
            CubleMyHomeCourseNotFoundError: 指定したわが家流コースが登録されていないとき。
            CubleStateError: 機器の今の状態がその操作を受け付けないとき。
            CubleSettingError: コース・わが家流の設定・終了時刻が受け付けられないか、機種がその property を書けないとき。
            CubleAuthError: Auth0 が ID とパスワードを拒否したか、CAPTCHA を求めたとき。
            CubleAuthDeferredError: ログインか token の更新が一時的な理由で失敗した後、次に試すまでの間。
            CubleTimeoutError: クラウドか Auth0 が期限までに応答しないとき。機器に操作が届いたかは分からない。
            CubleApiError: クラウドがエラーを返したか、応答を解釈できないか、機器が操作を受け付けなかったとき。

        """
        model = await self.model(appliance_id)
        # 運転の操作の判定は銘柄を使わないので、銘柄の一覧を読まずに解読する (一覧を読めないときも操作できるように)。
        status = decode_status(
            properties=await self._cloud_properties(appliance_id),
            model=model,
            brands=CloudSupplies(detergent=[], softener=[]),
        )
        match operation:
            case StartOperation():
                course = await self._course_info(
                    appliance_id, model=model, code=operation.course_code
                )
                my_home = await self._my_home_commands(
                    appliance_id, model=model, operation=operation, course=course
                )
                commands = encode_start(
                    operation,
                    status=status,
                    course=course,
                    my_home=my_home,
                    now=datetime.now(UTC),
                )
            case StartNowOperation():
                commands = encode_start_now(status)
            case CancelReservationOperation():
                commands = encode_cancel_reservation(status)
            case RescheduleOperation():
                commands = encode_reschedule(
                    operation.finish_at,
                    status=status,
                    courses=await self._course_infos(appliance_id, model=model),
                    now=datetime.now(UTC),
                )
        model.check_writable(commands)
        await self._control(
            appliance_id, model=model, cmd_type=_WRITE, commands=commands
        )

    async def my_home_options(
        self, appliance_id: str, *, course_code: str
    ) -> MyHomeOptions:
        """
        わが家流のコースで、運転の細かい設定に選べる項目と値を返す。

        Raises:
            CubleApplianceNotFoundError: アカウントにその機器が無いとき。
            CubleSettingError: コースが機種に無いか、わが家流のコースでないとき。
            CubleAuthError: Auth0 が ID とパスワードを拒否したか、CAPTCHA を求めたとき。
            CubleAuthDeferredError: ログインか token の更新が一時的な理由で失敗した後、次に試すまでの間。
            CubleTimeoutError: クラウドか Auth0 が期限までに応答しないとき。
            CubleApiError: クラウドがエラーを返したか、応答を解釈できないとき。

        """
        model = await self.model(appliance_id)
        course = await self._my_home_course_info(
            appliance_id, model=model, code=course_code
        )
        view = await self._custom_view(model, course=course, view_id=_REGISTER_VIEW)
        return describe_my_home_options(view)

    async def my_home_courses(
        self, appliance_id: str, *, course_code: str
    ) -> MyHomeCourses:
        """
        わが家流のコースに登録したわが家流コースを返す。

        Raises:
            CubleApplianceNotFoundError: アカウントにその機器が無いとき。
            CubleSettingError: コースが機種に無いか、わが家流のコースでないとき。
            CubleAuthError: Auth0 が ID とパスワードを拒否したか、CAPTCHA を求めたとき。
            CubleAuthDeferredError: ログインか token の更新が一時的な理由で失敗した後、次に試すまでの間。
            CubleTimeoutError: クラウドか Auth0 が期限までに応答しないとき。
            CubleApiError: クラウドがエラーを返したか、応答を解釈できないとき。

        """
        model = await self.model(appliance_id)
        course = await self._my_home_course_info(
            appliance_id, model=model, code=course_code
        )
        options = describe_my_home_options(
            await self._custom_view(model, course=course, view_id=_EDIT_VIEW)
        )
        return MyHomeCourses(
            courses=[
                describe_my_home_course(c, options=options)
                for c in await self._customer_courses(appliance_id, course=course)
            ]
        )

    async def create_my_home_course(
        self, appliance_id: str, *, course_code: str, course: MyHomeCourseInput
    ) -> None:
        """
        わが家流コースを登録する。

        Raises:
            CubleApplianceNotFoundError: アカウントにその機器が無いとき。
            CubleSettingError: コースが機種に無いか、わが家流のコースでないか、設定が受け付けられないとき。
            CubleAuthError: Auth0 が ID とパスワードを拒否したか、CAPTCHA を求めたとき。
            CubleAuthDeferredError: ログインか token の更新が一時的な理由で失敗した後、次に試すまでの間。
            CubleTimeoutError: クラウドか Auth0 が期限までに応答しないとき。登録されたかは分からない。
            CubleApiError: クラウドがエラーを返したか、応答を解釈できないとき。

        """
        model = await self.model(appliance_id)
        info = await self._my_home_course_info(
            appliance_id, model=model, code=course_code
        )
        view = await self._custom_view(model, course=info, view_id=_REGISTER_VIEW)
        await self._post_customer_course(
            appliance_id,
            course=info,
            api_type=_REGISTER,
            view_id=_REGISTER_VIEW,
            body={
                "name": course.name,
                "cmds": _cmds(encode_my_home_settings(view, settings=course.settings)),
            },
        )

    async def update_my_home_course(
        self,
        appliance_id: str,
        *,
        course_code: str,
        course_id: str,
        course: MyHomeCourseInput,
    ) -> None:
        """
        わが家流コースの名前と設定を変える。

        Raises:
            CubleApplianceNotFoundError: アカウントにその機器が無いとき。
            CubleMyHomeCourseNotFoundError: そのわが家流コースが登録されていないとき。
            CubleSettingError: コースが機種に無いか、わが家流のコースでないか、設定が受け付けられないとき。
            CubleAuthError: Auth0 が ID とパスワードを拒否したか、CAPTCHA を求めたとき。
            CubleAuthDeferredError: ログインか token の更新が一時的な理由で失敗した後、次に試すまでの間。
            CubleTimeoutError: クラウドか Auth0 が期限までに応答しないとき。変わったかは分からない。
            CubleApiError: クラウドがエラーを返したか、応答を解釈できないとき。

        """
        model = await self.model(appliance_id)
        info = await self._my_home_course_info(
            appliance_id, model=model, code=course_code
        )
        existing = await self._customer_course(
            appliance_id, course=info, course_id=course_id
        )
        view = await self._custom_view(model, course=info, view_id=_EDIT_VIEW)
        await self._post_customer_course(
            appliance_id,
            course=info,
            api_type=_UPDATE,
            view_id=_EDIT_VIEW,
            body={
                "id": existing.id,
                "name": course.name,
                "cmds": _cmds(encode_my_home_settings(view, settings=course.settings)),
            },
        )

    async def delete_my_home_course(
        self, appliance_id: str, *, course_code: str, course_id: str
    ) -> None:
        """
        わが家流コースを削除する。

        Raises:
            CubleApplianceNotFoundError: アカウントにその機器が無いとき。
            CubleMyHomeCourseNotFoundError: そのわが家流コースが登録されていないとき。
            CubleSettingError: コースが機種に無いか、わが家流のコースでないとき。
            CubleAuthError: Auth0 が ID とパスワードを拒否したか、CAPTCHA を求めたとき。
            CubleAuthDeferredError: ログインか token の更新が一時的な理由で失敗した後、次に試すまでの間。
            CubleTimeoutError: クラウドか Auth0 が期限までに応答しないとき。削除されたかは分からない。
            CubleApiError: クラウドがエラーを返したか、応答を解釈できないとき。

        """
        model = await self.model(appliance_id)
        info = await self._my_home_course_info(
            appliance_id, model=model, code=course_code
        )
        existing = await self._customer_course(
            appliance_id, course=info, course_id=course_id
        )
        # 公式アプリと同じく、削除するコースの ID だけでなく名前と設定も送る。
        await self._post_customer_course(
            appliance_id,
            course=info,
            api_type=_DELETE,
            view_id=_EDIT_VIEW,
            body={
                "id": existing.id,
                "name": existing.name,
                "cmds": _cmds(existing.command_values()),
            },
        )

    async def supply_brands(self) -> SupplyBrands:
        """
        洗剤・柔軟剤の自動投入に設定できる銘柄を返す。

        Raises:
            CubleAuthError: Auth0 が ID とパスワードを拒否したか、CAPTCHA を求めたとき。
            CubleAuthDeferredError: ログインか token の更新が一時的な理由で失敗した後、次に試すまでの間。
            CubleTimeoutError: クラウドか Auth0 が期限までに応答しないとき。
            CubleApiError: クラウドがエラーを返したか、応答を解釈できないとき。

        """
        return describe_supply_brands(await self._cloud_supplies())

    async def update_supply_settings(
        self, appliance_id: str, *, settings: SupplySettings
    ) -> None:
        """
        洗剤・柔軟剤の自動投入の設定を変える。

        Raises:
            CubleApplianceNotFoundError: アカウントにその機器が無いとき。
            CubleSettingError: 銘柄が一覧に無いか、量を指定できない銘柄に量を指定したか、機種がその設定を書けないとき。
            CubleAuthError: Auth0 が ID とパスワードを拒否したか、CAPTCHA を求めたとき。
            CubleAuthDeferredError: ログインか token の更新が一時的な理由で失敗した後、次に試すまでの間。
            CubleTimeoutError: クラウドか Auth0 が期限までに応答しないとき。機器に設定が届いたかは分からない。
            CubleApiError: クラウドがエラーを返したか、応答を解釈できないか、機器が設定を受け付けなかったとき。

        """
        model = await self.model(appliance_id)
        brands = await self._cloud_supplies()
        commands = encode_supply_settings(
            settings,
            brands=brands,
            model=model,
            status=decode_status(
                properties=await self._cloud_properties(appliance_id),
                model=model,
                brands=brands,
            ),
        )
        await self._control(
            appliance_id, model=model, cmd_type=_WRITE, commands=commands
        )

    async def _control(
        self,
        appliance_id: str,
        *,
        model: ApplianceModel,
        cmd_type: str,
        commands: Mapping[str, str | None],
    ) -> CloudControlResult:
        """
        device/control で機器の property を書くか読む。読むときは値を None にする。

        Raises:
            CubleApiError: 機器が要求を受け付けなかったとき。

        """
        request = self._http.build_request(
            "POST",
            _API_URL + "device/control",
            json={
                "requests": [
                    {
                        "appliance_id": appliance_id,
                        "seq_no": 1,
                        "protocol": model.protocol,
                        "cmd_type": cmd_type,
                        "cmds": [
                            {
                                "id": id_,
                                "params": [] if value is None else [{"value": value}],
                            }
                            for id_, value in commands.items()
                        ],
                    }
                ]
            },
        )
        result = (await self._call(request, response_type=CloudControlResults)).results[
            0
        ]
        if not result.cmd_result:
            msg = f"the appliance did not accept the request (status {result.status_code})"
            raise CubleApiError(msg)
        return result

    async def _cloud_properties(self, appliance_id: str) -> list[CloudReadProperty]:
        status = await self._get(
            "device/status",
            response_type=CloudStatus,
            headers={"X-ApplianceId": appliance_id},
        )
        return status.status

    async def _live_properties(
        self, appliance_id: str, *, model: ApplianceModel
    ) -> list[CloudReadProperty]:
        result = await self._control(
            appliance_id,
            model=model,
            cmd_type=_READ,
            commands={spec.id: None for spec in model.properties if spec.readable},
        )
        return result.cmds

    async def _course_infos(
        self, appliance_id: str, *, model: ApplianceModel
    ) -> list[CloudCourseInfo]:
        if appliance_id not in self._courses:
            codes = [
                option.value
                for spec in model.properties
                if spec.id == epc.COURSE
                for option in spec.options
            ]
            # laundry/command は状態を変えず、問い合わせた値ごとのコースの情報を返す。
            request = self._http.build_request(
                "POST",
                _API_URL + "laundry/command",
                json={
                    "product_number": model.product_number,
                    "com_id": model.model_number,
                    "cmds": [
                        {
                            "id": epc.COURSE,
                            "params": [{"value": code} for code in codes],
                        }
                    ],
                },
            )
            infos = await self._call(request, response_type=CloudCommandInfos)
            self._courses[appliance_id] = [
                param
                for info in infos.cmd_infos
                if info.id == epc.COURSE
                for param in info.params
            ]
        return self._courses[appliance_id]

    async def _course_info(
        self, appliance_id: str, *, model: ApplianceModel, code: str
    ) -> CloudCourseInfo:
        for info in await self._course_infos(appliance_id, model=model):
            if info.value == code.upper():
                return info
        msg = f"course {code} is not a course of the appliance model"
        raise CubleSettingError(msg)

    async def _my_home_course_info(
        self, appliance_id: str, *, model: ApplianceModel, code: str
    ) -> CloudCourseInfo:
        info = await self._course_info(appliance_id, model=model, code=code)
        if not info.related_cmd_id:
            msg = f"course {code} is not a my-home course"
            raise CubleSettingError(msg)
        return info

    async def _my_home_commands(
        self,
        appliance_id: str,
        *,
        model: ApplianceModel,
        operation: StartOperation,
        course: CloudCourseInfo,
    ) -> dict[str, str] | None:
        specified = (
            operation.my_home_course_id is not None
            or operation.my_home_settings is not None
        )
        if not course.related_cmd_id:
            if specified:
                msg = f"course {course.value} does not take my-home settings"
                raise CubleSettingError(msg)
            return None
        if operation.my_home_course_id is not None:
            existing = await self._customer_course(
                appliance_id, course=course, course_id=operation.my_home_course_id
            )
            return existing.command_values()
        if operation.my_home_settings is not None:
            view = await self._custom_view(model, course=course, view_id=_REGISTER_VIEW)
            return encode_my_home_settings(view, settings=operation.my_home_settings)
        return None

    async def _custom_view(
        self, model: ApplianceModel, *, course: CloudCourseInfo, view_id: str
    ) -> CloudCustomView:
        return await self._get(
            "custom/view",
            response_type=CloudCustomView,
            params={
                "wash_dry_course_code": course.wash_dry_course_code,
                "com_id": model.model_number,
                "view_id": view_id,
                "command_param_value": course.value,
            },
        )

    async def _customer_courses(
        self, appliance_id: str, *, course: CloudCourseInfo
    ) -> list[CloudCustomerCourse]:
        courses = await self._get(
            "customer/course",
            response_type=CloudCustomerCourses,
            params={
                "wash_dry_course_code": course.wash_dry_course_code,
                "base_course": course.value + MY_HOME_ORIGINAL,
            },
            headers={"X-ApplianceId": appliance_id},
        )
        return courses.courses

    async def _customer_course(
        self, appliance_id: str, *, course: CloudCourseInfo, course_id: str
    ) -> CloudCustomerCourse:
        for existing in await self._customer_courses(appliance_id, course=course):
            if str(existing.id) == course_id:
                return existing
        raise CubleMyHomeCourseNotFoundError(course_id)

    async def _post_customer_course(
        self,
        appliance_id: str,
        *,
        course: CloudCourseInfo,
        api_type: int,
        view_id: str,
        body: dict[str, object],
    ) -> None:
        request = self._http.build_request(
            "POST",
            _API_URL + "customer/course",
            json={
                "wash_dry_course_code": course.wash_dry_course_code,
                "appliance_id": appliance_id,
                "api_type": api_type,
                "view_id": view_id,
                "base_course": course.value + MY_HOME_ORIGINAL,
                "courses": [body],
            },
        )
        await self._call(request, response_type=None)

    async def _cloud_supplies(self) -> CloudSupplies:
        self._supplies = await self._get(
            "service/supplies", response_type=CloudSupplies
        )
        return self._supplies

    async def _supply_catalog(self) -> CloudSupplies:
        """状態の銘柄を商品名にする一覧。銘柄の表示にしか使わないので、読めなければ、失敗させずに空の一覧を返す。"""
        if self._supplies is not None:
            return self._supplies
        try:
            async with asyncio.timeout(_SUPPLY_CATALOG_DEADLINE_SECONDS):
                return await self._cloud_supplies()
        except (CubleError, TimeoutError) as e:
            _logger.warning(
                "cannot read the supply brands; returning the brands as the appliance shows them: %r",
                e,
            )
            return CloudSupplies(detergent=[], softener=[])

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
        request = self._http.build_request(
            "GET", _API_URL + path, params=params, headers=headers
        )
        return await self._call(request, response_type=response_type)

    @overload
    async def _call[T: BaseModel](
        self, request: httpx.Request, *, response_type: type[T]
    ) -> T: ...

    @overload
    async def _call(self, request: httpx.Request, *, response_type: None) -> None: ...

    async def _call[T: BaseModel](
        self, request: httpx.Request, *, response_type: type[T] | None
    ) -> T | None:
        target = f"{request.method} {request.url.path}"
        token = await self._auth.access_token()
        response = await self._send(request, token=token)
        # クラウドは使えない access token を 401 で拒否する。期限の前に使えなくなった token を期限まで
        # 使い続けないよう、取り直して 1 回だけ送り直す。401 の要求は処理されていないので、POST も送り直せる。
        if response.status_code == httpx.codes.UNAUTHORIZED and self._auth.discard(
            token
        ):
            token = await self._auth.access_token()
            response = await self._send(request, token=token)
            if response.status_code == httpx.codes.UNAUTHORIZED:
                _logger.warning("the cloud rejected a newly obtained access token")
        if response.is_error:
            msg = f"{target} returned HTTP {response.status_code}: {response.text}"
            raise CubleApiError(msg)
        if response_type is None:
            return None
        try:
            return response_type.model_validate_json(response.content)
        except ValidationError as e:
            msg = f"{target} returned an unexpected body: {e}"
            raise CubleApiError(msg) from e

    async def _send(self, request: httpx.Request, *, token: str) -> httpx.Response:
        # httpx の既定の timeout (受信の間隔ごとに 5 秒) は、機器の応答を待つ device/control で先に切れるので、
        # 要求の全体の期限と同じにする。
        request.extensions["timeout"] = httpx.Timeout(REQUEST_TIMEOUT_SECONDS).as_dict()
        request.headers["Authorization"] = f"Bearer {token}"
        # X-Timestamp が無いと、クラウドは 400 を返す。
        request.headers["X-Timestamp"] = datetime.now(UTC).strftime("%Y%m%d%H%M%S%z")
        try:
            async with asyncio.timeout(REQUEST_TIMEOUT_SECONDS):
                return await self._http.send(request)
        except (httpx.TimeoutException, TimeoutError) as e:
            msg = f"{request.method} {request.url.path} timed out"
            raise CubleTimeoutError(msg) from e
        except httpx.HTTPError as e:
            msg = f"{request.method} {request.url.path} failed: {e!r}"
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


def _cmds(values: dict[str, str]) -> list[dict[str, object]]:
    return [{"id": id_, "params": [{"value": value}]} for id_, value in values.items()]
