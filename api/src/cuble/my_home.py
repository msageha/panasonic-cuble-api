"""
わが家流コースの運転の細かい設定 (洗い・すすぎ・脱水・乾燥等) の検査と表示。

選べる項目と値は、クラウドがコースごとに返す画面の定義 (`CloudCustomView`) に従う。定義は、設定の値で
切り替わる状態 (states)、状態ごとの項目の条件 (controllers)、値を選ぶ dialog、拒む組み合わせ (validations) から成る。
状態と条件の選び方と拒む組み合わせの判定は、公式アプリ「スマホで洗濯」の実装に合わせている。
"""

from cuble.errors import CubleApiError, CubleSettingError
from cuble.models import (
    CloudCustomerCourse,
    CloudCustomView,
    CloudProperty,
    CloudViewCondition,
    CloudViewController,
    CloudViewDialog,
    CommandValue,
    MyHomeChoice,
    MyHomeCourse,
    MyHomeItem,
    MyHomeOptions,
)


def describe_my_home_options(view: CloudCustomView) -> MyHomeOptions:
    dialogs = {dialog.id: dialog for dialog in view.dialogs}
    items = []
    for item in view.items:
        choices: list[MyHomeChoice] = []
        for dialog_id in _dialog_ids(view, item_id=item.id):
            for choice in _choices(dialogs, dialog_id=dialog_id):
                if choice not in choices:
                    choices.append(choice)
        # どの状態でも設定に含めない項目 (機種に無い機能) は返さない。
        if choices:
            items.append(
                MyHomeItem(
                    id=item.id,
                    name=item.name,
                    choices=choices,
                    default=_values(item.default.cmds),
                )
            )
    return MyHomeOptions(items=items)


def describe_my_home_course(
    course: CloudCustomerCourse, *, options: MyHomeOptions
) -> MyHomeCourse:
    settings = _values(course.cmds)
    values = {setting.id: setting.value for setting in settings}
    summary = []
    for item in options.items:
        for choice in item.choices:
            if all(values.get(v.id) == v.value for v in choice.values):
                summary.append(f"{item.name} {choice.label}")
                break
    return MyHomeCourse(
        id=str(course.id),
        name=course.name,
        modified_at=course.modify_date,
        settings=settings,
        summary=summary,
    )


def encode_my_home_settings(
    view: CloudCustomView, *, settings: list[CommandValue]
) -> dict[str, str]:
    """
    わが家流の設定を、機器に書く property の番号と値にする。指定しなかった項目には既定の値を使う。

    Raises:
        CubleSettingError: 項目に無い property や選べない値を指定したか、組み合わせが拒まれるとき。

    """
    dialogs = {dialog.id: dialog for dialog in view.dialogs}
    chosen = _chosen_by_item(view, dialogs=dialogs, settings=settings)
    effective = {
        item.id: chosen.get(item.id)
        or {v.id: v.value for v in _values(item.default.cmds)}
        for item in view.items
    }
    current = {
        id_: value for values in effective.values() for id_, value in values.items()
    }
    controllers = _state_controllers(view, current=current)
    commands: dict[str, str] = {}
    for controller in controllers:
        condition = _condition(controller.conditions, current=current)
        if condition is None or not condition.available:
            if controller.item_id in chosen:
                msg = f"setting {controller.item_id} cannot be used with the other settings"
                raise CubleSettingError(msg)
            continue
        values = effective.get(controller.item_id, {})
        # 選べる値はほかの項目の値で変わるので、指定を省いた項目の既定の値も、今の組み合わせで選べるかを確かめる。
        if values and values not in [
            {v.id: v.value for v in choice.values}
            for choice in _choices(dialogs, dialog_id=condition.dialog_id)
        ]:
            if controller.item_id in chosen:
                msg = f"the values of setting {controller.item_id} are not among its choices"
            else:
                msg = f"the default of setting {controller.item_id} cannot be used with the other settings; specify setting {controller.item_id}"
            raise CubleSettingError(msg)
        commands.update(values)
    for rule in view.validations:
        # 公式アプリと同じく、組み合わせのうち設定に含む property がすべて拒む値なら拒む。
        if all(
            cmd.id not in commands or commands[cmd.id] in _accepted(cmd)
            for cmd in rule.cmds
        ):
            raise CubleSettingError(rule.error_message)
    return commands


def _chosen_by_item(
    view: CloudCustomView,
    *,
    dialogs: dict[str, CloudViewDialog],
    settings: list[CommandValue],
) -> dict[str, dict[str, str]]:
    """指定した値を、項目ごとの property の番号と値に分ける。"""
    item_of = {
        value.id: item.id
        for item in view.items
        for dialog_id in _dialog_ids(view, item_id=item.id)
        for choice in _choices(dialogs, dialog_id=dialog_id)
        for value in choice.values
    }
    chosen: dict[str, dict[str, str]] = {}
    for setting in settings:
        if setting.id not in item_of:
            msg = f"property {setting.id} is not a setting of this course"
            raise CubleSettingError(msg)
        values = chosen.setdefault(item_of[setting.id], {})
        if setting.id in values:
            msg = f"property {setting.id} is specified more than once"
            raise CubleSettingError(msg)
        values[setting.id] = setting.value
    return chosen


def _dialog_ids(view: CloudCustomView, *, item_id: str) -> list[str]:
    ids: list[str] = []
    for state in view.states:
        for controller in state.controllers:
            if controller.item_id != item_id:
                continue
            for condition in controller.conditions:
                if (
                    condition.available
                    and condition.dialog_id is not None
                    and condition.dialog_id not in ids
                ):
                    ids.append(condition.dialog_id)
    return ids


def _choices(
    dialogs: dict[str, CloudViewDialog], *, dialog_id: str | None
) -> list[MyHomeChoice]:
    """dialog で選べる値を、続けて選ぶ dialog と合わせて書く値まで展開する。"""
    if dialog_id is None or dialog_id not in dialogs:
        msg = f"the course settings refer to an unknown dialog {dialog_id}"
        raise CubleApiError(msg)
    dialog = dialogs[dialog_id]
    choices = []
    for cmd in dialog.cmds:
        for param in cmd.params:
            label = " ".join(
                part for part in (cmd.name, f"{param.name}{dialog.unit}") if part
            )
            values = [CommandValue(id=cmd.id, value=param.value)]
            if param.cmd is not None:
                values.extend(_values([param.cmd]))
            if param.action is None:
                choices.append(MyHomeChoice(label=label, values=values))
                continue
            choices.extend(
                MyHomeChoice(
                    label=f"{label} {follow.label}", values=values + follow.values
                )
                for follow in _choices(dialogs, dialog_id=param.action)
            )
    return choices


def _state_controllers(
    view: CloudCustomView, *, current: dict[str, str]
) -> list[CloudViewController]:
    # 状態の値に挙がる property のすべてが、設定の値で満たされる最初の状態を使う。
    for state in view.states:
        if all(current.get(status.id) in _accepted(status) for status in state.status):
            return state.controllers
    msg = "the combination of the settings is not allowed"
    raise CubleSettingError(msg)


def _condition(
    conditions: list[CloudViewCondition], *, current: dict[str, str]
) -> CloudViewCondition | None:
    # 値の条件が無いか、条件の property のどれかが条件の値に当たる最初の条件を使う。
    for condition in conditions:
        if condition.cmds is None:
            return condition
        if any(current.get(cmd.id) in _accepted(cmd) for cmd in condition.cmds):
            return condition
    return None


def _accepted(prop: CloudProperty) -> set[str]:
    return {param.value for param in prop.params}


def _values(props: list[CloudProperty]) -> list[CommandValue]:
    # 空の値は書けないので、値の無い設定として除く。
    return [
        CommandValue(id=prop.id, value=prop.params[0].value)
        for prop in props
        if prop.params and prop.params[0].value
    ]
