import { type SubmitEvent, useEffect, useId, useState } from "react";

import {
  type CommandValue,
  type Course,
  getAppliancesApplianceIdCoursesCourseCodeMyHomeOptions,
  type MyHomeChoice,
  type MyHomeCourse,
  type MyHomeItem,
  type MyHomeOptions,
  postAppliancesApplianceIdCoursesCourseCodeMyHomeCourses,
  putAppliancesApplianceIdCoursesCourseCodeMyHomeCoursesCourseId,
} from "@/api/generated";
import { Field, FormActions } from "@/components/forms";
import { Spinner } from "@/components/Spinner";
import { ERROR_CLASS, FIELD_CLASS, HINT_CLASS } from "@/components/styles";
import { useAction } from "@/components/useAction";
import { describeError } from "@/lib/terms";

/** わが家流コースの名前の長さの上限。API と同じ。 */
const MAX_NAME_LENGTH = 10;

/** 選択肢の値がすべて `settings` に含まれるか。 */
function matches(choice: MyHomeChoice, settings: CommandValue[]): boolean {
  return choice.values.every((value) =>
    settings.some((setting) => setting.id === value.id && setting.value === value.value),
  );
}

/** 項目ごとに、今の設定 (無ければ既定の値) に合う選択肢の位置を選ぶ。合う選択肢が無ければ先頭。 */
function initialSelection(item: MyHomeItem, settings: CommandValue[] | null): number {
  const sources = settings === null ? [item.default] : [settings, item.default];
  for (const source of sources) {
    const index = item.choices.findIndex((choice) => matches(choice, source));
    if (index >= 0) {
      return index;
    }
  }
  return 0;
}

/** 選択肢の key。表示名は項目の中で重なりうるので、選択肢が書く値で決める。 */
function choiceKey(choice: MyHomeChoice): string {
  return choice.values.map((value) => `${value.id}=${value.value}`).join(",");
}

type OptionsState =
  | { state: "loading" }
  | { state: "loaded"; options: MyHomeOptions }
  | { state: "error"; message: string };

/** 項目 (洗い・すすぎ等) ごとの選択。 */
function ItemField({
  item,
  value,
  onChange,
}: {
  item: MyHomeItem;
  value: number;
  onChange: (value: number) => void;
}) {
  const id = useId();
  return (
    <Field id={id} label={item.name}>
      <select
        className={FIELD_CLASS}
        id={id}
        onChange={(event) => onChange(Number(event.target.value))}
        value={value}
      >
        {item.choices.map((choice, index) => (
          // 選択肢は API が返す並びのまま変わらないので、位置を値に使う。
          <option key={choiceKey(choice)} value={index}>
            {choice.label}
          </option>
        ))}
      </select>
    </Field>
  );
}

/** わが家流コースの登録・変更。`existing` があれば変更、無ければ登録。 */
export function MyHomeEditor({
  applianceId,
  course,
  existing,
  onDone,
  onCancel,
  busyChanged,
}: {
  applianceId: string;
  course: Course;
  existing: MyHomeCourse | null;
  onDone: (message: string) => void;
  onCancel: () => void;
  busyChanged: (busy: boolean) => void;
}) {
  const [options, setOptions] = useState<OptionsState>({ state: "loading" });
  const [name, setName] = useState(existing?.name ?? "");
  const [selection, setSelection] = useState<Record<string, number>>({});
  const action = useAction();
  const nameId = useId();
  useEffect(() => busyChanged(action.busy), [action.busy, busyChanged]);

  useEffect(() => {
    const controller = new AbortController();
    getAppliancesApplianceIdCoursesCourseCodeMyHomeOptions(applianceId, course.code, {
      signal: controller.signal,
    })
      .then((result) => {
        if (!controller.signal.aborted) {
          setOptions({ state: "loaded", options: result });
          setSelection(
            Object.fromEntries(
              result.items.map((item) => [
                item.id,
                initialSelection(item, existing?.settings ?? null),
              ]),
            ),
          );
        }
      })
      .catch((cause: unknown) => {
        if (!controller.signal.aborted) {
          setOptions({ state: "error", message: describeError(cause) });
        }
      });
    return () => controller.abort();
  }, [applianceId, course.code, existing]);

  if (options.state === "error") {
    return <p className={ERROR_CLASS}>選べる設定を読み込めませんでした。{options.message}</p>;
  }
  if (options.state === "loading") {
    return (
      <p className={`flex items-center gap-2 ${HINT_CLASS}`}>
        <Spinner /> 選べる設定を読み込んでいます
      </p>
    );
  }
  const { items } = options.options;

  const submit = async (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();
    const trimmed = name.trim();
    const body = {
      name: trimmed,
      settings: items.flatMap((item) => item.choices[selection[item.id] ?? 0]?.values ?? []),
    };
    const sent = await action.run(() =>
      existing === null
        ? postAppliancesApplianceIdCoursesCourseCodeMyHomeCourses(applianceId, course.code, body)
        : putAppliancesApplianceIdCoursesCourseCodeMyHomeCoursesCourseId(
            applianceId,
            course.code,
            existing.id,
            body,
          ),
    );
    if (sent) {
      onDone(existing === null ? `「${trimmed}」を登録しました。` : `「${trimmed}」を変えました。`);
    }
  };

  return (
    <form className="flex flex-col gap-4" onSubmit={submit}>
      <Field hint={`${MAX_NAME_LENGTH} 文字まで`} id={nameId} label="名前">
        <input
          className={FIELD_CLASS}
          id={nameId}
          maxLength={MAX_NAME_LENGTH}
          onChange={(event) => setName(event.target.value)}
          pattern=".*\S.*"
          required={true}
          type="text"
          value={name}
        />
      </Field>
      {items.map((item) => (
        <ItemField
          item={item}
          key={item.id}
          onChange={(value) => setSelection((current) => ({ ...current, [item.id]: value }))}
          value={selection[item.id] ?? 0}
        />
      ))}
      <p className={HINT_CLASS}>
        ほかの項目によっては使えない項目があります (洗いを 0
        分にしたときの風呂水など)。使えない項目は、選んでも登録されません。
      </p>
      <FormActions
        busy={action.busy}
        error={action.error}
        onCancel={onCancel}
        submitLabel={existing === null ? "登録する" : "変える"}
      />
    </form>
  );
}
