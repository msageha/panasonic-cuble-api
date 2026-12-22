import { type SubmitEvent, useEffect } from "react";

import { postAppliancesApplianceIdOperation } from "@/api/generated";
import { FinishTimeField, FormActions } from "@/components/forms";
import { useAction } from "@/components/useAction";
import { useFinishTime } from "@/components/useFinishTime";
import { formatDayClock } from "@/lib/terms";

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
  const finish = useFinishTime(leadMinutes);
  const action = useAction();
  useEffect(() => busyChanged(action.busy), [action.busy, busyChanged]);

  const submit = async (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();
    const finishAt = finish.check();
    if (finishAt === null) {
      return;
    }
    const sent = await action.run(() =>
      postAppliancesApplianceIdOperation(applianceId, {
        action: "reschedule",
        finish_at: finishAt,
      }),
    );
    if (sent) {
      onDone("終わる時刻を変えました。");
    }
  };

  return (
    <form className="flex flex-col gap-4" onSubmit={submit}>
      <FinishTimeField
        error={finish.error}
        label="新しい終わる時刻"
        leadMinutes={leadMinutes}
        onChange={finish.change}
        value={finish.value}
      />
      {finish.at === null ? null : (
        <p className="font-medium">予約を、{formatDayClock(finish.at)} に終わるように変えます。</p>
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
