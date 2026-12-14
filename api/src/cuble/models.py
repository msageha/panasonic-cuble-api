"""Panasonic のクラウドとの間でやりとりするデータと、それを解読した結果。"""

from datetime import date, datetime
from enum import StrEnum
from typing import Annotated

from pydantic import AwareDatetime, BaseModel, Field, StringConstraints


class Tokens(BaseModel):
    """ログインか refresh で得た token。"""

    access_token: str = Field(description="クラウドの API に送る access token")
    refresh_token: str = Field(
        description="access token を取り直すための refresh token"
    )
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


class CloudStatus(BaseModel):
    status: list[CloudProperty] = Field(description="機器が返した property の値")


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


class PropertyValue(BaseModel):
    """機器が返した property の値。"""

    id: str = Field(description="ECHONET Lite の property の番号 (EPC、16 進 4 桁)")
    name: str | None = Field(description="property の名前。機種の仕様に無ければ null")
    value: str = Field(description="機器が返した値 (16 進の文字列)")
    label: str | None = Field(
        description="値の意味。機種の仕様に意味の決まった値として無ければ null"
    )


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
    - unknown: 工程の値が無いか、公式アプリの知らない値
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
        description="機器に設定した銘柄 (機器の表示のままのカタカナ)。未設定なら null"
    )
    tank_low: bool | None = Field(
        description="自動投入のタンクの残りが少ない。検知できていなければ null"
    )


class ApplianceStatus(BaseModel):
    """洗濯機の今の状態。主な値の要約と、機器が返したすべての property。"""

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
    door_open: bool | None = Field(description="扉が開いている")
    remote_control_allowed: bool | None = Field(
        description="本体で遠隔操作を許可している (本体の「遠隔」が点灯している)"
    )
    child_lock: bool | None = Field(description="チャイルドロックがかかっている")
    error_code: str | None = Field(
        description="異常の番号 (U11・H21 等)。異常が無ければ null"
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
        description="機器が返したすべての property。番号の順"
    )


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
