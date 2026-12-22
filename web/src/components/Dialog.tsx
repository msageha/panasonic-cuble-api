import { type ReactNode, useEffect, useId, useRef } from "react";

/**
 * 入力や確認の画面。開いている間は背後を操作できないよう、モーダルの `<dialog>` で出す。
 * `busy` の間 (送信中) は Esc でも閉じない。送った要求の結果を見せる前に閉じると、届いたかが分からなくなるため。
 */
export function Dialog({
  open,
  title,
  busy = false,
  onClose,
  children,
}: {
  open: boolean;
  title: string;
  busy?: boolean;
  onClose: () => void;
  children: ReactNode;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  useEffect(() => {
    const dialog = ref.current;
    if (dialog === null) {
      return;
    }
    if (open && !dialog.open) {
      dialog.showModal();
    } else if (!open && dialog.open) {
      dialog.close();
    }
  }, [open]);
  return (
    <dialog
      aria-labelledby={titleId}
      className="m-auto w-[min(36rem,calc(100%-1.5rem))] rounded-2xl bg-white p-0 text-slate-900 shadow-xl backdrop:bg-slate-950/50 dark:bg-slate-900 dark:text-slate-100"
      onCancel={(event) => {
        if (busy) {
          event.preventDefault();
        }
      }}
      onClose={onClose}
      ref={ref}
    >
      <div className="flex flex-col gap-4 p-4 sm:p-5">
        <div className="flex items-start justify-between gap-2">
          <h2 className="font-bold text-lg" id={titleId}>
            {title}
          </h2>
          {/* 読み込みに失敗した画面にも戻る手段を残す (Esc を使えないタッチの環境でも閉じられるように)。 */}
          <button
            aria-disabled={busy || undefined}
            aria-label="閉じる"
            className="flex size-11 shrink-0 items-center justify-center rounded-full text-slate-600 hover:not-aria-disabled:bg-slate-100 focus-visible:outline-2 focus-visible:outline-sky-600 aria-disabled:cursor-not-allowed aria-disabled:opacity-60 dark:text-slate-300 dark:hover:not-aria-disabled:bg-slate-800"
            onClick={() => {
              if (!busy) {
                onClose();
              }
            }}
            type="button"
          >
            <svg
              aria-hidden="true"
              className="size-5"
              fill="none"
              stroke="currentColor"
              strokeLinecap="round"
              strokeWidth="2"
              viewBox="0 0 24 24"
            >
              <path d="M6 6l12 12M18 6L6 18" />
            </svg>
          </button>
        </div>
        {open ? children : null}
      </div>
    </dialog>
  );
}
