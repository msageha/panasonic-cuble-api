"""Panasonic のクラウドとの間でやりとりするデータと、それを解読した結果。"""

import re
from collections.abc import Iterable
from datetime import date, datetime
from enum import StrEnum
from typing import Annotated, Literal, Self

from pydantic import (
    AwareDatetime,
    BaseModel,
    Field,
    StringConstraints,
    model_validator,
)

from cuble.errors import CubleSettingError


class Tokens(BaseModel):
    """ログインか refresh で得た token。"""

    access_token: str = Field(description="クラウドの API に送る access token")
    refresh_token: str | None = Field(
        description="access token を取り直すための refresh token。Auth0 に拒否された後は null"
    )
    obtained_at: float = Field(description="token を得た時刻 (time.monotonic の秒)")
    expires_at: AwareDatetime = Field(description="access token の失効時刻")


class TokenResponse(BaseModel):
    """Auth0 の token endpoint の応答。"""

    access_token: str = Field(min_length=1, description="access token")
    expires_in: int = Field(gt=0, description="access token の有効期間 (秒)")
    refresh_token: str | None = Field(
        min_length=1,
        default=None,
        description="新しい refresh token。refresh の応答は、Auth0 が rotation しないときは含まない",
    )


# --- クラウドの API の応答 ---

# property の番号 (EPC) と値の 16 進の文字列。クラウドの表記の大小によらず照合できるよう、大文字にそろえる。
type Epc = Annotated[str, StringConstraints(to_upper=True, pattern=r"^[0-9A-Fa-f]{4}$")]
# 値は、機種の仕様では意味の決まっていない property の項目で空になる。
type Hex = Annotated[
    str, StringConstraints(to_upper=True, pattern=r"^([0-9A-Fa-f]{2})*$")
]
# 機器に書く値。空の値は書けないので、Hex と違い 1 byte 以上にする。
type WritableHex = Annotated[
    str, StringConstraints(to_upper=True, pattern=r"^([0-9A-Fa-f]{2})+$")
]
# 要求で指定する ID。制約の無い str は、pydantic が孤立した surrogate (`"\ud800"` 等) を含む値も通し、
# それを写したエラーの応答を UTF-8 で書けないので、長さの制約を付けて検証で拒ませる。
type RequestedId = Annotated[str, StringConstraints(min_length=1)]


class CloudIconInfo(BaseModel):
    base_url: str = Field(description="機器の画像の URL")


class CloudPurchaseInfo(BaseModel):
    purchase_date: str = Field(description="購入日 (yyyyMMdd+hhmm)。未登録なら空")
    shop_category_name: str = Field(description="購入店の種類")
    shop_area_name: str = Field(description="購入店の地域")
    shop_name: str = Field(description="購入店の名前")
    memo: str = Field(description="メモ")


class CloudLaundrySetting(BaseModel):
    laundry_type: str = Field(description="洗濯機の種類 (DRUM 等)")
    drying_supported: bool = Field(description="乾燥機能がある")
    drytime_prediction_supported: bool = Field(description="乾燥時間の予測に対応する")
    customer_course_setting_supported: bool = Field(
        description="お好みコースの登録に対応する"
    )
    cloud_reservation_supported: bool = Field(
        description="クラウドからの予約に対応する"
    )


class CloudAppliance(BaseModel):
    appliance_id: str = Field(description="クラウドが機器に付けた ID")
    product_code: str = Field(description="品番 (NA-VG1500L-S 等)")
    com_id: str = Field(description="機種 (NA-VG1500 等)")
    nickname: str = Field(description="アプリで付けた名前")
    purchase_info: CloudPurchaseInfo = Field(description="購入情報")
    icon_info: CloudIconInfo = Field(description="機器の画像")
    laundry_setting: CloudLaundrySetting = Field(description="機種の機能")


class CloudAppliances(BaseModel):
    devices: list[CloudAppliance] = Field(description="アカウントに登録した機器")


class CloudParam(BaseModel):
    value: Hex = Field(description="property の値 (16 進の文字列)")
    name: str = Field(default="", description="値の意味。機種の仕様にだけ付く")


class CloudProperty(BaseModel):
    id: Epc = Field(description="ECHONET Lite の property の番号 (EPC、16 進 4 桁)")
    name: str = Field(default="", description="property の名前。機種の仕様にだけ付く")
    params: list[CloudParam] = Field(description="値。機種の仕様では取りうる値の一覧")


class CloudReading(BaseModel):
    # 機器の値はクラウドがそのまま渡すので、形式の違う値や値の無い property が 1 つあっても、ほかの property を読めるよう受け取る。
    value: Annotated[str, StringConstraints(to_upper=True)] | None = Field(
        default=None, description="機器が返した値 (16 進の文字列)"
    )


class CloudReadProperty(BaseModel):
    id: Epc = Field(description="property の番号")
    params: list[CloudReading] | None = Field(
        default=None, description="機器が返した値。書き込みの応答では null"
    )


class CloudStatus(BaseModel):
    status: list[CloudReadProperty] = Field(description="機器が返した property の値")


class CloudSupportedCommands(BaseModel):
    protocol: str = Field(description="機器との通信の方式")
    get: list[Epc] = Field(description="読める property")
    set: list[Epc] = Field(description="書ける property")
    notify: list[Epc] = Field(description="変化を通知する property")
    cmds: list[CloudProperty] = Field(description="property の名前と取りうる値")


class CloudModel(BaseModel):
    product_number: str = Field(description="品番")
    com_id: str = Field(description="機種")
    default_name: str = Field(description="製品の種類の名前")
    release_year: int = Field(description="発売年")
    rinse_course_name: str = Field(description="すすぎの基準のコースの名前")
    supported_cmds: list[CloudSupportedCommands] = Field(
        min_length=1, description="通信の方式ごとの property の仕様"
    )


class CloudModels(BaseModel):
    devices: list[CloudModel] = Field(description="条件に合う機種")


class CloudSupply(BaseModel):
    id: str = Field(description="銘柄の ID")
    name: str = Field(description="銘柄の名前。改行 (CRLF) を含みうる")
    for_laundry_name: Annotated[
        str, StringConstraints(to_upper=True, pattern=r"^[0-9A-Fa-f]{64}$")
    ] = Field(
        description="機器に書く銘柄の値 (UTF-16BE を 32 byte に NUL で埋めたもの)"
    )
    input_amount: int = Field(ge=0, le=0xFF, description="1 回の投入量 (ml)")
    recommended_rinse_times: int | None = Field(
        default=None, description="推奨のすすぎの回数。洗剤にだけ付く"
    )

    def display_name(self) -> str:
        """商品名を 1 行にする (公式アプリの表示のための改行を含むので)。"""
        return " ".join(self.name.split())


class CloudSupplies(BaseModel):
    detergent: list[CloudSupply] = Field(description="洗剤の銘柄")
    softener: list[CloudSupply] = Field(description="柔軟剤の銘柄")


class CloudControlResult(BaseModel):
    cmd_result: bool = Field(description="機器が要求を受け付けた")
    status_code: str | None = Field(default=None, description="クラウドの処理の結果")
    cmds: list[CloudReadProperty] = Field(description="要求した property ごとの結果")


class CloudControlResults(BaseModel):
    results: list[CloudControlResult] = Field(
        min_length=1, max_length=1, description="送った要求ごとの結果"
    )


class CloudCourseInfo(BaseModel):
    value: Hex = Field(description="property の値 (コースならコースの値)")
    wash_dry_course_code: str = Field(
        description="コースの種類 (01: 洗濯から乾燥まで、02: 洗濯、03: 乾燥のみ等)"
    )
    wash_dry_course_description: str | None = Field(
        default=None, description="コースの説明"
    )
    specifiable_time: int = Field(
        ge=0, description="予約で、今から終了までに空ける時間 (分)"
    )
    app_available: bool = Field(description="アプリから運転を始められる")
    related_cmd_id: str = Field(
        description="コースと合わせて書くサブモードの property の番号。無ければ空"
    )
    detergent_input_mode: int = Field(description="洗剤の投入方法の種類")
    softener_input_mode: int = Field(description="柔軟剤の投入方法の種類")


class CloudCommandInfo(BaseModel):
    id: Epc = Field(description="問い合わせた property の番号")
    params: list[CloudCourseInfo] = Field(description="値ごとの情報")


class CloudCommandInfos(BaseModel):
    cmd_infos: list[CloudCommandInfo] = Field(description="property ごとの情報")


class CloudCustomerCourse(BaseModel):
    id: int = Field(description="わが家流コースの ID")
    name: str = Field(description="わが家流コースの名前")
    modify_date: str | None = Field(default=None, description="更新日時")
    cmds: list[CloudProperty] = Field(description="運転の細かい設定")

    def command_values(self) -> dict[str, str]:
        """運転の細かい設定を、機器に書く property の番号と値にする。"""
        # 空の値は書けないので、値の無い設定として除く。
        return {
            cmd.id: cmd.params[0].value
            for cmd in self.cmds
            if cmd.params and cmd.params[0].value
        }


class CloudCustomerCourses(BaseModel):
    courses: list[CloudCustomerCourse] = Field(description="登録したわが家流コース")


class CloudViewParam(BaseModel):
    value: WritableHex = Field(description="選べる値")
    name: str = Field(default="", description="値の表示名")
    cmd: CloudProperty | None = Field(
        default=None, description="この値と合わせて書く property の値"
    )
    action: str | None = Field(
        default=None, description="この値を選んだ後に続けて選ぶ dialog の ID"
    )


class CloudViewCommand(BaseModel):
    id: Epc = Field(description="property の番号")
    name: str = Field(default="", description="選択肢の群の表示名")
    params: list[CloudViewParam] = Field(description="選べる値")


class CloudViewDialog(BaseModel):
    id: str = Field(description="dialog の ID")
    name: str = Field(default="", description="表示名")
    unit: str = Field(default="", description="値の単位")
    cmds: list[CloudViewCommand] = Field(description="選べる値の群")


class CloudViewCondition(BaseModel):
    cmds: list[CloudProperty] | None = Field(
        default=None,
        description="この条件に当たる、ほかの設定の値。無ければ常に当たる",
    )
    available: bool = Field(description="項目を設定に含める")
    dialog_id: str | None = Field(default=None, description="値を選ぶ dialog の ID")


class CloudViewController(BaseModel):
    item_id: str = Field(description="項目の ID")
    conditions: list[CloudViewCondition] = Field(description="先に当たるものを使う条件")


class CloudViewState(BaseModel):
    status: list[CloudProperty] = Field(description="この状態に当たる設定の値")
    controllers: list[CloudViewController] = Field(description="項目ごとの条件")


class CloudViewDefault(BaseModel):
    cmds: list[CloudProperty] = Field(
        default_factory=list, description="項目の既定の値"
    )


class CloudViewItem(BaseModel):
    id: str = Field(description="項目の ID")
    name: str = Field(description="項目の表示名")
    default: CloudViewDefault = Field(description="既定の値")


class CloudViewValidation(BaseModel):
    error_message: str = Field(description="組み合わせを拒むときの文言")
    cmds: list[CloudProperty] = Field(description="拒む組み合わせ")


class CloudCustomView(BaseModel):
    states: list[CloudViewState] = Field(
        min_length=1, description="設定の値で切り替わる状態"
    )
    dialogs: list[CloudViewDialog] = Field(description="値を選ぶ dialog")
    items: list[CloudViewItem] = Field(description="設定の項目")
    validations: list[CloudViewValidation] = Field(description="拒む組み合わせ")


class CloudNotice(BaseModel):
    id: str = Field(description="お知らせの ID")
    title: str = Field(description="題名")
    description: str = Field(description="概要")
    type: str = Field(description="種類")
    content: str | None = Field(default=None, description="本文の HTML")
    payload: dict[str, object] | None = Field(
        default=None, description="種類ごとの追加の情報 (リンク先の URL 等)"
    )
    read_state: bool = Field(description="既読")
    timestamp: datetime | None = Field(default=None, description="配信日時")


class CloudPagination(BaseModel):
    total: int = Field(description="お知らせの総数")


class CloudNotices(BaseModel):
    notices: list[CloudNotice] = Field(description="お知らせ")
    pagination_info: CloudPagination = Field(description="ページの情報")


# --- このサーバーが返す形 ---


class Purchase(BaseModel):
    purchased_on: date | None = Field(description="購入日。未登録なら null")
    shop_category: str = Field(description="購入店の種類。未登録なら空")
    shop_area: str = Field(description="購入店の地域。未登録なら空")
    shop_name: str = Field(description="購入店の名前。未登録なら空")
    memo: str = Field(description="メモ。未登録なら空")


class Features(BaseModel):
    laundry_type: str = Field(description="洗濯機の種類 (DRUM 等)")
    drying: bool = Field(description="乾燥機能がある")
    drytime_prediction: bool = Field(description="乾燥時間の予測に対応する")
    customer_course: bool = Field(description="お好みコースの登録に対応する")
    cloud_reservation: bool = Field(description="クラウドからの予約に対応する")


class Appliance(BaseModel):
    """Panasonic のアカウントに登録した洗濯機。"""

    appliance_id: str = Field(
        description="機器の ID。ほかの endpoint のパスに使う (`/` を含みうるので URL encode する)"
    )
    nickname: str = Field(description="アプリで付けた名前")
    product_number: str = Field(description="品番 (NA-VG1500L-S 等)")
    model_number: str = Field(description="機種 (NA-VG1500 等)")
    image_url: str = Field(description="機器の画像の URL")
    purchase: Purchase = Field(description="アプリで登録した購入情報")
    features: Features = Field(description="機種の機能")


class PropertyOption(BaseModel):
    value: str = Field(description="値 (16 進の文字列)")
    label: str = Field(description="値の意味")


class PropertySpec(BaseModel):
    """機種が扱う property の 1 つ。"""

    id: str = Field(description="ECHONET Lite の property の番号 (EPC、16 進 4 桁)")
    name: str = Field(description="property の名前")
    readable: bool = Field(description="状態として読める")
    writable: bool = Field(description="クラウドから書ける")
    notifies: bool = Field(description="変化を機器がクラウドへ通知する")
    options: list[PropertyOption] = Field(
        description="意味の決まった値の一覧。時間や文字列など、値をそのまま読む property では空"
    )


class ApplianceModel(BaseModel):
    """機種の仕様。"""

    product_number: str = Field(description="品番")
    model_number: str = Field(description="機種")
    product_name: str = Field(description="製品の種類の名前")
    release_year: int = Field(description="発売年")
    rinse_course_name: str = Field(description="すすぎの基準のコースの名前")
    protocol: str = Field(description="機器との通信の方式")
    properties: list[PropertySpec] = Field(description="機種が扱う property。番号の順")

    def check_writable(self, ids: Iterable[str]) -> None:
        """
        Raises:
            CubleSettingError: 機種がクラウドから書けない property を含むとき。

        """
        writable = {spec.id for spec in self.properties if spec.writable}
        unwritable = sorted(set(ids) - writable)
        if unwritable:
            msg = f"the appliance model does not accept writing {', '.join(unwritable)}"
            raise CubleSettingError(msg)


class PropertyValue(BaseModel):
    """機器が返した property の値。"""

    id: str = Field(description="ECHONET Lite の property の番号 (EPC、16 進 4 桁)")
    name: str | None = Field(description="property の名前。機種の仕様に無ければ null")
    value: str = Field(description="機器が返した値 (16 進の文字列)")
    label: str | None = Field(
        description="値の意味。機種の仕様に意味の決まった値として無ければ null"
    )

    def is_hex(self) -> bool:
        """値が 1 byte 以上の 16 進の文字列か。そうでない値は、解読も機器への書き戻しもできない。"""
        return re.fullmatch(r"([0-9A-F]{2})+", self.value) is not None


class OperationState(StrEnum):
    """
    運転の状態。公式アプリと同じ規則で選ぶ。off・unavailable・error を、この順に工程より優先する。

    - off: 電源が切れている
    - unavailable: 機器が特殊動作中で、通信できない
    - error: 異常が起きている (error_code に異常の番号)
    - running: 運転中
    - paused: 一時停止中
    - finished: 運転が終わった (ふんわりキープ中を含む)
    - reserved: 予約して、運転の開始を待っている
    - waiting: 運転の前で、予約していない
    - unknown: 工程の値が無いか、公式アプリの知らない値。運転の前で、予約の有無を読めないときを含む
    """

    OFF = "off"
    UNAVAILABLE = "unavailable"
    ERROR = "error"
    RUNNING = "running"
    PAUSED = "paused"
    FINISHED = "finished"
    RESERVED = "reserved"
    WAITING = "waiting"
    UNKNOWN = "unknown"


class CourseKind(StrEnum):
    """
    コースの種類。コースの名前は種類をまたいで重なる (洗濯乾燥・洗濯・乾燥の「おまかせ」等) ので、種類と合わせて読む。

    - washing_and_drying: 洗濯から乾燥まで
    - washing: 洗濯だけ
    - drying: 乾燥だけ
    """

    WASHING_AND_DRYING = "washing_and_drying"
    WASHING = "washing"
    DRYING = "drying"


class SupplyStatus(BaseModel):
    """洗剤・柔軟剤の自動投入の設定と残量。"""

    mode: str | None = Field(description="投入の設定 (自動投入なし・標準等)")
    brand: str | None = Field(
        description="機器に設定した銘柄の名前。`GET /api/supply-brands` の一覧にあればその商品名 (未設定もその一覧の名前)、無いか一覧を読めなければ機器の表示 (カタカナの読み) を 1 行にしたもの。機器が示していなければ null"
    )
    brand_id: str | None = Field(
        description="機器に設定した銘柄の、`GET /api/supply-brands` の一覧での ID。一覧に無い銘柄 (本体で選んだ銘柄) と、一覧を読めないときは null"
    )
    amount_ml: int | None = Field(
        description="1 回の自動投入の量 (ml)。機器が示していなければ null"
    )
    tank_low: bool | None = Field(
        description="自動投入のタンクの残りが少ない。検知できていなければ null"
    )


class ApplianceStatus(BaseModel):
    """
    洗濯機の今の状態。主な値の要約と、機器が返したすべての property。

    要約では、想定した形式でない値を、機器が示していないものとして null にする。元の値は properties に残る。
    """

    state: OperationState = Field(description="運転の状態")
    stage: str | None = Field(
        description="工程 (運転中・乾燥工程等)。電源が切れている・通信できないときは null"
    )
    progress: str | None = Field(
        description="工程より細かい運転の状況 (乾燥中等)。運転中でなければ null"
    )
    course_code: str | None = Field(
        description="選んでいるコースの値 (16 進 2 桁)。電源が切れている・通信できないときは null"
    )
    course: str | None = Field(
        description="選んでいるコースの名前。電源が切れている・通信できないときは null"
    )
    course_kind: CourseKind | None = Field(
        description="選んでいるコースの種類。電源が切れている・通信できないときと、値が既知の範囲に無いときは null"
    )
    remaining_minutes: int | None = Field(
        description="洗濯・乾燥の残り時間 (分)。運転中・一時停止中でないか、機器が示していなければ null"
    )
    washing_remaining_minutes: int | None = Field(
        description="洗濯の残り時間 (分)。運転中・一時停止中でないか、機器が示していなければ null"
    )
    drying_remaining_minutes: int | None = Field(
        description="乾燥の残り時間 (分)。運転中・一時停止中でないか、機器が示していなければ null"
    )
    step_remaining_minutes: int | None = Field(
        description="今の工程の残り時間 (分)。運転中・一時停止中でないか、機器が示していなければ null"
    )
    rinse_times: int | None = Field(
        description="洗剤・柔軟剤の自動投入を使うときのすすぎの回数。機器が示していなければ null"
    )
    door_open: bool | None = Field(description="扉が開いている")
    remote_control_allowed: bool | None = Field(
        description="本体で遠隔操作を許可している (本体の「遠隔」が点灯している)"
    )
    child_lock: bool | None = Field(description="チャイルドロックがかかっている")
    error_code: str | None = Field(
        description="異常の番号 (U11・H21 等)。異常が無いか、番号を読めなければ null"
    )
    reservation_start_in_minutes: int | None = Field(
        description="予約した運転が始まるまでの時間 (分)。予約していなければ null"
    )
    reservation_finish_in_minutes: int | None = Field(
        description="予約した運転が終わるまでの時間 (分)。予約していなければ null"
    )
    detergent: SupplyStatus = Field(description="洗剤の自動投入")
    softener: SupplyStatus = Field(description="柔軟剤の自動投入")
    properties: list[PropertyValue] = Field(
        description="機器が値を返したすべての property。番号の順"
    )

    def property_value(self, id_: str) -> str | None:
        """機器が返した property の値。機器に書き戻せない値 (空か 16 進でない値) は、返していないものとして None にする。"""
        for prop in self.properties:
            if prop.id == id_ and prop.is_hex():
                return prop.value
        return None


class SupplyBrand(BaseModel):
    """自動投入に設定できる洗剤・柔軟剤の銘柄。"""

    id: str = Field(description="銘柄の ID。設定の変更で銘柄を選ぶのに使う")
    name: str = Field(description="商品名")
    amount_ml: int = Field(
        description="1 回の投入量 (ml)。amount_adjustable の銘柄では、量を指定しないときの値"
    )
    amount_adjustable: bool = Field(
        description="量を指定できる (「その他」の銘柄)。ほかの銘柄の量は amount_ml に決まっている"
    )
    recommended_rinse_times: int | None = Field(
        description="推奨のすすぎの回数。柔軟剤では null"
    )


class SupplyBrands(BaseModel):
    """自動投入に設定できる銘柄の一覧。Panasonic のクラウドが返す順。"""

    detergents: list[SupplyBrand] = Field(description="洗剤の銘柄")
    softeners: list[SupplyBrand] = Field(description="柔軟剤の銘柄")


class SupplyChoice(BaseModel):
    """自動投入に設定する銘柄。"""

    brand_id: RequestedId = Field(
        description="銘柄の ID (`GET /api/supply-brands` の id)"
    )
    amount_ml: int | None = Field(
        default=None,
        ge=3,
        le=30,
        description="1 回の投入量 (ml)。amount_adjustable の銘柄にだけ指定でき、省くとその銘柄の amount_ml",
    )


class SupplySettings(BaseModel):
    """洗剤・柔軟剤の自動投入の設定の変更。省いた項目は今の設定のまま変えない。"""

    detergent: SupplyChoice | None = Field(default=None, description="洗剤")
    softener: SupplyChoice | None = Field(default=None, description="柔軟剤")
    rinse_times: Literal[1, 2] | None = Field(
        default=None, description="すすぎの回数 (自動投入を使うコースでの回数)"
    )

    @model_validator(mode="after")
    def _require_change(self) -> Self:
        if (
            self.detergent is None
            and self.softener is None
            and self.rinse_times is None
        ):
            msg = "specify at least one of detergent, softener and rinse_times"
            raise ValueError(msg)
        return self


class Course(BaseModel):
    """機種のコース。"""

    code: str = Field(description="コースの値 (16 進 2 桁)。運転の開始に使う")
    name: str | None = Field(description="コースの名前。機種の仕様に無ければ null")
    kind: CourseKind | None = Field(
        description="コースの種類。既知の種類でなければ null"
    )
    description: str | None = Field(description="コースの説明。無ければ null")
    startable: bool = Field(description="アプリから運転を始められる")
    reservation_lead_minutes: int = Field(
        description="予約で、今から終了までに最低限空ける時間 (分)。今にこの時間を足して 10 分単位に切り上げた時刻から後を、終了時刻に指定できる。0 のコースは予約できない"
    )
    my_home: bool = Field(
        description="わが家流のコースで、運転の細かい設定 (わが家流の設定) を指定できる"
    )
    detergent_auto: bool = Field(description="洗剤の自動投入を使える")
    softener_auto: bool = Field(description="柔軟剤の自動投入を使える")


class Courses(BaseModel):
    courses: list[Course] = Field(description="コース。クラウドが返す順")


class InputLevel(StrEnum):
    """
    1 回の運転での洗剤・柔軟剤の投入。

    - manual: 自動投入しない (手動で入れる)
    - less: 少なめ
    - normal: 標準
    - more: 多め
    """

    MANUAL = "manual"
    LESS = "less"
    NORMAL = "normal"
    MORE = "more"


class CommandValue(BaseModel):
    """機器の property の値。"""

    id: Epc = Field(description="property の番号 (EPC、16 進 4 桁)")
    value: WritableHex = Field(description="値 (16 進の文字列)")


class MyHomeChoice(BaseModel):
    label: str = Field(description="選択肢の表示名")
    values: list[CommandValue] = Field(
        description="この選択肢で書く property の値。設定に指定するときは、この値をすべて含める"
    )


class MyHomeItem(BaseModel):
    """わが家流の設定の項目 (洗い・すすぎ・脱水・乾燥等)。"""

    id: str = Field(description="項目の ID")
    name: str = Field(description="項目の名前")
    choices: list[MyHomeChoice] = Field(
        description="選べる値。ほかの項目の値によって、選べるものと項目を設定に含めるかが変わる (サーバーが検査する)"
    )
    default: list[CommandValue] = Field(description="指定しないときの値")


class MyHomeOptions(BaseModel):
    """わが家流の設定で選べる項目と値。"""

    items: list[MyHomeItem] = Field(description="項目")


class MyHomeCourse(BaseModel):
    """登録したわが家流コース。"""

    id: str = Field(description="わが家流コースの ID")
    name: str = Field(description="名前")
    modified_at: str | None = Field(description="更新日時 (クラウドの表記のまま)")
    settings: list[CommandValue] = Field(description="運転の細かい設定")
    summary: list[str] = Field(description="設定を項目ごとに読める形にしたもの")


class MyHomeCourses(BaseModel):
    courses: list[MyHomeCourse] = Field(description="登録したわが家流コース")


class MyHomeCourseInput(BaseModel):
    """わが家流コースの登録・更新の内容。"""

    name: str = Field(min_length=1, max_length=10, description="名前 (1〜10 文字)")
    settings: list[CommandValue] = Field(
        description="運転の細かい設定。`my-home-options` の選択肢の values を項目ごとに並べる。省いた項目は既定の値で、ほかの項目の値で使えなくなった項目は指定しても含めない"
    )


class StartOperation(BaseModel):
    """新しく運転を始めるか、終了時刻を指定して予約する。"""

    action: Literal["start"] = Field(description="操作の種類")
    course_code: Annotated[
        str, StringConstraints(to_upper=True, pattern=r"^[0-9A-Fa-f]{2}$")
    ] = Field(description="コースの値 (`GET .../courses` の code)")
    finish_at: AwareDatetime | None = Field(
        default=None,
        description="予約する終了時刻 (タイムゾーン付き、今から 24 時間後より前)。省くとすぐに始める",
    )
    detergent: InputLevel | None = Field(
        default=None,
        description="洗剤の投入。省くと機器の今の設定。自動投入を使えないコースでは手動になる",
    )
    softener: InputLevel | None = Field(
        default=None,
        description="柔軟剤の投入。省くと機器の今の設定。自動投入を使えないコースでは手動になる",
    )
    my_home_course_id: RequestedId | None = Field(
        default=None,
        description="わが家流のコースで使う、登録したわが家流コースの ID",
    )
    my_home_settings: list[CommandValue] | None = Field(
        default=None,
        description="わが家流のコースで使う、登録せずに指定する運転の細かい設定 (`my-home-options` の選択肢の values)",
    )

    @model_validator(mode="after")
    def _one_my_home(self) -> Self:
        if self.my_home_course_id is not None and self.my_home_settings is not None:
            msg = "specify either my_home_course_id or my_home_settings, not both"
            raise ValueError(msg)
        return self


class StartNowOperation(BaseModel):
    """予約した運転を、終了時刻を待たずにすぐ始める。"""

    action: Literal["start_now"] = Field(description="操作の種類")


class CancelReservationOperation(BaseModel):
    """予約を取り消す。"""

    action: Literal["cancel_reservation"] = Field(description="操作の種類")


class RescheduleOperation(BaseModel):
    """予約した運転の終了時刻を変える。"""

    action: Literal["reschedule"] = Field(description="操作の種類")
    finish_at: AwareDatetime = Field(
        description="新しい終了時刻 (タイムゾーン付き、今から 24 時間後より前)"
    )


type Operation = Annotated[
    StartOperation
    | StartNowOperation
    | CancelReservationOperation
    | RescheduleOperation,
    Field(discriminator="action"),
]


class NoticeRead(BaseModel):
    """既読にするお知らせ。"""

    notice_id: RequestedId = Field(description="お知らせの ID")


class Notice(BaseModel):
    """アプリの「お知らせ」。"""

    id: str = Field(description="お知らせの ID")
    title: str = Field(description="題名")
    summary: str = Field(description="概要")
    type: str = Field(description="種類 (pana-information・1to1 等)")
    content_html: str | None = Field(
        description="本文の HTML。リンクだけのお知らせでは null"
    )
    link_url: str | None = Field(description="リンク先の URL。無ければ null")
    read: bool = Field(description="アプリで既読にした")
    published_at: datetime | None = Field(
        description="配信日時。クラウドが返さなければ null"
    )


class Notices(BaseModel):
    notices: list[Notice] = Field(description="お知らせ。クラウドが返した順")
    total: int = Field(description="お知らせの総数")
