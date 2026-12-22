import { useId, useState } from "react";

import { type Run, RunRange } from "@/api/generated";
import { Spinner } from "@/components/Spinner";
import { CARD_CLASS } from "@/components/styles";
import { useRuns } from "@/components/useRuns";
import {
  formatClock,
  formatDayClock,
  formatMinutes,
  RUN_RANGE_LABELS,
  runCourseLabel,
} from "@/lib/terms";

const RANGE_BUTTON_CLASS =
  "min-h-11 rounded-full bg-slate-100 px-4 font-medium hover:bg-slate-200 focus-visible:outline-2 focus-visible:outline-sky-600 aria-pressed:bg-sky-700 aria-pressed:text-white dark:bg-slate-800 dark:hover:bg-slate-700 dark:aria-pressed:bg-sky-500 dark:aria-pressed:text-slate-950";

/** 運転の期間。終わりが始まりと同じ日なら、終わりは時刻だけにする。 */
function periodLabel(run: Run): string {
  const started = new Date(run.started_at);
  let end: string;
  if (run.ended_at === null) {
    end = run.ongoing ? "運転中" : "終わりは不明 (記録が途切れた)";
  } else {
    const ended = new Date(run.ended_at);
    end =
      ended.toDateString() === started.toDateString() ? formatClock(ended) : formatDayClock(ended);
  }
  return `${formatDayClock(started)} 〜 ${end}`;
}

/** 運転の時間。終わりが記録に無ければ、運転中と記録した最後の時刻までの長さなので、それ以上かかったことを示す。 */
function durationLabel(run: Run): string {
  return `${formatMinutes(run.duration_minutes)}${run.ended_at === null ? " 以上" : ""}`;
}

/**
 * 洗濯の記録 (いつ・どのコースを・どれだけ運転したか)。API が記録を出せない (記録先が設定されていない) ときと、
 * 出せるかが最初の応答で分かるまでは何も出さない (出せない環境で、欄が一瞬出て消えないように)。
 */
export function RunsPanel({ applianceId }: { applianceId: string }) {
  const [range, setRange] = useState<RunRange>(RunRange["7d"]);
  // 利用者が期間を選んだか。選んだ後だけ、読み込みの様子と結果の件数を読み上げる (開いた時に読み上げない)。
  const [chosen, setChosen] = useState(false);
  const { runs, error, loading, available } = useRuns(applianceId, range);
  const headingId = useId();
  if (available !== true) {
    return null;
  }
  // 失敗は role="alert" の文が読み上げられる。
  let announcement = "";
  if (chosen && error === null) {
    announcement =
      runs === null
        ? "読み込んでいます"
        : `${RUN_RANGE_LABELS[range]}の運転の記録は ${runs.runs.length} 件です`;
  }
  return (
    <section aria-busy={loading || undefined} aria-labelledby={headingId} className={CARD_CLASS}>
      <h2 className="font-bold text-lg" id={headingId}>
        洗濯の記録
      </h2>
      <fieldset className="mt-3 flex flex-wrap gap-2">
        <legend className="sr-only">期間</legend>
        {Object.values(RunRange).map((value) => (
          <button
            aria-pressed={value === range}
            className={RANGE_BUTTON_CLASS}
            key={value}
            onClick={() => {
              setRange(value);
              setChosen(true);
            }}
            type="button"
          >
            {RUN_RANGE_LABELS[value]}
          </button>
        ))}
      </fieldset>
      <p className="sr-only" role="status">
        {announcement}
      </p>
      <div className="mt-3">
        {error !== null && (
          <p className="text-red-800 dark:text-red-300" role="alert">
            {error}
          </p>
        )}
        {runs === null && error === null && (
          <p className="flex items-center gap-2 text-slate-600 dark:text-slate-300">
            <Spinner /> 読み込んでいます
          </p>
        )}
        {runs !== null && runs.runs.length === 0 && (
          <p className="text-slate-600 dark:text-slate-300">この期間の運転の記録はありません。</p>
        )}
        {runs !== null && runs.runs.length > 0 && (
          <ul className="divide-y divide-slate-200 dark:divide-slate-800">
            {runs.runs.map((run) => (
              <li className="py-3" key={run.started_at}>
                <p className="font-medium">{runCourseLabel(run)}</p>
                <p className="text-slate-600 text-sm tabular-nums dark:text-slate-300">
                  {periodLabel(run)} ・ {durationLabel(run)}
                </p>
              </li>
            ))}
          </ul>
        )}
      </div>
    </section>
  );
}
