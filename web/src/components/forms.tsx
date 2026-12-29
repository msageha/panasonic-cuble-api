import { type ReactNode, useId } from "react";

import { Spinner } from "@/components/Spinner";
import {
  ERROR_CLASS,
  FIELD_CLASS,
  HINT_CLASS,
  LABEL_CLASS,
  PRIMARY_BUTTON_CLASS,
  SECONDARY_BUTTON_CLASS,
} from "@/components/styles";
import { earliestFinish } from "@/lib/reservation";
import { formatDayClock } from "@/lib/terms";

const FIELD_ERROR_CLASS = "text-red-800 text-sm dark:text-red-300";
/** 予約の終わる時刻は 10 分単位で選ぶ (API が 10 分単位に切り上げた時刻から受け付ける)。 */
const FINISH_STEP_SECONDS = 600;

/** 見出しと説明の付いた入力。`id` は入力の要素に付ける。 */
export function Field({
  id,
  label,
  hint,
  children,
}: {
  id: string;
  label: string;
  hint?: ReactNode;
  children: ReactNode;
}) {
  return (
    <div className="flex flex-col gap-1">
      <label className={LABEL_CLASS} htmlFor={id}>
        {label}
      </label>
      {children}
      {hint === undefined ? null : <span className={HINT_CLASS}>{hint}</span>}
    </div>
  );
}

/** 予約の終わる時刻の入力。選べる範囲を添え、選べない時刻のエラーを入力のすぐ下に出す。 */
export function FinishTimeField({
  label,
  leadMinutes,
  value,
  error,
  onChange,
}: {
  label: string;
  leadMinutes: number;
  value: string;
  error: string | null;
  onChange: (value: string) => void;
}) {
  const id = useId();
  const errorId = useId();
  const now = new Date();
  return (
    <div className="flex flex-col gap-1">
      <label className={LABEL_CLASS} htmlFor={id}>
        {label}
      </label>
      <input
        aria-describedby={errorId}
        aria-invalid={error === null ? undefined : true}
        className={`${FIELD_CLASS} max-w-40`}
        id={id}
        onChange={(event) => onChange(event.target.value)}
        required={true}
        step={FINISH_STEP_SECONDS}
        type="time"
        value={value}
      />
      <span className={HINT_CLASS}>
        {formatDayClock(earliestFinish(now, leadMinutes))} 以降で、今から 24
        時間後より前の時刻を選べます。
      </span>
      <span className={FIELD_ERROR_CLASS} id={errorId}>
        {error}
      </span>
    </div>
  );
}

/** 送信のエラーと、やめる・送るのボタン。送るボタンには、何をするかが分かる名前を付ける。 */
export function FormActions({
  error,
  busy,
  submitLabel,
  submitClass = PRIMARY_BUTTON_CLASS,
  onCancel,
}: {
  error: string | null;
  busy: boolean;
  submitLabel: string;
  submitClass?: string;
  onCancel: () => void;
}) {
  return (
    <>
      {error === null ? null : (
        <p className={ERROR_CLASS} role="alert">
          {error}
        </p>
      )}
      <div className="flex flex-wrap justify-end gap-2">
        <button className={SECONDARY_BUTTON_CLASS} onClick={onCancel} type="button">
          やめる
        </button>
        <button aria-disabled={busy || undefined} className={submitClass} type="submit">
          {busy ? <Spinner /> : null}
          {submitLabel}
        </button>
      </div>
    </>
  );
}
