import { useEffect, useId, useRef, useState } from "react";

import {
  type ApplianceStatus,
  type Course,
  postAppliancesApplianceIdOperation,
} from "@/api/generated";
import { Dialog } from "@/components/Dialog";
import { RescheduleForm, StartNowForm } from "@/components/reservationForms";
import { Spinner } from "@/components/Spinner";
import { StartForm } from "@/components/StartForm";
import {
  CARD_CLASS,
  ERROR_CLASS,
  HINT_CLASS,
  PRIMARY_BUTTON_CLASS,
  SECONDARY_BUTTON_CLASS,
} from "@/components/styles";
import { type ActionState, useAction } from "@/components/useAction";
import type { CoursesState } from "@/components/useCourses";
import { courseLabel } from "@/lib/terms";

const REMOTE_OFF_HINT =
  "本体の「遠隔」をオンにすると、ここから操作できます (運転が終わると、本体がオフに戻します)。";

/** 運転の状態ごとの、今できること・できないことの案内。操作のボタンを出す状態では出さない。 */
function StateGuide({ status }: { status: ApplianceStatus }) {
  switch (status.state) {
    case "running":
    case "paused":
      return <p className={HINT_CLASS}>運転中です。止めるときは本体で操作してください。</p>;
    case "off":
      return (
        <p className={HINT_CLASS}>
          電源が切れています。本体の電源を入れると、ここから運転を始められます。
        </p>
      );
    case "finished":
      return (
        <p className={HINT_CLASS}>
          運転が終わりました。本体が運転の開始を待つ状態に戻ると、ここから始められます。
        </p>
      );
    case "waiting":
    case "reserved":
      return null;
    default:
      return <p className={HINT_CLASS}>今は、ここから運転を操作できません。</p>;
  }
}

type OpenDialog = "start" | "reschedule" | "start_now" | null;

/** 予約中にできる操作のボタン。予約の取り消しは、取り消しても予約し直せるので、確かめずにすぐ送る。 */
function ReservedActions({
  applianceId,
  remote,
  canReschedule,
  cancel,
  onOpen,
  onCancelled,
}: {
  applianceId: string;
  remote: boolean;
  canReschedule: boolean;
  cancel: ActionState;
  onOpen: (dialog: OpenDialog) => void;
  onCancelled: () => void;
}) {
  return (
    <>
      <button
        aria-disabled={remote && !cancel.busy ? undefined : true}
        className={PRIMARY_BUTTON_CLASS}
        onClick={() => {
          // 取り消しの送信中は、ほかの操作を始めない (取り消しと並んで送られないように)。
          if (remote && !cancel.busy) {
            onOpen("start_now");
          }
        }}
        title={remote ? undefined : REMOTE_OFF_HINT}
        type="button"
      >
        今すぐ始める
      </button>
      <button
        aria-disabled={remote && canReschedule && !cancel.busy ? undefined : true}
        className={SECONDARY_BUTTON_CLASS}
        onClick={() => {
          if (remote && canReschedule && !cancel.busy) {
            onOpen("reschedule");
          }
        }}
        title={remote ? undefined : REMOTE_OFF_HINT}
        type="button"
      >
        終わる時刻を変える
      </button>
      <button
        aria-disabled={cancel.busy || undefined}
        className={SECONDARY_BUTTON_CLASS}
        onClick={async () => {
          const sent = await cancel.run(() =>
            postAppliancesApplianceIdOperation(applianceId, { action: "cancel_reservation" }),
          );
          if (sent) {
            onCancelled();
          }
        }}
        type="button"
      >
        {cancel.busy ? <Spinner /> : null}
        予約を取り消す
      </button>
    </>
  );
}

/** 運転の状態に合った操作のボタン。運転の前は始める・予約する、予約中は予約の操作。 */
function ActionButtons({
  applianceId,
  state,
  remote,
  canStart,
  canReschedule,
  cancel,
  onOpen,
  onCancelled,
}: {
  applianceId: string;
  state: ApplianceStatus["state"];
  remote: boolean;
  canStart: boolean;
  canReschedule: boolean;
  cancel: ActionState;
  onOpen: (dialog: OpenDialog) => void;
  onCancelled: () => void;
}) {
  if (state === "waiting") {
    return (
      <div className="flex flex-wrap gap-2">
        <button
          aria-disabled={canStart ? undefined : true}
          className={PRIMARY_BUTTON_CLASS}
          onClick={() => {
            if (canStart) {
              onOpen("start");
            }
          }}
          title={remote ? undefined : REMOTE_OFF_HINT}
          type="button"
        >
          運転を始める・予約する
        </button>
      </div>
    );
  }
  if (state === "reserved") {
    return (
      <div className="flex flex-wrap gap-2">
        <ReservedActions
          applianceId={applianceId}
          canReschedule={canReschedule}
          cancel={cancel}
          onCancelled={onCancelled}
          onOpen={onOpen}
          remote={remote}
        />
      </div>
    );
  }
  return null;
}

/** 運転を始める・予約する・予約を変える。 */
export function OperationPanel({
  applianceId,
  status,
  courses,
  onChanged,
}: {
  applianceId: string;
  status: ApplianceStatus;
  courses: CoursesState;
  /** 操作が洗濯機に届いた後に、状態を読み直す。 */
  onChanged: () => Promise<boolean>;
}) {
  const headingId = useId();
  const heading = useRef<HTMLHeadingElement>(null);
  // 操作の後にフォーカスを移す求め。操作のボタンは状態に合わせて入れ替わる (押したボタンが消える) ので、残り続ける
  // 見出しへ移す。dialog が開いたボタンへフォーカスを戻した後に移すよう、effect で行う。
  const [focusRequest, setFocusRequest] = useState(0);
  useEffect(() => {
    if (focusRequest > 0) {
      heading.current?.focus();
    }
  }, [focusRequest]);
  const [dialog, setDialog] = useState<OpenDialog>(null);
  const [dialogBusy, setDialogBusy] = useState(false);
  const [message, setMessage] = useState("");
  const cancel = useAction();
  const remote = status.remote_control_allowed === true;
  const loaded: Course[] = courses.state === "loaded" ? courses.courses : [];
  const reservedCourse = loaded.find((course) => course.code === status.course_code);
  const needsRemote = (status.state === "waiting" || status.state === "reserved") && !remote;
  const canStart = remote && courses.state === "loaded";

  const done = (text: string) => {
    setFocusRequest((request) => request + 1);
    setDialog(null);
    setMessage(`${text} 状態に反映されるまで、少しかかることがあります。`);
    onChanged();
  };
  // 送信中に閉じると、届いたかどうかを見せられなくなるので閉じない。
  const close = () => {
    if (!dialogBusy) {
      setDialog(null);
    }
  };
  const open = (next: OpenDialog) => {
    setMessage("");
    cancel.clearError();
    setDialog(next);
  };

  return (
    <section aria-labelledby={headingId} className={CARD_CLASS}>
      <h2
        className="font-bold text-lg focus-visible:outline-2 focus-visible:outline-sky-600"
        id={headingId}
        ref={heading}
        tabIndex={-1}
      >
        運転
      </h2>
      <div className="mt-3 flex flex-col gap-3">
        <StateGuide status={status} />
        {needsRemote ? <p className={HINT_CLASS}>{REMOTE_OFF_HINT}</p> : null}
        {courses.state === "error" ? (
          <p className={ERROR_CLASS}>コースを読み込めませんでした。{courses.message}</p>
        ) : null}
        <ActionButtons
          applianceId={applianceId}
          canReschedule={reservedCourse !== undefined}
          canStart={canStart}
          cancel={cancel}
          onCancelled={() => done("予約を取り消しました。")}
          onOpen={open}
          remote={remote}
          state={status.state}
        />
        {cancel.error === null ? null : (
          <p className={ERROR_CLASS} role="alert">
            {cancel.error}
          </p>
        )}
        <p className="text-emerald-800 dark:text-emerald-300" role="status">
          {message}
        </p>
      </div>
      <Dialog
        busy={dialogBusy}
        onClose={close}
        open={dialog === "start"}
        title="運転を始める・予約する"
      >
        <StartForm
          applianceId={applianceId}
          busyChanged={setDialogBusy}
          courses={loaded.filter((course) => course.startable)}
          onCancel={close}
          onDone={done}
          status={status}
        />
      </Dialog>
      <Dialog
        busy={dialogBusy}
        onClose={close}
        open={dialog === "reschedule"}
        title="終わる時刻を変える"
      >
        <RescheduleForm
          applianceId={applianceId}
          busyChanged={setDialogBusy}
          leadMinutes={reservedCourse?.reservation_lead_minutes ?? 0}
          onCancel={close}
          onDone={done}
        />
      </Dialog>
      <Dialog busy={dialogBusy} onClose={close} open={dialog === "start_now"} title="今すぐ始める">
        <StartNowForm
          applianceId={applianceId}
          busyChanged={setDialogBusy}
          courseName={
            reservedCourse === undefined
              ? (status.course ?? "予約した運転")
              : courseLabel(reservedCourse)
          }
          onCancel={close}
          onDone={done}
        />
      </Dialog>
    </section>
  );
}
