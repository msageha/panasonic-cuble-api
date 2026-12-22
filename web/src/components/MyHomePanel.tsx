import { type SubmitEvent, useEffect, useId, useRef, useState } from "react";

import {
  type Course,
  deleteAppliancesApplianceIdCoursesCourseCodeMyHomeCoursesCourseId,
  type MyHomeCourse,
} from "@/api/generated";
import { Dialog } from "@/components/Dialog";
import { FormActions } from "@/components/forms";
import { MyHomeEditor } from "@/components/MyHomeEditor";
import { Spinner } from "@/components/Spinner";
import {
  CARD_CLASS,
  DANGER_BUTTON_CLASS,
  ERROR_CLASS,
  HINT_CLASS,
  SECONDARY_ON_PANEL_BUTTON_CLASS,
} from "@/components/styles";
import { useAction } from "@/components/useAction";
import type { CoursesState } from "@/components/useCourses";
import { useMyHomeCourses } from "@/components/useMyHomeCourses";
import { courseLabel } from "@/lib/terms";

/** わが家流コースの削除。元に戻せないので、何を消すかを見せてから送る。 */
function DeleteForm({
  applianceId,
  course,
  target,
  onDone,
  onCancel,
  busyChanged,
}: {
  applianceId: string;
  course: Course;
  target: MyHomeCourse;
  onDone: (message: string) => void;
  onCancel: () => void;
  busyChanged: (busy: boolean) => void;
}) {
  const action = useAction();
  useEffect(() => busyChanged(action.busy), [action.busy, busyChanged]);
  const submit = async (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();
    const sent = await action.run(() =>
      deleteAppliancesApplianceIdCoursesCourseCodeMyHomeCoursesCourseId(
        applianceId,
        course.code,
        target.id,
      ),
    );
    if (sent) {
      onDone(`「${target.name}」を削除しました。`);
    }
  };
  return (
    <form className="flex flex-col gap-4" onSubmit={submit}>
      <p>
        「{target.name}」({target.summary.join("、")}) を削除します。削除すると元に戻せません。
      </p>
      <FormActions
        busy={action.busy}
        error={action.error}
        onCancel={onCancel}
        submitClass={DANGER_BUTTON_CLASS}
        submitLabel="削除する"
      />
    </form>
  );
}

type Editing =
  | { kind: "create" }
  | { kind: "update"; target: MyHomeCourse }
  | { kind: "delete"; target: MyHomeCourse }
  | null;

function dialogTitle(editing: Editing): string {
  if (editing?.kind === "update") {
    return `「${editing.target.name}」を変える`;
  }
  if (editing?.kind === "delete") {
    return `「${editing.target.name}」を削除する`;
  }
  return "わが家流コースを登録する";
}

/** 登録したわが家流コースの 1 件と、変える・削除のボタン。 */
function RegisteredItem({
  registered,
  stale,
  onEdit,
}: {
  registered: MyHomeCourse;
  /** 一覧を読み直している間。前の内容で変えると、直前の変更を戻してしまうので、変える・削除を受け付けない。 */
  stale: boolean;
  onEdit: (editing: Editing) => void;
}) {
  const edit = (next: Editing) => {
    if (!stale) {
      onEdit(next);
    }
  };
  return (
    <li className="flex flex-wrap items-center justify-between gap-2 py-2">
      <div className="min-w-0">
        <p className="font-medium wrap-anywhere">{registered.name}</p>
        <p className={HINT_CLASS}>{registered.summary.join("、")}</p>
      </div>
      <div className="flex gap-2">
        <button
          aria-disabled={stale || undefined}
          className={SECONDARY_ON_PANEL_BUTTON_CLASS}
          onClick={() => edit({ kind: "update", target: registered })}
          type="button"
        >
          変える
          <span className="sr-only">: {registered.name}</span>
        </button>
        <button
          aria-disabled={stale || undefined}
          className={SECONDARY_ON_PANEL_BUTTON_CLASS}
          onClick={() => edit({ kind: "delete", target: registered })}
          type="button"
        >
          削除
          <span className="sr-only">: {registered.name}</span>
        </button>
      </div>
    </li>
  );
}

/** 1 つのわが家流のコース (洗濯乾燥・洗濯・乾燥) に登録したわが家流コース。 */
function MyHomeSection({ applianceId, course }: { applianceId: string; course: Course }) {
  const headingId = useId();
  const { courses, reload } = useMyHomeCourses(applianceId, course.code);
  const [editing, setEditing] = useState<Editing>(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  // 削除した後にフォーカスを移す求め。dialog は閉じると開いたボタン (消した項目の「削除」) へフォーカスを戻すので、
  // その後に、残る「登録する」ボタンへ移す。
  const [focusRequest, setFocusRequest] = useState(0);
  const registerButton = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (focusRequest > 0) {
      registerButton.current?.focus();
    }
  }, [focusRequest]);
  const edit = (next: Editing) => {
    setMessage("");
    setEditing(next);
  };
  // 送信中に閉じると、届いたかどうかを見せられなくなるので閉じない。
  const close = () => {
    if (!busy) {
      setEditing(null);
    }
  };
  const done = (text: string) => {
    if (editing?.kind === "delete") {
      setFocusRequest((request) => request + 1);
    }
    setEditing(null);
    setMessage(text);
    reload();
  };
  return (
    <section aria-labelledby={headingId} className="rounded-xl bg-slate-100 p-3 dark:bg-slate-800">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="font-semibold" id={headingId}>
          {courseLabel(course)}
        </h3>
        <button
          className={SECONDARY_ON_PANEL_BUTTON_CLASS}
          onClick={() => edit({ kind: "create" })}
          ref={registerButton}
          type="button"
        >
          登録する
        </button>
      </div>
      {courses.state === "loading" ? (
        <p className={`mt-2 flex items-center gap-2 ${HINT_CLASS}`}>
          <Spinner /> 読み込んでいます
        </p>
      ) : null}
      {courses.state === "error" ? (
        <p className={`mt-2 ${ERROR_CLASS}`}>読み込めませんでした。{courses.message}</p>
      ) : null}
      {courses.state === "loaded" && courses.courses.length === 0 ? (
        <p className={`mt-2 ${HINT_CLASS}`}>
          登録したコースはありません。洗い・すすぎ・脱水などを決めて登録すると、運転を始めるときに選べます。
        </p>
      ) : null}
      {courses.state === "loaded" && courses.courses.length > 0 ? (
        <ul className="mt-2 divide-y divide-slate-200 dark:divide-slate-700">
          {courses.courses.map((registered) => (
            <RegisteredItem
              key={registered.id}
              onEdit={edit}
              registered={registered}
              stale={courses.stale}
            />
          ))}
        </ul>
      ) : null}
      <p className="text-emerald-800 dark:text-emerald-300" role="status">
        {message}
      </p>
      <Dialog busy={busy} onClose={close} open={editing !== null} title={dialogTitle(editing)}>
        {editing?.kind === "delete" ? (
          <DeleteForm
            applianceId={applianceId}
            busyChanged={setBusy}
            course={course}
            onCancel={close}
            onDone={done}
            target={editing.target}
          />
        ) : (
          <MyHomeEditor
            applianceId={applianceId}
            busyChanged={setBusy}
            course={course}
            existing={editing?.kind === "update" ? editing.target : null}
            onCancel={close}
            onDone={done}
          />
        )}
      </Dialog>
    </section>
  );
}

/** わが家流コース (洗い・すすぎ・脱水・乾燥の時間や回数を決めた運転) の一覧と登録・変更・削除。 */
export function MyHomePanel({
  applianceId,
  courses,
}: {
  applianceId: string;
  courses: CoursesState;
}) {
  const headingId = useId();
  const myHome =
    courses.state === "loaded" ? courses.courses.filter((course) => course.my_home) : [];
  if (myHome.length === 0) {
    return null;
  }
  return (
    <section aria-labelledby={headingId} className={CARD_CLASS}>
      <h2 className="font-bold text-lg" id={headingId}>
        わが家流コース
      </h2>
      <div className="mt-3 flex flex-col gap-3">
        {myHome.map((course) => (
          <MyHomeSection applianceId={applianceId} course={course} key={course.code} />
        ))}
      </div>
    </section>
  );
}
