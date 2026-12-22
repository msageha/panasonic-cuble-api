"""
洗剤・柔軟剤の自動投入の銘柄の一覧と、設定の変更を機器に書く property の値にする処理。

書く property の組み合わせと値の形式は、公式アプリ「スマホで洗濯」の実装に合わせている。
"""

from cuble import epc
from cuble.errors import CubleApiError, CubleSettingError
from cuble.models import (
    ApplianceModel,
    ApplianceStatus,
    CloudSupplies,
    CloudSupply,
    SupplyBrand,
    SupplyBrands,
    SupplySettings,
)

_DETERGENT_AMOUNT = "0134"
_SOFTENER_AMOUNT = "0135"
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
    settings: SupplySettings,
    *,
    brands: CloudSupplies,
    model: ApplianceModel,
    status: ApplianceStatus,
) -> dict[str, str]:
    """
    洗剤・柔軟剤の設定の変更を、機器に書く property の番号と値にする。

    Args:
        settings: 設定の変更。
        brands: クラウドが返した銘柄の一覧。
        model: 機器の機種の仕様。
        status: 機器の今の状態。すすぎの回数はほかの設定と同じ property に入るので、その今の値に重ねて書く。

    Raises:
        CubleSettingError: 銘柄が一覧に無いか、量を指定できない銘柄に量を指定したか、機種がその property を書けないとき。
        CubleApiError: すすぎの回数を変えるのに、機器が調整機能設定 (0150) の 3 byte の値を返していないとき。

    """
    commands: dict[str, str] = {}
    writes_input_mode = model.release_year >= _INPUT_MODE_SINCE
    for choice, catalog, brand_id, amount_id, mode_id in (
        (
            settings.detergent,
            brands.detergent,
            epc.DETERGENT_BRAND,
            _DETERGENT_AMOUNT,
            epc.DETERGENT_MODE,
        ),
        (
            settings.softener,
            brands.softener,
            epc.SOFTENER_BRAND,
            _SOFTENER_AMOUNT,
            epc.SOFTENER_MODE,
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
    model.check_writable(ids)
    if settings.rinse_times is not None:
        commands[_ADJUSTMENT] = _with_rinse_times(
            status.property_value(_ADJUSTMENT), rinse_times=settings.rinse_times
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
    try:
        first, second, flags = bytes.fromhex(adjustment or "")
    except ValueError as e:
        msg = (
            f"the appliance did not return a 3-byte adjustment setting: {adjustment!r}"
        )
        raise CubleApiError(msg) from e
    # 公式アプリと同じく、3 byte 目の上位 2 bit を落としてから、すすぎ 1 回の bit を立てる。
    flags &= 0x3F
    if rinse_times == 1:
        flags |= _ONE_RINSE
    return f"{first:02X}{second:02X}{flags:02X}"
