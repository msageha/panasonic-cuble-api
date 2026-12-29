import { formatDayClock, timeAfter } from "@/lib/terms";

const MS_PER_MINUTE = 60_000;
const MINUTES_PER_DAY = 1440;
/** 予約の終了時刻は、この分の単位に切り上げた時刻から選べる (API と同じ規則)。 */
const RESERVATION_STEP_MINUTES = 10;

/**
 * 予約で選べる最も早い終了時刻。今に `leadMinutes` 分を足し、分が 10 の倍数でなければ 10 分単位に切り上げ、秒を落とす。
 * API と同じく UTC の分で切り上げる (時差が 10 分の倍数でない地域で、API が拒む時刻を選ばせないように)。
 */
export function earliestFinish(now: Date, leadMinutes: number): Date {
  const at = timeAfter(now, leadMinutes);
  const over = at.getUTCMinutes() % RESERVATION_STEP_MINUTES;
  if (over !== 0) {
    at.setUTCMinutes(at.getUTCMinutes() + RESERVATION_STEP_MINUTES - over);
  }
  at.setUTCSeconds(0, 0);
  return at;
}

/**
 * 選んだ予約の終わる日時を、送る時点で確かめる。選べる日時なら API に送る値を返す。選べなければ (選んだ後に時間が過ぎて
 * 早すぎるようになった場合を含む)、直し方を書いたエラーを返す。
 */
export function checkFinish(
  at: Date | null,
  leadMinutes: number,
): { finishAt: string; error: null } | { finishAt: null; error: string } {
  const now = new Date();
  const limit = earliestFinish(now, leadMinutes);
  if (at === null || at < limit) {
    return { finishAt: null, error: `${formatDayClock(limit)} 以降の時刻を選んでください。` };
  }
  // API と同じく、秒を落とした時刻どうしの差で比べる。
  const minutes =
    Math.floor(at.getTime() / MS_PER_MINUTE) - Math.floor(now.getTime() / MS_PER_MINUTE);
  if (minutes >= MINUTES_PER_DAY) {
    return { finishAt: null, error: "今から 24 時間後より前の時刻を選んでください。" };
  }
  return { finishAt: at.toISOString(), error: null };
}
