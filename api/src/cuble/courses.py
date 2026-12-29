"""
コースの一覧と、運転の開始・予約などの操作を機器に書く property の値にする処理。

書く property の組み合わせ、予約の終了時刻の規則と値の形式は、公式アプリ「スマホで洗濯」の実装に合わせている。
"""

from datetime import datetime, timedelta

from cuble import epc
from cuble.errors import CubleApiError, CubleSettingError, CubleStateError
from cuble.models import (
    ApplianceModel,
    ApplianceStatus,
    CloudCourseInfo,
    Course,
    CourseKind,
    Courses,
    InputLevel,
    OperationState,
    StartOperation,
)

_OPERATION = "00B2"
# 機種の仕様は 00B2 に一時停止 (42) も挙げるが、洗濯機は運転中に遠隔からの一時停止を受け付けず
# (クラウドが L3E11-018-1302 で拒む)、公式アプリも送らないので、開始 (41) だけを書く。
_START = "41"
_RESERVATION_OFF = "42"
# わが家流のコースのサブモード。お好みは本体に登録した設定を、わが家流オリジナルは同じ要求で書く設定を使う。
# わが家流オリジナルは、クラウドに登録するわが家流コースの基のコース (コースの値に続ける) にも使う。
_PREFERENCE = "01"
MY_HOME_ORIGINAL = "0B"
# laundry/command のコースの種類。
_COURSE_KINDS = {
    "01": CourseKind.WASHING_AND_DRYING,
    "02": CourseKind.WASHING,
    "03": CourseKind.DRYING,
}
# 公式アプリは、洗濯をするコースにだけ投入モードを書く。
_WASHING_KINDS = {CourseKind.WASHING_AND_DRYING, CourseKind.WASHING}
# laundry/command の投入方法の種類のうち、自動投入の量を選べるもの。ほかの種類のコースは手動で入れる。
_AUTO_INPUT_MODES = {1, 2, 5}
_INPUT_LEVELS = {
    InputLevel.MANUAL: "00",
    InputLevel.MORE: "01",
    InputLevel.NORMAL: "02",
    InputLevel.LESS: "03",
}
_RESERVATION_STEP_MINUTES = 10
# 終了までの時間は時・分を 1 byte ずつで書き、公式アプリは 24 時間後より前の時刻だけを選ばせる。
_MAX_RESERVATION = timedelta(hours=24)


def describe_courses(model: ApplianceModel, *, infos: list[CloudCourseInfo]) -> Courses:
    names = {
        option.value: option.label
        for spec in model.properties
        if spec.id == epc.COURSE
        for option in spec.options
    }
    return Courses(
        courses=[
            Course(
                code=info.value,
                name=names.get(info.value),
                kind=_COURSE_KINDS.get(info.wash_dry_course_code),
                description=info.wash_dry_course_description or None,
                startable=info.app_available,
                reservation_lead_minutes=info.specifiable_time,
                my_home=bool(info.related_cmd_id),
                detergent_auto=info.detergent_input_mode in _AUTO_INPUT_MODES,
                softener_auto=info.softener_input_mode in _AUTO_INPUT_MODES,
            )
            for info in infos
        ]
    )


def encode_start(
    operation: StartOperation,
    *,
    status: ApplianceStatus,
    course: CloudCourseInfo,
    my_home: dict[str, str] | None,
    now: datetime,
) -> dict[str, str]:
    """
    運転の開始か予約を、機器に書く property の番号と値にする。

    Args:
        operation: 開始の操作。
        status: 機器の今の状態。投入の指定を省いたときは、今の投入モードを使う。
        course: 始めるコースの情報。
        my_home: わが家流のコース (related_cmd_id のあるコース) で書く、わが家流の設定 (property の番号と値)。
            None なら、本体に登録した「お好み」の設定で動く。
        now: 今の時刻。予約の終了までの時間を決める。

    Raises:
        CubleStateError: 運転の前の待機中でないか、本体で遠隔操作を許可していないとき。
        CubleSettingError: アプリから始められないコースか、予約できないコースを予約したか、終了時刻が早すぎる・24 時間以上先のとき。
        CubleApiError: 投入の指定を省いたのに、機器が投入モードの値を返していないとき。

    """
    _require_remote(status)
    _require_state(status, expected=OperationState.WAITING)
    if not course.app_available:
        msg = f"course {course.value} cannot be started from the app"
        raise CubleSettingError(msg)
    commands: dict[str, str] = {}
    if operation.finish_at is None:
        commands[_OPERATION] = _START
    elif course.specifiable_time == 0:
        # 公式アプリは、空ける時間が 0 のコース (乾燥のみ等) には予約を出さない。
        msg = f"course {course.value} cannot be reserved"
        raise CubleSettingError(msg)
    else:
        commands[epc.RESERVATION_FINISH] = _time_to_finish(
            operation.finish_at, lead_minutes=course.specifiable_time, now=now
        )
        commands[epc.RESERVATION] = epc.RESERVATION_ON
    commands[epc.COURSE] = course.value
    if course.related_cmd_id:
        commands[course.related_cmd_id] = (
            _PREFERENCE if my_home is None else MY_HOME_ORIGINAL
        )
    if _COURSE_KINDS.get(course.wash_dry_course_code) in _WASHING_KINDS:
        commands[epc.DETERGENT_MODE] = _input_mode(
            operation.detergent,
            input_mode=course.detergent_input_mode,
            current=status.property_value(epc.DETERGENT_MODE),
        )
        commands[epc.SOFTENER_MODE] = _input_mode(
            operation.softener,
            input_mode=course.softener_input_mode,
            current=status.property_value(epc.SOFTENER_MODE),
        )
    commands.update(my_home or {})
    return commands


def encode_start_now(status: ApplianceStatus) -> dict[str, str]:
    """
    予約した運転をすぐに始める値を返す。

    Raises:
        CubleStateError: 予約中でないか、本体で遠隔操作を許可していないとき。

    """
    _require_remote(status)
    _require_state(status, expected=OperationState.RESERVED)
    return {_OPERATION: _START}


def encode_cancel_reservation(status: ApplianceStatus) -> dict[str, str]:
    """
    予約を取り消す値を返す。

    Raises:
        CubleStateError: 予約中でないとき。

    """
    _require_state(status, expected=OperationState.RESERVED)
    return {epc.RESERVATION: _RESERVATION_OFF}


def encode_reschedule(
    finish_at: datetime,
    *,
    status: ApplianceStatus,
    courses: list[CloudCourseInfo],
    now: datetime,
) -> dict[str, str]:
    """
    予約した運転の終了時刻を変える値を返す。

    Args:
        finish_at: 新しい終了時刻。
        status: 機器の今の状態。
        courses: 機種のコースの情報。予約したコースの、終了までに空ける時間を引く。
        now: 今の時刻。

    Raises:
        CubleStateError: 予約中でないか、本体で遠隔操作を許可していないとき。
        CubleSettingError: 終了時刻が早すぎる・24 時間以上先のとき。
        CubleApiError: 予約したコースが機種のコースに無いとき。

    """
    _require_remote(status)
    _require_state(status, expected=OperationState.RESERVED)
    for course in courses:
        if course.value == status.course_code:
            return {
                epc.RESERVATION_FINISH: _time_to_finish(
                    finish_at, lead_minutes=course.specifiable_time, now=now
                )
            }
    msg = f"the reserved course {status.course_code} is not a course of the appliance model"
    raise CubleApiError(msg)


def _require_remote(status: ApplianceStatus) -> None:
    # 値が無い (機器が返していない) ときも、許可されているとはみなさない。
    if status.remote_control_allowed is not True:
        msg = "remote control is not allowed on the appliance (turn on remote control on the appliance)"
        raise CubleStateError(msg)


def _require_state(status: ApplianceStatus, *, expected: OperationState) -> None:
    if status.state != expected:
        msg = f"the appliance is {status.state}; the operation needs {expected}"
        raise CubleStateError(msg)


def _time_to_finish(finish_at: datetime, *, lead_minutes: int, now: datetime) -> str:
    """予約の終了時刻を、今から終了までの時・分 (1 byte ずつ) にする。"""
    # 公式アプリと同じく、今に空ける時間を足し、分が 10 の倍数でなければ 10 分単位に切り上げ、秒を落とした時刻を最も早い終了時刻にする。
    earliest = now + timedelta(minutes=lead_minutes)
    if earliest.minute % _RESERVATION_STEP_MINUTES:
        earliest += timedelta(
            minutes=_RESERVATION_STEP_MINUTES
            - earliest.minute % _RESERVATION_STEP_MINUTES
        )
    earliest = earliest.replace(second=0, microsecond=0)
    if finish_at < earliest:
        msg = f"the finish time must be at or after {earliest.isoformat()}"
        raise CubleSettingError(msg)
    # 秒を落とした時刻どうしの差を分で数える (公式アプリと同じ)。
    remaining = finish_at.replace(second=0, microsecond=0) - now.replace(
        second=0, microsecond=0
    )
    if remaining >= _MAX_RESERVATION:
        msg = "the finish time must be less than 24 hours away"
        raise CubleSettingError(msg)
    minutes = remaining // timedelta(minutes=1)
    return f"{minutes // 60:02X}{minutes % 60:02X}"


def _input_mode(
    level: InputLevel | None, *, input_mode: int, current: str | None
) -> str:
    if input_mode not in _AUTO_INPUT_MODES:
        return _INPUT_LEVELS[InputLevel.MANUAL]
    if level is not None:
        return _INPUT_LEVELS[level]
    if current is None:
        msg = "the appliance did not return its input mode"
        raise CubleApiError(msg)
    return current
