import { type SubmitEvent, useEffect, useState } from "react";

import { postAppliancesApplianceIdOperation } from "@/api/generated";
import { FinishTimeField, FormActions } from "@/components/forms";
import { useAction } from "@/components/useAction";
import {
  checkFinish,
  earliestFinish,
  formatDayClock,
  nextOccurrence,
  timeInputValue,
} from "@/lib/terms";

/** 予約した運転の、終わる時刻を変える。 */
export function RescheduleForm({
  applianceId,
  leadMinutes,
  onDone,
  onCancel,
  busyChanged,
}: {
  applianceId: string;
  leadMinutes: number;
  onDone: (message: string) => void;
  onCancel: () => void;
  busyChanged: (busy: boolean) => void;
}) {
  const [finishTime, setFinishTime] = useState(() =>
    timeInputValue(earliestFinish(new Date(), leadMinutes)),
  );
  const [finishError, setFinishError] = useState<string | null>(null);
  const action = useAction();
  useEffect(() => busyChanged(action.busy), [action.busy, busyChanged]);
  const now = new Date();

  const submit = async (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();
    const finish = checkFinish(finishTime, leadMinutes);
    if (finish.error !== null) {
      setFinishError(finish.error);
      return;
    }
    const sent = await action.run(() =>
      postAppliancesApplianceIdOperation(applianceId, {
        action: "reschedule",
        finish_at: finish.finishAt,
      }),
    );
    if (sent) {
      onDone("終わる時刻を変えました。");
    }
  };

  return (
    <form className="flex flex-col gap-4" onSubmit={submit}>
      <FinishTimeField
        error={finishError}
        label="新しい終わる時刻"
        leadMinutes={leadMinutes}
        onChange={(value) => {
          setFinishTime(value);
          setFinishError(null);
        }}
        value={finishTime}
      />
      {finishTime === "" ? null : (
        <p className="font-medium">
          予約を、{formatDayClock(nextOccurrence(finishTime, now))} に終わるように変えます。
        </p>
      )}
      <FormActions
        busy={action.busy}
        error={action.error}
        onCancel={onCancel}
        submitLabel="終わる時刻を変える"
      />
    </form>
  );
}

/** 予約した運転を、終わる時刻を待たずに今すぐ始める。洗濯機が動き出すので、何を始めるかを見せてから送る。 */
export function StartNowForm({
  applianceId,
  courseName,
  onDone,
  onCancel,
  busyChanged,
}: {
  applianceId: string;
  courseName: string;
  onDone: (message: string) => void;
  onCancel: () => void;
  busyChanged: (busy: boolean) => void;
}) {
  const action = useAction();
  useEffect(() => busyChanged(action.busy), [action.busy, busyChanged]);
  const submit = async (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();
    const sent = await action.run(() =>
      postAppliancesApplianceIdOperation(applianceId, { action: "start_now" }),
    );
    if (sent) {
      onDone("運転を始めました。");
    }
  };
  return (
    <form className="flex flex-col gap-4" onSubmit={submit}>
      <p>予約した「{courseName}」を、今すぐ始めます。</p>
      <FormActions
        busy={action.busy}
        error={action.error}
        onCancel={onCancel}
        submitLabel="今すぐ始める"
      />
    </form>
  );
}
