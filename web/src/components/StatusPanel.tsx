import { type ReactNode, useId, useState } from "react";

import type { ApplianceStatus, OperationState, SupplyStatus } from "@/api/generated";
import { Dialog } from "@/components/Dialog";
import { SupplySettingsForm } from "@/components/SupplySettingsForm";
import { SECONDARY_BUTTON_CLASS } from "@/components/styles";
import {
  COURSE_KIND_LABELS,
  clockAfter,
  formatMinutes,
  minutesParts,
  STATE_LABELS,
} from "@/lib/terms";

// Tailwind は class 名を文字どおりに探すので、container query の幅ごとに class を書き分ける。
const WIDE_ROWS = {
  list: "grid gap-y-2 @[16rem]:grid-cols-[auto_1fr] @[16rem]:gap-x-4 @[16rem]:gap-y-1",
  row: "@[16rem]:col-span-2 @[16rem]:grid @[16rem]:grid-cols-subgrid",
};
const NARROW_ROWS = {
  list: "grid gap-y-2 @[12rem]:grid-cols-[auto_1fr] @[12rem]:gap-x-3 @[12rem]:gap-y-1",
  row: "@[12rem]:col-span-2 @[12rem]:grid @[12rem]:grid-cols-subgrid",
};
const DIVIDER_CLASS = "mt-2 border-slate-200 border-t pt-3 dark:border-slate-700";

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
  unavailable: "本体が特別な動作をしていて、様子を読み取れません",
  unknown: "いまの様子が分かりません",
};

function courseText(status: ApplianceStatus): string | null {
  const kind = status.course_kind === null ? null : COURSE_KIND_LABELS[status.course_kind];
  const parts = [kind, status.course].filter((part) => part !== null);
  return parts.length === 0 ? null : parts.join(" ・ ");
}

/**
 * 時間を大きく出す。文字を大きくして 1 行に収まらないときは「4 時間」「9 分」の区切りで折り返し、区切りの塊も
 * 収まらないほど狭いときだけ塊の中で折り返す (inline-block)。
 */
function BigDuration({ minutes }: { minutes: number }) {
  return (
    <p className="font-semibold text-5xl tabular-nums tracking-tight">
      {minutesParts(minutes).map((part, index) => (
        <span key={part}>
          {index > 0 && " "}
          <span className="inline-block">{part}</span>
        </span>
      ))}
    </p>
  );
}

/** 残り時間や予約の時間を大きく出す。出す時間が無い状態では、状態の一文を出す。 */
function Headline({ status, updatedAt }: { status: ApplianceStatus; updatedAt: Date }) {
  // API は残り時間を運転中と一時停止中にだけ返す。
  const remaining = status.remaining_minutes;
  if (remaining !== null) {
    return (
      <div>
        <p className="text-slate-600 dark:text-slate-300">残り</p>
        <BigDuration minutes={remaining} />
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
        <p className="text-slate-600 dark:text-slate-300">開始まで</p>
        <BigDuration minutes={start} />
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
        <p className="text-slate-600 dark:text-slate-300">終わるまで</p>
        <BigDuration minutes={finish} />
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

function flagText(value: boolean | null, on: string, off: string): string {
  if (value === null) {
    return MISSING;
  }
  return value ? on : off;
}

interface Row {
  label: string;
  value: ReactNode;
  /** この行の上に区切り線を引く。 */
  divider?: boolean;
}

/**
 * 見出しと値を 2 列で並べ、見出しの幅をそろえる。カードの幅が文字の大きさに比べて足りないときは、見出しの下に値を
 * 置く (値が 1 文字ずつ折り返さないように)。幅の基準を rem で決めるので、ブラウザで文字を大きくすると縦に積む。
 * `narrow` は見出しが短い (3 文字程度の) 表で、2 列にする幅を狭める。
 */
function Rows({ rows, narrow = false }: { rows: Row[]; narrow?: boolean }) {
  const layout = narrow ? NARROW_ROWS : WIDE_ROWS;
  return (
    <div className="@container">
      <dl className={layout.list}>
        {rows.map(({ label, value, divider = false }) => (
          <div className={`${layout.row} ${divider ? DIVIDER_CLASS : ""}`} key={label}>
            <dt className="text-slate-600 text-sm leading-6 dark:text-slate-300">{label}</dt>
            <dd>{value}</dd>
          </div>
        ))}
      </dl>
    </div>
  );
}

/** 工程・状況と、今の工程・洗濯・乾燥の残り時間のうち、API が返したもの。 */
function progressRows(status: ApplianceStatus): Row[] {
  const rows: [string, string | null][] = [
    ["工程", status.stage],
    ["状況", status.progress],
  ];
  const remaining: [string, number | null][] = [
    ["今の工程の残り", status.step_remaining_minutes],
    ["洗濯の残り", status.washing_remaining_minutes],
    ["乾燥の残り", status.drying_remaining_minutes],
  ];
  for (const [label, minutes] of remaining) {
    // 全体の残り時間と同じ値は、見出しの繰り返しにしかならない (乾燥だけのコースなど)。
    if (minutes !== null && minutes !== status.remaining_minutes) {
      rows.push([label, formatMinutes(minutes)]);
    }
  }
  return rows.flatMap(([label, value]) => (value === null ? [] : [{ label, value }]));
}

/** 銘柄の表示。公式アプリの銘柄の一覧に無い銘柄は、本体の表示 (カタカナの読み) なので、そう分かるようにする。 */
function brandText(supply: SupplyStatus): ReactNode {
  if (supply.brand === null) {
    return MISSING;
  }
  if (supply.brand_id !== null) {
    return supply.brand;
  }
  return (
    <>
      {supply.brand}
      <span className="block text-slate-600 text-sm dark:text-slate-300">
        本体で選んだ銘柄 (本体の表示のまま)
      </span>
    </>
  );
}

/** 運転の状態・コース・残り時間・工程と、扉などの状態。 */
export function StatusPanel({ status, updatedAt }: { status: ApplianceStatus; updatedAt: Date }) {
  const course = courseText(status);
  const progress = progressRows(status);
  const flags: Row[] = [
    // 進行の行と見出しの幅をそろえるため、同じ表に区切り線を引いて続ける。
    {
      label: "扉",
      value: flagText(status.door_open, "開いている", "閉じている"),
      divider: progress.length > 0,
    },
    { label: "チャイルドロック", value: flagText(status.child_lock, "オン", "オフ") },
    // 本体の「遠隔」ボタンの設定。電源や通信の状態とは別に返るので、今操作できるかではなく設定として出す。
    {
      label: "スマホからの操作",
      value: flagText(status.remote_control_allowed, "オン", "オフ"),
    },
  ];
  return (
    <section
      aria-label="運転の状態"
      className="flex flex-col gap-4 rounded-2xl bg-white p-4 shadow-sm sm:p-5 dark:bg-slate-900"
    >
      <div className="flex flex-wrap items-center gap-2">
        <span className={`rounded-full px-3 py-1 font-medium ${STATE_BADGE_CLASS[status.state]}`}>
          {STATE_LABELS[status.state]}
        </span>
        {course !== null && <span className="text-slate-700 dark:text-slate-200">{course}</span>}
      </div>
      <Headline status={status} updatedAt={updatedAt} />
      <Rows rows={[...progress, ...flags]} />
    </section>
  );
}

/** 利用者が対応すること (異常・タンクの残量)。出ているものだけを並べる。 */
export function Alerts({ status }: { status: ApplianceStatus }) {
  const warnings: string[] = [];
  if (status.detergent.tank_low === true) {
    warnings.push("洗剤のタンクの残りが少なくなっています。洗剤を補充してください。");
  }
  if (status.softener.tank_low === true) {
    warnings.push("柔軟剤のタンクの残りが少なくなっています。柔軟剤を補充してください。");
  }
  let error: string | null = null;
  if (status.error_code !== null) {
    error = `本体に異常 (${status.error_code}) が出ています。本体の画面の表示と取扱説明書を確かめてください。`;
  } else if (status.state === "error") {
    error = "本体に異常が出ています。本体の画面の表示と取扱説明書を確かめてください。";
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
            <li className="rounded-xl bg-red-100 px-4 py-3 text-red-900 dark:bg-red-950 dark:text-red-200">
              {error}
            </li>
          )}
          {warnings.map((warning) => (
            <li
              className="rounded-xl bg-amber-100 px-4 py-3 text-amber-900 dark:bg-amber-950 dark:text-amber-200"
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

/** 洗剤・柔軟剤の自動投入の設定・銘柄・量・タンクの残量と、すすぎの回数。設定はここから変えられる。 */
export function SupplyPanel({
  applianceId,
  status,
  onChanged,
}: {
  applianceId: string;
  status: ApplianceStatus;
  /** 設定が洗濯機に届いた後に、状態を読み直す。 */
  onChanged: () => Promise<boolean>;
}) {
  const headingId = useId();
  const [editing, setEditing] = useState(false);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const supplies = [
    ["洗剤", status.detergent],
    ["柔軟剤", status.softener],
  ] as const;
  return (
    <section
      aria-labelledby={headingId}
      className="rounded-2xl bg-white p-4 shadow-sm sm:p-5 dark:bg-slate-900"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="font-bold text-lg" id={headingId}>
          自動投入
        </h2>
        <button
          className={SECONDARY_BUTTON_CLASS}
          onClick={() => {
            setMessage("");
            setEditing(true);
          }}
          type="button"
        >
          設定を変える
        </button>
      </div>
      <div className="mt-3 flex flex-col gap-3">
        {supplies.map(([label, supply]) => (
          <div className="rounded-xl bg-slate-100 p-3 dark:bg-slate-800" key={label}>
            <h3 className="font-semibold">{label}</h3>
            <div className="mt-2">
              <Rows
                narrow={true}
                rows={[
                  { label: "設定", value: supply.mode ?? MISSING },
                  { label: "商品名", value: brandText(supply) },
                  {
                    label: "1 回の量",
                    value: supply.amount_ml === null ? MISSING : `${supply.amount_ml} ml`,
                  },
                  {
                    label: "タンク",
                    value: (
                      <span
                        className={
                          supply.tank_low === true
                            ? "font-medium text-amber-700 dark:text-amber-300"
                            : ""
                        }
                      >
                        {flagText(supply.tank_low, "残りわずか", "残量あり")}
                      </span>
                    ),
                  },
                ]}
              />
            </div>
          </div>
        ))}
        <Rows
          narrow={true}
          rows={[
            {
              label: "すすぎ",
              value: status.rinse_times === null ? MISSING : `${status.rinse_times} 回`,
            },
          ]}
        />
        <p className="text-emerald-800 dark:text-emerald-300" role="status">
          {message}
        </p>
      </div>
      <Dialog
        busy={busy}
        onClose={() => setEditing(false)}
        open={editing}
        title="自動投入の設定を変える"
      >
        <SupplySettingsForm
          applianceId={applianceId}
          busyChanged={setBusy}
          onCancel={() => {
            if (!busy) {
              setEditing(false);
            }
          }}
          onDone={(text) => {
            setEditing(false);
            setMessage(`${text} 状態に反映されるまで、少しかかることがあります。`);
            onChanged();
          }}
          status={status}
        />
      </Dialog>
    </section>
  );
}
