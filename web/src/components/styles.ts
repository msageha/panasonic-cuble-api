/**
 * 操作の画面で共通に使う見た目。指で押しやすいよう、ボタンの高さを 44px 以上にする。処理中のボタンは disabled にせず
 * aria-disabled にする (disabled にするとフォーカスが外れ、キーボードで操作を続けられなくなる)。
 */
const BUTTON_BASE =
  "flex min-h-11 items-center justify-center gap-2 rounded-xl px-4 font-medium focus-visible:outline-2 focus-visible:outline-offset-2 aria-disabled:cursor-not-allowed aria-disabled:opacity-60";

export const PRIMARY_BUTTON_CLASS = `${BUTTON_BASE} bg-sky-700 text-white hover:not-aria-disabled:bg-sky-800 focus-visible:outline-sky-600 dark:bg-sky-500 dark:text-slate-950 dark:hover:not-aria-disabled:bg-sky-400`;

export const SECONDARY_BUTTON_CLASS = `${BUTTON_BASE} bg-slate-100 text-slate-800 hover:not-aria-disabled:bg-slate-200 focus-visible:outline-sky-600 dark:bg-slate-800 dark:text-slate-100 dark:hover:not-aria-disabled:bg-slate-700`;

/** 灰色の枠 (bg-slate-100) の中に置くボタン。SECONDARY_BUTTON_CLASS では枠と同じ色になって見えないため。 */
export const SECONDARY_ON_PANEL_BUTTON_CLASS = `${BUTTON_BASE} bg-white text-slate-800 shadow-sm hover:not-aria-disabled:bg-slate-50 focus-visible:outline-sky-600 dark:bg-slate-900 dark:text-slate-100 dark:hover:not-aria-disabled:bg-slate-950`;

export const DANGER_BUTTON_CLASS = `${BUTTON_BASE} bg-red-700 text-white hover:not-aria-disabled:bg-red-800 focus-visible:outline-red-600 dark:bg-red-500 dark:text-slate-950 dark:hover:not-aria-disabled:bg-red-400`;

export const FIELD_CLASS =
  "min-h-11 w-full rounded-lg border border-slate-300 bg-white px-3 focus-visible:outline-2 focus-visible:outline-sky-600 dark:border-slate-600 dark:bg-slate-950";

export const LABEL_CLASS = "font-medium";

export const HINT_CLASS = "text-slate-600 text-sm dark:text-slate-300";

export const CARD_CLASS = "rounded-2xl bg-white p-4 shadow-sm sm:p-5 dark:bg-slate-900";

export const ERROR_CLASS =
  "rounded-xl bg-red-100 px-4 py-3 text-red-900 dark:bg-red-950 dark:text-red-200";
