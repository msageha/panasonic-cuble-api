import { useId } from "react";

import type { ApplianceStatus, OperationState } from "@/api/generated";
import { COURSE_KIND_LABELS, clockAfter, formatMinutes, STATE_LABELS } from "@/lib/terms";

/** 機器が値を返さなかった項目の表示。 */
const MISSING = "—";

const STATE_BADGE_CLASS: Record<OperationState, string> = {
  running: "bg-sky-100 text-sky-900 dark:bg-sky-900 dark:text-sky-100",
  paused: "bg-amber-100 text-amber-900 dark:bg-amber-900 dark:text-amber-100",
  finished: "bg-emerald-100 text-emerald-900 dark:bg-emerald-900 dark:text-emerald-100",
  reserved: "bg-violet-100 text-violet-900 dark:bg-violet-900 dark:text-violet-100",
  error: "bg-red-100 text-red-900 dark:bg-red-900 dark:text-red-100",
  waiting: "bg-slate-200 text-slate-800 dark:bg-slate-800 dark:text-slate-200",
  off: "bg-slate-200 text-slate-800 dark:bg-slate-800 dark:text-slate-200",
  unavailable: "bg-slate-200 text-slate-800 dark:bg-slate-800 dark:text-slate-200",
  unknown: "bg-slate-200 text-slate-800 dark:bg-slate-800 dark:text-slate-200",
};

/** 運転の状態ごとの、いちばん大きく出す一文。残り時間や予約の時間を出せるときは、そちらを出す。 */
const STATE_HEADLINES: Record<OperationState, string> = {
  running: "運転しています",
  paused: "一時停止しています",
  finished: "運転が終わりました",
  reserved: "予約しています",
  error: "異常が起きています",
  waiting: "運転の開始を待っています",
  off: "電源が切れています",
  unavailable: "本体が特殊な動作中で、状態を読み取れません",
  unknown: "状態を判定できません",
};

function courseText(status: ApplianceStatus): string | null {
  const kind = status.course_kind === null ? null : COURSE_KIND_LABELS[status.course_kind];
  const parts = [kind, status.course].filter((part) => part !== null);
  return parts.length === 0 ? null : parts.join(" ・ ");
}

/** 残り時間や予約の時間を大きく出す。出す時間が無い状態では、状態の一文を出す。 */
function Headline({ status, updatedAt }: { status: ApplianceStatus; updatedAt: Date }) {
  const remaining = status.remaining_minutes;
  if ((status.state === "running" || status.state === "paused") && remaining !== null) {
    return (
      <div>
        <p className="text-slate-600 text-sm dark:text-slate-300">残り</p>
        <p className="font-semibold text-5xl tabular-nums tracking-tight">
          {formatMinutes(remaining)}
        </p>
        {/* 一時停止の間は終わる時刻が後ろへずれていくので、運転中だけ出す。 */}
        {status.state === "running" && (
          <p className="mt-1 text-slate-600 dark:text-slate-300">
            {clockAfter(updatedAt, remaining)} ごろに終わる予定
          </p>
        )}
      </div>
    );
  }
  const start = status.reservation_start_in_minutes;
  const finish = status.reservation_finish_in_minutes;
  if (status.state === "reserved" && start !== null) {
    return (
      <div>
        <p className="text-slate-600 text-sm dark:text-slate-300">開始まで</p>
        <p className="font-semibold text-5xl tabular-nums tracking-tight">{formatMinutes(start)}</p>
        <p className="mt-1 text-slate-600 dark:text-slate-300">
          {clockAfter(updatedAt, start)} に開始
          {finish !== null && ` ・ ${clockAfter(updatedAt, finish)} ごろに終わる予定`}
        </p>
      </div>
    );
  }
  if (status.state === "reserved" && finish !== null) {
    return (
      <div>
        <p className="text-slate-600 text-sm dark:text-slate-300">終わるまで</p>
        <p className="font-semibold text-5xl tabular-nums tracking-tight">
          {formatMinutes(finish)}
        </p>
        <p className="mt-1 text-slate-600 dark:text-slate-300">
          {clockAfter(updatedAt, finish)} ごろに終わる予約
        </p>
      </div>
    );
  }
  const headline =
    status.state === "error" && status.error_code !== null
      ? `異常 ${status.error_code} が起きています`
      : STATE_HEADLINES[status.state];
  return <p className="font-semibold text-3xl">{headline}</p>;
}

/** 洗濯・乾燥・今の工程の残り時間の内訳。運転中で、機器が示している項目だけを並べる。 */
function RemainingBreakdown({ status }: { status: ApplianceStatus }) {
  if (status.state !== "running" && status.state !== "paused") {
    return null;
  }
  const items: [string, number | null][] = [
    ["今の工程", status.step_remaining_minutes],
    ["洗濯", status.washing_remaining_minutes],
    ["乾燥", status.drying_remaining_minutes],
  ];
  const shown = items.filter((item): item is [string, number] => item[1] !== null);
  // 乾燥だけのコースなどでは、どれも全体の残り時間と同じになり、見出しの繰り返しにしかならない。
  if (shown.every(([, minutes]) => minutes === status.remaining_minutes)) {
    return null;
  }
  return (
    <dl className="grid grid-cols-[repeat(auto-fit,minmax(min(100%,6rem),1fr))] gap-2">
      {shown.map(([label, minutes]) => (
        <div className="rounded-xl bg-slate-100 px-3 py-2 dark:bg-slate-800" key={label}>
          <dt className="text-slate-600 text-xs dark:text-slate-300">{label}の残り</dt>
          <dd className="font-medium tabular-nums">{formatMinutes(minutes)}</dd>
        </div>
      ))}
    </dl>
  );
}

function flagText(value: boolean | null, on: string, off: string): string {
  if (value === null) {
    return MISSING;
  }
  return value ? on : off;
}

/** 扉・チャイルドロック・遠隔操作。状態のカードの下端に小さく並べる。 */
function Flags({ status }: { status: ApplianceStatus }) {
  const flags: [string, string][] = [
    ["扉", flagText(status.door_open, "開いている", "閉じている")],
    ["チャイルドロック", flagText(status.child_lock, "オン", "オフ")],
    ["遠隔操作", flagText(status.remote_control_allowed, "オン", "オフ")],
  ];
  return (
    <dl className="grid grid-cols-3 gap-2 border-slate-200 border-t pt-4 dark:border-slate-800">
      {flags.map(([label, text]) => (
        <div key={label}>
          <dt className="text-slate-600 text-xs dark:text-slate-300">{label}</dt>
          <dd className="font-medium text-sm">{text}</dd>
        </div>
      ))}
    </dl>
  );
}

/** 運転の状態・コース・残り時間・工程と、扉などの状態。 */
export function StatusPanel({ status, updatedAt }: { status: ApplianceStatus; updatedAt: Date }) {
  // 機器は運転していないときも最後のコース・工程・進行の値を返すので、今の状態と食い違うものは出さない。
  // コースと工程は電源が切れている・通信できないときに、進行 (乾燥中・残時間見直し中等) は運転中以外のときに隠す。
  const inactive = status.state === "off" || status.state === "unavailable";
  const course = inactive ? null : courseText(status);
  const details: [string, string | null][] = [
    ["工程", inactive ? null : status.stage],
    ["状況", status.state === "running" ? status.progress : null],
  ];
  const shownDetails = details.filter((item): item is [string, string] => item[1] !== null);
  return (
    <section
      aria-label="運転の状態"
      className="flex flex-col gap-4 rounded-2xl bg-white p-4 shadow-sm sm:p-5 dark:bg-slate-900"
    >
      <div className="flex flex-wrap items-center gap-2">
        <span
          className={`rounded-full px-3 py-1 font-medium text-sm ${STATE_BADGE_CLASS[status.state]}`}
        >
          {STATE_LABELS[status.state]}
        </span>
        {course !== null && (
          <span className="text-slate-700 text-sm dark:text-slate-200">{course}</span>
        )}
      </div>
      <Headline status={status} updatedAt={updatedAt} />
      {shownDetails.length > 0 && (
        <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1">
          {shownDetails.map(([label, text]) => (
            <div className="contents" key={label}>
              <dt className="text-slate-600 text-sm leading-6 dark:text-slate-300">{label}</dt>
              <dd className="text-slate-800 dark:text-slate-100">{text}</dd>
            </div>
          ))}
        </dl>
      )}
      <RemainingBreakdown status={status} />
      <Flags status={status} />
    </section>
  );
}

/** 利用者が対応すること (異常・タンクの残量)。出ているものだけを並べる。 */
export function Alerts({ status }: { status: ApplianceStatus }) {
  const warnings: string[] = [];
  if (status.detergent.tank_low === true) {
    warnings.push("洗剤のタンクの残りが少なくなっています");
  }
  if (status.softener.tank_low === true) {
    warnings.push("柔軟剤のタンクの残りが少なくなっています");
  }
  let error: string | null = null;
  if (status.error_code !== null) {
    error = `本体が異常 ${status.error_code} を報告しています。本体の表示を確かめてください。`;
  } else if (status.state === "error") {
    error = "本体が異常を報告しています。本体の表示を確かめてください。";
  }
  const messages = error === null ? warnings : [error, ...warnings];
  return (
    <>
      {/* 定期的な読み取りで警告が新たに出たときに読み上げる。警告が無いときから置いておかないと、出た時に読み上げられない。 */}
      <p aria-live="polite" className="sr-only">
        {messages.join("\n")}
      </p>
      {messages.length > 0 && (
        <ul className="flex flex-col gap-2">
          {error !== null && (
            <li className="rounded-xl bg-red-100 px-4 py-3 text-red-900 text-sm dark:bg-red-950 dark:text-red-200">
              {error}
            </li>
          )}
          {warnings.map((warning) => (
            <li
              className="rounded-xl bg-amber-100 px-4 py-3 text-amber-900 text-sm dark:bg-amber-950 dark:text-amber-200"
              key={warning}
            >
              {warning}
            </li>
          ))}
        </ul>
      )}
    </>
  );
}

/** 洗剤・柔軟剤の自動投入の設定・銘柄・タンクの残量。 */
export function SupplyPanel({ status }: { status: ApplianceStatus }) {
  const headingId = useId();
  const supplies = [
    ["洗剤", status.detergent],
    ["柔軟剤", status.softener],
  ] as const;
  return (
    <section
      aria-labelledby={headingId}
      className="rounded-2xl bg-white p-4 shadow-sm sm:p-5 dark:bg-slate-900"
    >
      <h2 className="font-bold text-lg" id={headingId}>
        自動投入
      </h2>
      <div className="mt-3 grid grid-cols-[repeat(auto-fit,minmax(min(100%,12rem),1fr))] gap-3">
        {supplies.map(([label, supply]) => (
          <div className="rounded-xl bg-slate-100 p-3 dark:bg-slate-800" key={label}>
            <h3 className="font-semibold">{label}</h3>
            <dl className="mt-2 grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-sm">
              <dt className="text-slate-600 dark:text-slate-300">投入</dt>
              <dd>{supply.mode ?? MISSING}</dd>
              <dt className="text-slate-600 dark:text-slate-300">銘柄</dt>
              {/* 機器に設定した銘柄は、本体の表示のままの改行を含む。 */}
              <dd className="whitespace-pre-line">{supply.brand ?? MISSING}</dd>
              <dt className="text-slate-600 dark:text-slate-300">タンク</dt>
              <dd
                className={
                  supply.tank_low === true ? "font-medium text-amber-700 dark:text-amber-300" : ""
                }
              >
                {flagText(supply.tank_low, "残りわずか", "残量あり")}
              </dd>
            </dl>
          </div>
        ))}
      </div>
    </section>
  );
}
