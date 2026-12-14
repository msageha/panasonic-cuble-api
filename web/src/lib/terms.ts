import { ApiError } from "@/api/fetcher";
import type { CourseKind, OperationState } from "@/api/generated";

const HTTP_NOT_FOUND = 404;
const HTTP_BAD_GATEWAY = 502;
const HTTP_SERVICE_UNAVAILABLE = 503;
const HTTP_GATEWAY_TIMEOUT = 504;
const MINUTES_PER_HOUR = 60;
const MS_PER_MINUTE = 60_000;

// Record なので、API に値が増えると型検査が表示名の漏れを検出する。
export const STATE_LABELS: Record<OperationState, string> = {
  off: "電源オフ",
  unavailable: "通信できません",
  error: "異常",
  running: "運転中",
  paused: "一時停止中",
  finished: "運転終了",
  reserved: "予約中",
  waiting: "運転待ち",
  unknown: "不明",
};

export const COURSE_KIND_LABELS: Record<CourseKind, string> = {
  washing_and_drying: "洗濯乾燥",
  washing: "洗濯",
  drying: "乾燥",
};

/** 分を「1 時間 5 分」「58 分」の形にする。 */
export function formatMinutes(minutes: number): string {
  const hours = Math.floor(minutes / MINUTES_PER_HOUR);
  const rest = minutes % MINUTES_PER_HOUR;
  if (hours === 0) {
    return `${rest} 分`;
  }
  return rest === 0 ? `${hours} 時間` : `${hours} 時間 ${rest} 分`;
}

/** `from` から `minutes` 分後の時刻 (14:32 の形)。 */
export function clockAfter(from: Date, minutes: number): string {
  return new Date(from.getTime() + minutes * MS_PER_MINUTE).toLocaleTimeString([], {
    hour: "2-digit",
    minute: "2-digit",
  });
}

/**
 * 読み取りの失敗を、利用者が次にすることが分かる文にする。API の detail は英語で内部の用語を含むので出さない
 * (開発者はブラウザの開発ツールで応答を見られる)。
 */
export function describeError(error: unknown): string {
  if (!(error instanceof ApiError)) {
    return "予期しないエラーが起きました。画面を読み込み直してください。";
  }
  switch (error.status) {
    case 0:
      return "サーバーに接続できないか、応答がありません。サーバーが動いているか確かめてください。";
    case HTTP_NOT_FOUND:
      return "この洗濯機はアカウントに登録されていません。画面を読み込み直してください。";
    case HTTP_BAD_GATEWAY:
      return "Panasonic のクラウドから読み取れませんでした。しばらく待ってから、もう一度お試しください。";
    case HTTP_SERVICE_UNAVAILABLE:
      return "Panasonic のアカウントで認証できません。サーバーで mise run login を実行して、ログインし直してください。直らなければ、サーバーが token のファイルとその保存先に書き込めるか確かめてください。";
    case HTTP_GATEWAY_TIMEOUT:
      return "Panasonic のクラウドから応答がありません。しばらく待ってから、もう一度お試しください。";
    default:
      return "読み取れませんでした。画面を読み込み直してください。";
  }
}
