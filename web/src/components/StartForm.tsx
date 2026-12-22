import { type SubmitEvent, useEffect, useId, useState } from "react";

import {
  type ApplianceStatus,
  type Course,
  InputLevel,
  postAppliancesApplianceIdOperation,
} from "@/api/generated";
import { Field, FinishTimeField, FormActions } from "@/components/forms";
import { Spinner } from "@/components/Spinner";
import { ERROR_CLASS, FIELD_CLASS, HINT_CLASS, LABEL_CLASS } from "@/components/styles";
import { useAction } from "@/components/useAction";
import { type MyHomeCoursesState, useMyHomeCourses } from "@/components/useMyHomeCourses";
import {
  checkFinish,
  courseLabel,
  earliestFinish,
  formatDayClock,
  INPUT_LEVEL_LABELS,
  nextOccurrence,
  timeInputValue,
} from "@/lib/terms";

/** 洗剤・柔軟剤を入れるコース。乾燥だけのコースには投入の設定を送らない。 */
function washes(course: Course): boolean {
  return course.kind === "washing_and_drying" || course.kind === "washing";
}

/** 送る前に見せる、何が起きるかの一文と、送るボタンの名前。 */
function describeStart(
  course: Course,
  reserve: boolean,
  finishTime: string,
): { summary: string; submitLabel: string } {
  const name = courseLabel(course);
  if (!reserve) {
    return { summary: `「${name}」を今すぐ始めます。`, submitLabel: "運転を始める" };
  }
  if (finishTime === "") {
    return {
      summary: `「${name}」を予約します。終わる時刻を選んでください。`,
      submitLabel: "予約する",
    };
  }
  const now = new Date();
  return {
    summary: `「${name}」を、${formatDayClock(nextOccurrence(finishTime, now))} に終わるように予約します。`,
    submitLabel: "予約する",
  };
}

/** 洗剤か柔軟剤の投入の選択。自動投入を使えないコースでは、選ばせずにそう伝える。 */
function InputLevelField({
  label,
  auto,
  current,
  value,
  onChange,
}: {
  label: string;
  auto: boolean;
  /** 本体に今設定している投入の表示名。 */
  current: string | null;
  value: InputLevel | "";
  onChange: (value: InputLevel | "") => void;
}) {
  const id = useId();
  if (!auto) {
    return (
      <div className="flex flex-col gap-1">
        <span className={LABEL_CLASS}>{label}</span>
        <span className={HINT_CLASS}>このコースでは自動投入を使いません。手で入れてください。</span>
      </div>
    );
  }
  return (
    <Field id={id} label={label}>
      <select
        className={FIELD_CLASS}
        id={id}
        onChange={(event) => {
          const level = Object.values(InputLevel).find((item) => item === event.target.value);
          onChange(level ?? "");
        }}
        value={value}
      >
        <option value="">本体の今の設定のまま{current === null ? "" : ` (${current})`}</option>
        {Object.values(InputLevel).map((level) => (
          <option key={level} value={level}>
            {INPUT_LEVEL_LABELS[level]}
          </option>
        ))}
      </select>
    </Field>
  );
}

/** わが家流のコースで使う運転の内容 (本体に登録したお好みか、登録したわが家流コース) の選択。 */
function MyHomeField({
  courses,
  value,
  onChange,
}: {
  courses: MyHomeCoursesState;
  value: string;
  onChange: (value: string) => void;
}) {
  const id = useId();
  if (courses.state === "loading") {
    return (
      <p className={`flex items-center gap-2 ${HINT_CLASS}`}>
        <Spinner /> わが家流コースを読み込んでいます
      </p>
    );
  }
  if (courses.state === "error") {
    return <p className={ERROR_CLASS}>わが家流コースを読み込めませんでした。{courses.message}</p>;
  }
  const registered = courses.state === "loaded" ? courses.courses : [];
  return (
    <Field
      hint={
        registered.length === 0
          ? "わが家流コースを登録すると、ここで選べます (このページの「わが家流コース」で登録できます)。"
          : undefined
      }
      id={id}
      label="運転の内容"
    >
      <select
        className={FIELD_CLASS}
        id={id}
        onChange={(event) => onChange(event.target.value)}
        value={value}
      >
        <option value="">本体に登録したお好みの内容</option>
        {registered.map((registeredCourse) => (
          <option key={registeredCourse.id} value={registeredCourse.id}>
            {registeredCourse.name} ({registeredCourse.summary.join("、")})
          </option>
        ))}
      </select>
    </Field>
  );
}

/** 運転を始めるか、終わる時刻を指定して予約する。 */
export function StartForm({
  applianceId,
  courses,
  status,
  onDone,
  onCancel,
  busyChanged,
}: {
  applianceId: string;
  /** アプリから始められるコース。 */
  courses: Course[];
  status: ApplianceStatus;
  onDone: (message: string) => void;
  onCancel: () => void;
  busyChanged: (busy: boolean) => void;
}) {
  const [code, setCode] = useState(
    (courses.find((candidate) => candidate.code === status.course_code) ?? courses[0])?.code ?? "",
  );
  const [reserve, setReserve] = useState(false);
  const [finishTime, setFinishTime] = useState("");
  const [finishError, setFinishError] = useState<string | null>(null);
  const [detergent, setDetergent] = useState<InputLevel | "">("");
  const [softener, setSoftener] = useState<InputLevel | "">("");
  const [myHome, setMyHome] = useState("");
  const action = useAction();
  const courseId = useId();
  const course = courses.find((candidate) => candidate.code === code);
  const { courses: myHomeCourses } = useMyHomeCourses(
    applianceId,
    course?.my_home === true ? course.code : null,
  );
  useEffect(() => busyChanged(action.busy), [action.busy, busyChanged]);

  if (course === undefined) {
    return <p className={HINT_CLASS}>アプリから始められるコースがありません。</p>;
  }
  const reservable = course.reservation_lead_minutes > 0;
  const { summary, submitLabel } = describeStart(course, reserve, finishTime);

  const submit = async (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();
    const finish = reserve ? checkFinish(finishTime, course.reservation_lead_minutes) : null;
    if (finish !== null && finish.error !== null) {
      setFinishError(finish.error);
      return;
    }
    const sent = await action.run(() =>
      postAppliancesApplianceIdOperation(applianceId, {
        action: "start",
        course_code: course.code,
        finish_at: finish?.finishAt ?? null,
        detergent: washes(course) && detergent !== "" ? detergent : null,
        softener: washes(course) && softener !== "" ? softener : null,
        my_home_course_id: course.my_home && myHome !== "" ? myHome : null,
      }),
    );
    if (sent) {
      onDone(reserve ? "予約しました。" : "運転を始めました。");
    }
  };

  return (
    <form className="flex flex-col gap-4" onSubmit={submit}>
      <Field hint={course.description ?? undefined} id={courseId} label="コース">
        <select
          className={FIELD_CLASS}
          id={courseId}
          onChange={(event) => {
            setCode(event.target.value);
            setMyHome("");
            setFinishError(null);
            setReserve(false);
          }}
          value={course.code}
        >
          {courses.map((candidate) => (
            <option key={candidate.code} value={candidate.code}>
              {courseLabel(candidate)}
            </option>
          ))}
        </select>
      </Field>
      {course.my_home ? (
        <MyHomeField courses={myHomeCourses} onChange={setMyHome} value={myHome} />
      ) : null}
      <fieldset className="flex flex-col gap-2">
        <legend className={LABEL_CLASS}>始める時刻</legend>
        <label className="flex min-h-11 items-center gap-2">
          <input checked={!reserve} name="timing" onChange={() => setReserve(false)} type="radio" />
          すぐに始める
        </label>
        <label className="flex min-h-11 items-center gap-2">
          <input
            checked={reserve}
            disabled={!reservable}
            name="timing"
            onChange={() => {
              setReserve(true);
              setFinishTime(
                timeInputValue(earliestFinish(new Date(), course.reservation_lead_minutes)),
              );
            }}
            type="radio"
          />
          終わる時刻を指定して予約する
        </label>
        {reservable ? null : <p className={HINT_CLASS}>このコースは予約できません。</p>}
        {reserve ? (
          <div className="pl-6">
            <FinishTimeField
              error={finishError}
              label="終わる時刻"
              leadMinutes={course.reservation_lead_minutes}
              onChange={(value) => {
                setFinishTime(value);
                setFinishError(null);
              }}
              value={finishTime}
            />
          </div>
        ) : null}
      </fieldset>
      {washes(course) ? (
        <div className="flex flex-col gap-3">
          <InputLevelField
            auto={course.detergent_auto}
            current={status.detergent.mode}
            label="洗剤"
            onChange={setDetergent}
            value={detergent}
          />
          <InputLevelField
            auto={course.softener_auto}
            current={status.softener.mode}
            label="柔軟剤"
            onChange={setSoftener}
            value={softener}
          />
          <p className={HINT_CLASS}>ここで選んだ投入は、本体の投入の設定としても残ります。</p>
        </div>
      ) : null}
      <p className="font-medium">{summary}</p>
      <FormActions
        busy={action.busy}
        error={action.error}
        onCancel={onCancel}
        submitLabel={submitLabel}
      />
    </form>
  );
}
