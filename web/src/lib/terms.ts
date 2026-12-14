import { ApiError } from "@/api/fetcher";
import type { CourseKind, OperationState } from "@/api/generated";

const HTTP_NOT_FOUND = 404;
const HTTP_INTERNAL_SERVER_ERROR = 500;
const HTTP_BAD_GATEWAY = 502;
const HTTP_SERVICE_UNAVAILABLE = 503;
const HTTP_GATEWAY_TIMEOUT = 504;
const MINUTES_PER_HOUR = 60;
const MS_PER_MINUTE = 60_000;
const MS_PER_DAY = 86_400_000;
/** 画面の文言は日本語だけなので、時刻と日付もブラウザの言語によらず日本語の書式にする。 */
const LOCALE = "ja-JP";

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

/**
 * 分を「1 時間」「5 分」の区切りに分ける。大きく出すときに、数字と単位の間で折り返さないよう区切りごとに組むため。
 */
export function minutesParts(minutes: number): string[] {
  const hours = Math.floor(minutes / MINUTES_PER_HOUR);
  const rest = minutes % MINUTES_PER_HOUR;
  if (hours === 0) {
    return [`${rest} 分`];
  }
  return rest === 0 ? [`${hours} 時間`] : [`${hours} 時間`, `${rest} 分`];
}

/** 分を「1 時間 5 分」「58 分」の形にする。 */
export function formatMinutes(minutes: number): string {
  return minutesParts(minutes).join(" ");
}

/** 時刻を、先頭に 0 を付けない「0:50」の形にする。 */
export function formatClock(at: Date): string {
  return at.toLocaleTimeString(LOCALE, { hour: "numeric", minute: "2-digit" });
}

export function formatDate(at: Date): string {
  return at.toLocaleDateString(LOCALE);
}

export function timeAfter(from: Date, minutes: number): Date {
  return new Date(from.getTime() + minutes * MS_PER_MINUTE);
}

/**
 * `from` から `minutes` 分後の時刻。今日でなければ「明日」か日付を付ける (夜に始めた運転が終わる時刻や予約の時刻が、
 * 今日のものと読み違えられないように)。今日かどうかは、`from` ではなく表示する時点の日付で決める。
 */
export function clockAfter(from: Date, minutes: number): string {
  const at = timeAfter(from, minutes);
  const time = formatClock(at);
  const days = Math.round(
    (new Date(at).setHours(0, 0, 0, 0) - new Date().setHours(0, 0, 0, 0)) / MS_PER_DAY,
  );
  if (days === 0) {
    return time;
  }
  if (days === 1) {
    return `明日 ${time}`;
  }
  return `${at.toLocaleDateString(LOCALE, { month: "numeric", day: "numeric" })} ${time}`;
}

/**
 * 読み取りの失敗を、誰が見ても次にすることが分かる文にする。家族のだれもが見る画面なので、まず全員に向けた文を書き、
 * サーバーを管理する人が直すことは改行して続ける (表示する側は改行を保つ)。API の detail は英語で内部の用語を含むので出さない
 * (開発者はブラウザの開発ツールで応答を見られる)。
 */
export function describeError(error: unknown): string {
  if (!(error instanceof ApiError)) {
    return "うまく表示できませんでした。画面を読み込み直してください。";
  }
  switch (error.status) {
    case 0:
      return "このサーバーから応答がありません。しばらくしても直らなければ、サーバーを管理している人に知らせてください。";
    case HTTP_NOT_FOUND:
      return "この洗濯機が見つかりません。画面を読み込み直してください。";
    case HTTP_BAD_GATEWAY:
    case HTTP_GATEWAY_TIMEOUT:
      return "Panasonic のサービスから洗濯機の様子を受け取れませんでした。しばらく待ってから、もう一度お試しください。";
    case HTTP_INTERNAL_SERVER_ERROR:
      return "サーバーで問題が起きています (Panasonic のアカウントにログインできないときなど)。サーバーを管理している人に知らせてください。\n管理する人へ: 原因は API の応答の detail にあります。ログインを拒否されたときは、サーバーに渡した ID とパスワード (CUBLE_USER_ID・CUBLE_PASSWORD) を確かめ、直したらサーバーを起動し直してください。";
    case HTTP_SERVICE_UNAVAILABLE:
      return "Panasonic のアカウントへのログインに失敗したので、しばらく試すのを控えています。しばらく待ってから、もう一度お試しください。";
    default:
      return "うまく表示できませんでした。画面を読み込み直してください。";
  }
}
