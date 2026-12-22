"""
機器が返した property の値の解読と、機器に書く property の値の組み立て。

property の番号 (EPC) と値は ECHONET Lite の洗濯乾燥機クラスに Panasonic 独自の property を足したもので、
名前と意味の決まった値は機種の仕様 (`CloudModel`) から引く。運転の状態の判定と、値の形式
(時間・文字列・異常の番号) の読み方、洗剤・柔軟剤の設定の書き方は、公式アプリ「スマホで洗濯」の実装に合わせている。
"""

from cuble.errors import CubleSettingError
from cuble.models import (
    ApplianceModel,
    ApplianceStatus,
    CloudModel,
    CloudProperty,
    CloudSupplies,
    CloudSupply,
    CourseKind,
    OperationState,
    PropertyOption,
    PropertySpec,
    PropertyValue,
    SupplyBrand,
    SupplyBrands,
    SupplySettings,
    SupplyStatus,
)

_OPERATING_STATE = "0080"
_ERROR_CODE = "0086"
_ERROR_OCCURRED = "0088"
_RESERVATION = "0090"
_RESERVATION_FINISH = "0092"
_DOOR = "00B0"
_COURSE = "00D0"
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
_DETERGENT_BRAND = "0130"
_SOFTENER_BRAND = "0131"
_DETERGENT_MODE = "0132"
_SOFTENER_MODE = "0133"
_DETERGENT_AMOUNT = "0134"
_SOFTENER_AMOUNT = "0135"
_DETERGENT_TANK = "0136"
_SOFTENER_TANK = "0137"
_ADJUSTMENT = "0150"

# 銘柄の一覧で特別な意味を持つ銘柄の値。「未設定」は自動投入を使わず、「その他」は量を利用者が決める。
_NO_BRAND = "00" * 32
_OTHER_BRAND = "30F830F930FA" + "00" * 26
# 投入モード (0132・0133) の値。公式アプリは、銘柄が「未設定」なら手動、ほかは 0134・0135 の量で自動投入にする。
_MANUAL_INPUT = "00"
_APPLIANCE_SETTING_INPUT = "FF"
# 公式アプリは、この年より前に発売した機種には投入モードを書かない。
_INPUT_MODE_SINCE = 2019
# 0150 (調整機能設定) の 3 byte 目の bit。立っていればすすぎは 1 回、立っていなければ 2 回。
_ONE_RINSE = 0x40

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
    *, properties: list[CloudProperty], model: ApplianceModel
) -> ApplianceStatus:
    specs = {spec.id: spec for spec in model.properties}
    returned = {prop.id: prop.params[0].value for prop in properties if prop.params}
    # 空の値は時間やコースとして解読できないので、要約では値が無いものとして読み、properties にだけ残す。
    values = {id_: value for id_, value in returned.items() if value}

    def label(id_: str) -> str | None:
        if id_ not in values or id_ not in specs:
            return None
        for option in specs[id_].options:
            if option.value == values[id_]:
                return option.label
        return None

    state = _state(values)
    reserved = values.get(_RESERVATION) == "41"
    # 機器は運転していないときも最後のコース・工程・進行・残り時間を返し続けるので、今の状態と食い違う値は要約に入れない
    # (電源が切れているのに「乾燥中」と読ませない)。元の値は properties に残る。
    powered = state not in {OperationState.OFF, OperationState.UNAVAILABLE}
    operating = state in {OperationState.RUNNING, OperationState.PAUSED}
    course = values.get(_COURSE) if powered else None

    def minutes_while_operating(id_: str) -> int | None:
        return _minutes(values.get(id_)) if operating else None

    return ApplianceStatus(
        state=state,
        stage=label(_STAGE) if powered else None,
        progress=label(_PROGRESS) if state == OperationState.RUNNING else None,
        course_code=course,
        course=label(_COURSE) if powered else None,
        course_kind=_course_kind(course),
        remaining_minutes=minutes_while_operating(_REMAINING),
        washing_remaining_minutes=minutes_while_operating(_WASHING_REMAINING),
        drying_remaining_minutes=minutes_while_operating(_DRYING_REMAINING),
        step_remaining_minutes=minutes_while_operating(_STEP_REMAINING),
        door_open=_flag(values.get(_DOOR), on="41", off="42"),
        remote_control_allowed=_flag(values.get(_REMOTE_CONTROL), on="01", off="02"),
        child_lock=_flag(values.get(_CHILD_LOCK), on="01", off="02"),
        error_code=_error_code(values),
        reservation_start_in_minutes=_minutes(values.get(_RESERVATION_START))
        if reserved
        else None,
        reservation_finish_in_minutes=_minutes(values.get(_RESERVATION_FINISH))
        if reserved
        else None,
        detergent=SupplyStatus(
            mode=label(_DETERGENT_MODE),
            brand=_text(values.get(_DETERGENT_BRAND)),
            tank_low=_flag(values.get(_DETERGENT_TANK), on="01", off="00"),
        ),
        softener=SupplyStatus(
            mode=label(_SOFTENER_MODE),
            brand=_text(values.get(_SOFTENER_BRAND)),
            tank_low=_flag(values.get(_SOFTENER_TANK), on="01", off="00"),
        ),
        properties=[
            PropertyValue(
                id=id_,
                name=specs[id_].name if id_ in specs else None,
                value=returned[id_],
                label=label(id_),
            )
            for id_ in sorted(returned)
        ],
    )


def _state(values: dict[str, str]) -> OperationState:
    stage = values.get(_STAGE)
    if values.get(_OPERATING_STATE) == "31":
        return OperationState.OFF
    if values.get(_ACTION_MODE) == "02":
        return OperationState.UNAVAILABLE
    if values.get(_ERROR_OCCURRED) == "41":
        return OperationState.ERROR
    if stage == _WAITING_STAGE:
        reserved = values.get(_RESERVATION) == "41"
        return OperationState.RESERVED if reserved else OperationState.WAITING
    return _STAGE_STATES.get(stage or "", OperationState.UNKNOWN)


def _course_kind(value: str | None) -> CourseKind | None:
    if value is None:
        return None
    code = int(value, 16)
    for codes, kind in _COURSE_KINDS:
        if code in codes:
            return kind
    return None


def _minutes(value: str | None) -> int | None:
    """時間の property (時・分を 1 byte ずつ並べた 16 進 4 桁) を分にする。"""
    if value is None or value == _NO_TIME:
        return None
    hours, minutes = bytes.fromhex(value)
    return hours * 60 + minutes


def _flag(value: str | None, *, on: str, off: str) -> bool | None:
    if value == on:
        return True
    if value == off:
        return False
    return None


def _error_code(values: dict[str, str]) -> str | None:
    code = values.get(_ERROR_CODE)
    if values.get(_ERROR_OCCURRED) != "41" or code is None:
        return None
    kind, number = bytes.fromhex(code)
    if kind not in _ERROR_KINDS:
        return None
    return f"{_ERROR_KINDS[kind]}{number:02d}"


def _text(value: str | None) -> str | None:
    """銘柄の property (UTF-16BE の文字列を NUL で埋めたもの) を文字列にする。"""
    if value is None:
        return None
    text = bytes.fromhex(value).decode("utf-16-be").rstrip("\0")
    return text or None


def describe_supply_brands(supplies: CloudSupplies) -> SupplyBrands:
    def brand(supply: CloudSupply) -> SupplyBrand:
        return SupplyBrand(
            id=supply.id,
            name=supply.name,
            amount_ml=supply.input_amount,
            amount_adjustable=supply.for_laundry_name == _OTHER_BRAND,
            recommended_rinse_times=supply.recommended_rinse_times,
        )

    return SupplyBrands(
        detergents=[brand(s) for s in supplies.detergent],
        softeners=[brand(s) for s in supplies.softener],
    )


def encode_supply_settings(
    *,
    settings: SupplySettings,
    brands: CloudSupplies,
    model: ApplianceModel,
    properties: list[CloudProperty],
) -> dict[str, str]:
    """
    洗剤・柔軟剤の設定の変更を、機器に書く property の番号と値にする。

    Args:
        settings: 設定の変更。
        brands: クラウドが返した銘柄の一覧。
        model: 機器の機種の仕様。
        properties: 機器が今返している property の値。すすぎの回数は、ほかの設定と同じ property に入るので、
            その property の今の値に重ねて書く。

    Raises:
        CubleSettingError: 銘柄が一覧に無いか、量を指定できない銘柄に量を指定したか、機種がその property を書けないとき。
        ValueError: すすぎの回数を変えるのに、機器が調整機能設定 (0150) の値を返していないか、値が解読できないとき。

    """
    commands: dict[str, str] = {}
    writes_input_mode = model.release_year >= _INPUT_MODE_SINCE
    for choice, catalog, brand_id, amount_id, mode_id in (
        (
            settings.detergent,
            brands.detergent,
            _DETERGENT_BRAND,
            _DETERGENT_AMOUNT,
            _DETERGENT_MODE,
        ),
        (
            settings.softener,
            brands.softener,
            _SOFTENER_BRAND,
            _SOFTENER_AMOUNT,
            _SOFTENER_MODE,
        ),
    ):
        if choice is None:
            continue
        brand = _find_brand(catalog, brand_id=choice.brand_id)
        amount = brand.input_amount
        if choice.amount_ml is not None:
            if brand.for_laundry_name != _OTHER_BRAND:
                msg = f"the amount of brand {brand.id} is fixed at {brand.input_amount} ml"
                raise CubleSettingError(msg)
            amount = choice.amount_ml
        commands[brand_id] = brand.for_laundry_name
        commands[amount_id] = f"{amount:02X}"
        if writes_input_mode:
            no_brand = brand.for_laundry_name == _NO_BRAND
            commands[mode_id] = _MANUAL_INPUT if no_brand else _APPLIANCE_SETTING_INPUT
    # すすぎの回数を書けない機種は 0150 を返さないこともあるので、今の値を読む前に書けるかを確かめる。
    ids = set(commands)
    if settings.rinse_times is not None:
        ids.add(_ADJUSTMENT)
    check_writable(ids, model=model)
    if settings.rinse_times is not None:
        current = {prop.id: prop.params[0].value for prop in properties if prop.params}
        commands[_ADJUSTMENT] = _with_rinse_times(
            current.get(_ADJUSTMENT), rinse_times=settings.rinse_times
        )
    return commands


def _find_brand(catalog: list[CloudSupply], *, brand_id: str) -> CloudSupply:
    for brand in catalog:
        if brand.id == brand_id:
            return brand
    msg = f"brand {brand_id} is not in the list of brands"
    raise CubleSettingError(msg)


def _with_rinse_times(adjustment: str | None, *, rinse_times: int) -> str:
    """調整機能設定 (0150、3 byte) のすすぎの回数の bit を変えた値を返す。"""
    if adjustment is None:
        msg = "the appliance did not return the adjustment setting"
        raise ValueError(msg)
    first, second, flags = bytes.fromhex(adjustment)
    # 公式アプリと同じく、3 byte 目の上位 2 bit を落としてから、すすぎ 1 回の bit を立てる。
    flags &= 0x3F
    if rinse_times == 1:
        flags |= _ONE_RINSE
    return f"{first:02X}{second:02X}{flags:02X}"


def check_writable(ids: set[str], *, model: ApplianceModel) -> None:
    """
    Raises:
        CubleSettingError: 機種がクラウドから書けない property を含むとき。

    """
    writable = {spec.id for spec in model.properties if spec.writable}
    unwritable = sorted(ids - writable)
    if unwritable:
        msg = f"the appliance model does not accept writing {', '.join(unwritable)}"
        raise CubleSettingError(msg)
