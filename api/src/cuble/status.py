"""
機器が返した property の値の解読。

property の番号 (EPC) と値は ECHONET Lite の洗濯乾燥機クラスに Panasonic 独自の property を足したもので、
名前と意味の決まった値は機種の仕様 (`CloudModel`) から引く。運転の状態の判定と、値の形式
(時間・文字列・異常の番号) の読み方は、公式アプリ「スマホで洗濯」の実装に合わせている。
"""

from typing import NamedTuple

from cuble import epc
from cuble.models import (
    ApplianceModel,
    ApplianceStatus,
    CloudModel,
    CloudProperty,
    CloudReadProperty,
    CloudSupplies,
    CloudSupply,
    CourseKind,
    OperationState,
    PropertyOption,
    PropertySpec,
    PropertyValue,
    SupplyStatus,
)

_OPERATING_STATE = "0080"
_ERROR_CODE = "0086"
_ERROR_OCCURRED = "0088"
_DOOR = "00B0"
_WASHING_REMAINING = "00DB"
_DRYING_REMAINING = "00DC"
_STAGE = "00E2"
_REMAINING = "00ED"
_RESERVATION_START = "00F2"
_CHILD_LOCK = "00F9"
_REMOTE_CONTROL = "0100"
_ACTION_MODE = "0120"
_PROGRESS = "0121"
_STEP_REMAINING = "0124"
_DETERGENT_TANK = "0136"
_SOFTENER_TANK = "0137"

# 00E2 (洗濯乾燥遷移状態) の値ごとの運転の状態。61 (運転前待機中) は予約の有無で分かれるので含めない。
# 53 (ふんわりキープ工程) も、公式アプリは運転の終了として扱う。
_STAGE_STATES = {
    "41": OperationState.RUNNING,
    "42": OperationState.RUNNING,
    "43": OperationState.RUNNING,
    "44": OperationState.PAUSED,
    "45": OperationState.FINISHED,
    "51": OperationState.FINISHED,
    "52": OperationState.RUNNING,
    "53": OperationState.FINISHED,
    "54": OperationState.FINISHED,
    "E0": OperationState.RUNNING,
    "E1": OperationState.RUNNING,
    "E2": OperationState.RUNNING,
    "E3": OperationState.RUNNING,
    "EF": OperationState.FINISHED,
}
_WAITING_STAGE = "61"
# 工程が 61 のときの、0090 (予約) の値ごとの運転の状態。空は機器が予約の値を示していないことを表し、予約していないとみなす。
# null とほかの値では予約の有無が分からない。待機中とすると、予約した洗濯機に新しい運転を始めさせうるので、UNKNOWN にする。
_RESERVATION_STATES: dict[str | None, OperationState] = {
    epc.RESERVATION_ON: OperationState.RESERVED,
    epc.RESERVATION_OFF: OperationState.WAITING,
    "": OperationState.WAITING,
}
# 00D0 (コース) の値の範囲ごとの種類。公式アプリのコースの一覧が、種類ごとにこの範囲の値を使う。
_COURSE_KINDS = (
    (range(0x21, 0x50), CourseKind.WASHING_AND_DRYING),
    (range(0x61, 0x90), CourseKind.WASHING),
    (range(0xA1, 0xD0), CourseKind.DRYING),
)
# 0086 の 1 byte 目が異常の種類、2 byte 目が番号 (U11 なら 01 0B)。
_ERROR_KINDS = {1: "U", 2: "H", 3: "F"}
# 時間の property で、機器が値を示していないことを表す値。
_NO_TIME = "FFFF"
# 自動投入の量の property で、未設定を表す値 (機種の仕様の「未設定」)。
_NO_AMOUNT = b"\x00"


class _SupplyIds(NamedTuple):
    """洗剤・柔軟剤ごとの、銘柄・量・タンクの残量・投入モードの property の番号。"""

    brand: str
    amount: str
    tank: str
    mode: str


_DETERGENT_IDS = _SupplyIds(
    brand=epc.DETERGENT_BRAND,
    amount=epc.DETERGENT_AMOUNT,
    tank=_DETERGENT_TANK,
    mode=epc.DETERGENT_MODE,
)
_SOFTENER_IDS = _SupplyIds(
    brand=epc.SOFTENER_BRAND,
    amount=epc.SOFTENER_AMOUNT,
    tank=_SOFTENER_TANK,
    mode=epc.SOFTENER_MODE,
)


def describe_model(model: CloudModel) -> ApplianceModel:
    commands = model.supported_cmds[0]
    specs = {cmd.id: cmd for cmd in commands.cmds}
    ids = sorted(
        set(specs) | set(commands.get) | set(commands.set) | set(commands.notify)
    )
    return ApplianceModel(
        product_number=model.product_number,
        model_number=model.com_id,
        product_name=model.default_name,
        release_year=model.release_year,
        rinse_course_name=model.rinse_course_name,
        protocol=commands.protocol,
        properties=[
            PropertySpec(
                id=id_,
                name=specs[id_].name if id_ in specs else "",
                readable=id_ in commands.get,
                writable=id_ in commands.set,
                notifies=id_ in commands.notify,
                options=_options(specs.get(id_)),
            )
            for id_ in ids
        ],
    )


def _options(spec: CloudProperty | None) -> list[PropertyOption]:
    # 仕様は、意味の決まっていない値 (時間・文字列) の property にも値と名前が空の項目を置くので、
    # 値と名前がそろうものだけを意味の決まった値とする。
    if spec is None:
        return []
    return [
        PropertyOption(value=param.value, label=param.name)
        for param in spec.params
        if param.value and param.name
    ]


def decode_status(
    *, properties: list[CloudReadProperty], model: ApplianceModel, brands: CloudSupplies
) -> ApplianceStatus:
    """
    機器が返した property の値を、状態の要約にする。解読できない値の項目は None にする。

    Args:
        properties: 機器が返した property の値。
        model: 機器の機種の仕様。
        brands: 自動投入の銘柄の一覧。機器に設定した銘柄を商品名にする。

    """
    specs = {spec.id: spec for spec in model.properties}
    # params が空の property は、機器が返していないものとして扱う。
    readings = {
        prop.id: None if prop.params is None else prop.params[0].value
        for prop in properties
        if prop.params != []
    }
    returned = {id_: value for id_, value in readings.items() if value is not None}

    def label(id_: str) -> str | None:
        if id_ not in returned or id_ not in specs:
            return None
        for option in specs[id_].options:
            if option.value == returned[id_]:
                return option.label
        return None

    property_values = [
        PropertyValue(
            id=id_,
            name=specs[id_].name if id_ in specs else None,
            value=returned[id_],
            label=label(id_),
        )
        for id_ in sorted(returned)
    ]
    values = {prop.id: prop.value for prop in property_values if prop.is_hex()}
    state = _state(readings)
    reserved = values.get(epc.RESERVATION) == epc.RESERVATION_ON
    # 機器は運転していないときも最後のコース・工程・進行・残り時間を返し続けるので、今の状態と食い違う値は要約に入れない
    # (電源が切れているのに「乾燥中」と読ませない)。元の値は properties に残る。
    powered = state not in {OperationState.OFF, OperationState.UNAVAILABLE}
    operating = state in {OperationState.RUNNING, OperationState.PAUSED}
    course = values.get(epc.COURSE)
    if not powered or _bytes(course, length=1) is None:
        course = None

    def minutes_while_operating(id_: str) -> int | None:
        return _minutes(values.get(id_)) if operating else None

    return ApplianceStatus(
        state=state,
        stage=label(_STAGE) if powered else None,
        progress=label(_PROGRESS) if state == OperationState.RUNNING else None,
        course_code=course,
        course=label(epc.COURSE) if powered else None,
        course_kind=_course_kind(course),
        remaining_minutes=minutes_while_operating(_REMAINING),
        washing_remaining_minutes=minutes_while_operating(_WASHING_REMAINING),
        drying_remaining_minutes=minutes_while_operating(_DRYING_REMAINING),
        step_remaining_minutes=minutes_while_operating(_STEP_REMAINING),
        rinse_times=_rinse_times(values.get(epc.ADJUSTMENT)),
        door_open=_flag(values.get(_DOOR), on="41", off="42"),
        remote_control_allowed=_flag(values.get(_REMOTE_CONTROL), on="01", off="02"),
        child_lock=_flag(values.get(_CHILD_LOCK), on="01", off="02"),
        error_code=_error_code(values),
        reservation_start_in_minutes=_minutes(values.get(_RESERVATION_START))
        if reserved
        else None,
        reservation_finish_in_minutes=_minutes(values.get(epc.RESERVATION_FINISH))
        if reserved
        else None,
        detergent=_supply_status(
            values,
            catalog=brands.detergent,
            ids=_DETERGENT_IDS,
            mode=label(_DETERGENT_IDS.mode),
        ),
        softener=_supply_status(
            values,
            catalog=brands.softener,
            ids=_SOFTENER_IDS,
            mode=label(_SOFTENER_IDS.mode),
        ),
        properties=property_values,
    )


def _state(readings: dict[str, str | None]) -> OperationState:
    stage = readings.get(_STAGE)
    if readings.get(_OPERATING_STATE) == "31":
        return OperationState.OFF
    if readings.get(_ACTION_MODE) == "02":
        return OperationState.UNAVAILABLE
    if readings.get(_ERROR_OCCURRED) == "41":
        return OperationState.ERROR
    if stage == _WAITING_STAGE:
        return _RESERVATION_STATES.get(
            readings.get(epc.RESERVATION, ""), OperationState.UNKNOWN
        )
    return _STAGE_STATES.get(stage or "", OperationState.UNKNOWN)


def _course_kind(value: str | None) -> CourseKind | None:
    if value is None:
        return None
    code = int(value, 16)
    for codes, kind in _COURSE_KINDS:
        if code in codes:
            return kind
    return None


def _bytes(value: str | None, *, length: int) -> bytes | None:
    """16 進の値を byte 列にする。値が無いか、長さが length でなければ None にする。"""
    data = bytes.fromhex(value or "")
    return data if len(data) == length else None


def _minutes(value: str | None) -> int | None:
    """時間の property (時・分を 1 byte ずつ並べた 16 進 4 桁) を分にする。"""
    data = _bytes(value, length=2)
    if data is None or value == _NO_TIME:
        return None
    return data[0] * 60 + data[1]


def _flag(value: str | None, *, on: str, off: str) -> bool | None:
    if value == on:
        return True
    if value == off:
        return False
    return None


def _error_code(values: dict[str, str]) -> str | None:
    code = _bytes(values.get(_ERROR_CODE), length=2)
    if values.get(_ERROR_OCCURRED) != "41" or code is None:
        return None
    kind, number = code
    if kind not in _ERROR_KINDS:
        return None
    return f"{_ERROR_KINDS[kind]}{number:02d}"


def _supply_status(
    values: dict[str, str],
    *,
    catalog: list[CloudSupply],
    ids: _SupplyIds,
    mode: str | None,
) -> SupplyStatus:
    # 機器の銘柄の値は、本体の表示のままのカタカナの読み (アタックゼロ・ジドウトウニュウ 等) なので、公式アプリと同じく
    # 一覧の銘柄の値と完全一致で照合して商品名にする。公式アプリは一覧に無い銘柄を「その他」と出すが、それでは本体で
    # 選んだ銘柄が分からなくなるので、本体の表示を 1 行にして出す。
    value = values.get(ids.brand)
    listed = None
    for brand in catalog:
        if brand.for_laundry_name == value:
            listed = brand
            break
    text = _text(value)
    amount = _bytes(values.get(ids.amount), length=1)
    brand_name = None
    if listed is not None:
        brand_name = listed.display_name()
    elif text is not None:
        brand_name = " ".join(text.split())
    return SupplyStatus(
        mode=mode,
        brand=brand_name,
        brand_id=None if listed is None else listed.id,
        amount_ml=None if amount is None or amount == _NO_AMOUNT else amount[0],
        tank_low=_flag(values.get(ids.tank), on="01", off="00"),
    )


def _rinse_times(adjustment: str | None) -> int | None:
    """調整機能設定 (0150、3 byte) から、自動投入を使うときのすすぎの回数を読む。"""
    data = _bytes(adjustment, length=3)
    if data is None:
        return None
    return 1 if data[2] & epc.ONE_RINSE else 2


def _text(value: str | None) -> str | None:
    """銘柄の property (UTF-16BE の文字列を NUL で埋めたもの) を文字列にする。"""
    if value is None:
        return None
    try:
        text = bytes.fromhex(value).decode("utf-16-be").rstrip("\0")
    except UnicodeDecodeError:
        return None
    return text or None
