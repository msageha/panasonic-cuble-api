import { useCallback, useEffect, useId, useRef, useState } from "react";

import { getAppliancesApplianceIdNotices, type Notice } from "@/api/generated";
import { Spinner } from "@/components/Spinner";
import { describeError } from "@/lib/terms";

const PAGE_SIZE = 10;

/**
 * お知らせのリンクは Panasonic のクラウドが返す値なので、http(s) のものだけをリンクにする (javascript: などを開かせない)。
 * 元の文字列ではなく、検査した URL を返す (`https:example.com` のような文字列は、href ではこの画面からの相対パスになる)。
 */
function safeLink(url: string | null): string | null {
  if (url === null) {
    return null;
  }
  try {
    const parsed = new URL(url);
    return parsed.protocol === "https:" || parsed.protocol === "http:" ? parsed.href : null;
  } catch {
    return null;
  }
}

/** HTML の要素のうち、後ろで改行して読ませるもの。 */
const BLOCK_ELEMENTS = "p, div, li, h1, h2, h3, h4, h5, h6, tr";
/** 表のセルは、同じ行の隣のセルと区切る。 */
const CELL_ELEMENTS = "td, th";
/** 画面に表示されない要素。中身を本文に含めない。 */
const HIDDEN_ELEMENTS = "script, style, template, noscript";

/**
 * お知らせの本文の HTML をプレーンテキストにする。HTML はクラウドが返す値なので、画面の DOM には入れない
 * (DOMParser で作った文書はスクリプトを実行せず、画像なども読み込まない)。
 */
function plainText(html: string): string {
  const document_ = new DOMParser().parseFromString(html, "text/html");
  for (const hidden of document_.body.querySelectorAll(HIDDEN_ELEMENTS)) {
    hidden.remove();
  }
  for (const cell of document_.body.querySelectorAll(CELL_ELEMENTS)) {
    cell.append("\t");
  }
  for (const br of document_.body.querySelectorAll("br")) {
    br.replaceWith("\n");
  }
  for (const block of document_.body.querySelectorAll(BLOCK_ELEMENTS)) {
    block.append("\n");
  }
  return (document_.body.textContent ?? "").replaceAll(/\n{3,}/gu, "\n\n").trim();
}

/** `focus` は「さらに表示」で足した先頭の項目に付け、キーボードで続きをそのまま読めるようにする。 */
function NoticeItem({ notice, focus }: { notice: Notice; focus: boolean }) {
  const ref = useRef<HTMLLIElement>(null);
  useEffect(() => {
    if (focus) {
      ref.current?.focus();
    }
  }, [focus]);
  const link = safeLink(notice.link_url);
  const body = notice.content_html === null ? "" : plainText(notice.content_html);
  const published =
    notice.published_at === null ? null : new Date(notice.published_at).toLocaleDateString();
  const hasSummary = notice.summary !== "";
  return (
    <li
      className="flex gap-3 py-3 focus-visible:outline-2 focus-visible:outline-sky-600"
      ref={ref}
      tabIndex={-1}
    >
      <span
        aria-hidden="true"
        className={`mt-2 size-2 shrink-0 rounded-full ${notice.read ? "" : "bg-sky-600 dark:bg-sky-400"}`}
      />
      <div className="min-w-0 flex-1">
        {/* 題名は「パナソニックからのお知らせ」のように同じものが続くので、概要があれば概要を主にする。 */}
        {(hasSummary || published !== null) && (
          <p className="text-slate-500 text-xs dark:text-slate-400">
            {[hasSummary ? notice.title : null, published]
              .filter((part) => part !== null)
              .join(" ・ ")}
          </p>
        )}
        <p className="mt-0.5 font-medium">
          {!notice.read && <span className="sr-only">未読: </span>}
          {hasSummary ? notice.summary : notice.title}
        </p>
        {body !== "" && (
          <details className="mt-1 text-sm">
            <summary className="cursor-pointer text-sky-700 hover:text-sky-900 focus-visible:outline-2 focus-visible:outline-sky-600 dark:text-sky-300 dark:hover:text-sky-100">
              本文を読む
            </summary>
            <p className="mt-2 whitespace-pre-line break-words text-slate-700 dark:text-slate-200">
              {body}
            </p>
          </details>
        )}
        {link !== null && (
          <a
            className="mt-1 inline-block text-sky-700 text-sm underline underline-offset-2 hover:text-sky-900 dark:text-sky-300 dark:hover:text-sky-100"
            href={link}
            rel="noopener noreferrer"
            target="_blank"
          >
            詳しく見る
          </a>
        )}
      </div>
    </li>
  );
}

/** アプリの「お知らせ」。PAGE_SIZE 件ずつ読み、続きは利用者が求めたときに読む。 */
export function NoticesPanel({ applianceId }: { applianceId: string }) {
  const [notices, setNotices] = useState<Notice[]>([]);
  const [total, setTotal] = useState<number | null>(null);
  // 次に読む位置。読む間にお知らせが増えて重複を除くと表示の件数とずれるので、読んだ件数で進める。
  const [nextOffset, setNextOffset] = useState(0);
  // 「さらに表示」を押す前の件数。足した先頭の項目 (この位置) へフォーカスを移す。
  const [focusIndex, setFocusIndex] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const inFlight = useRef<AbortController | null>(null);
  const headingId = useId();

  const load = useCallback(
    async (offset: number) => {
      inFlight.current?.abort();
      const controller = new AbortController();
      inFlight.current = controller;
      setLoading(true);
      try {
        const page = await getAppliancesApplianceIdNotices(
          applianceId,
          { offset, limit: PAGE_SIZE },
          { signal: controller.signal },
        );
        if (controller.signal.aborted) {
          return;
        }
        // 読む間にお知らせが増えると、前に読んだものが次のページにずれて来るので、id で重複を除く。
        setNotices((current) => {
          const ids = new Set(current.map((notice) => notice.id));
          return [...current, ...page.notices.filter((notice) => !ids.has(notice.id))];
        });
        setNextOffset(offset + page.notices.length);
        setTotal(page.total);
        setError(null);
      } catch (cause) {
        if (!controller.signal.aborted) {
          setError(describeError(cause));
        }
      } finally {
        if (inFlight.current === controller) {
          inFlight.current = null;
          setLoading(false);
        }
      }
    },
    [applianceId],
  );

  useEffect(() => {
    load(0);
    return () => inFlight.current?.abort();
  }, [load]);

  const remaining = total === null ? 0 : total - nextOffset;
  return (
    <section
      aria-labelledby={headingId}
      className="rounded-2xl bg-white p-4 shadow-sm sm:p-5 dark:bg-slate-900"
    >
      <h2 className="font-bold text-lg" id={headingId}>
        お知らせ
        {total !== null && (
          <span className="ml-2 font-normal text-slate-500 text-sm dark:text-slate-400">
            {total} 件
          </span>
        )}
      </h2>
      {total === 0 && (
        <p className="mt-3 text-slate-600 dark:text-slate-300">お知らせはありません。</p>
      )}
      {notices.length > 0 && (
        <ul className="mt-1 divide-y divide-slate-200 dark:divide-slate-800">
          {notices.map((notice, index) => (
            <NoticeItem focus={index === focusIndex} key={notice.id} notice={notice} />
          ))}
        </ul>
      )}
      {error !== null && (
        <p className="mt-3 text-red-800 text-sm dark:text-red-300" role="alert">
          {error}
        </p>
      )}
      {loading && notices.length === 0 && (
        <p className="mt-3 flex items-center gap-2 text-slate-600 dark:text-slate-300">
          <Spinner /> 読み込んでいます
        </p>
      )}
      {/* 読めなかったときは、続きか最初のページを読み直せるようにする。 */}
      {(remaining > 0 || (error !== null && total === null)) && (
        <button
          aria-disabled={loading || undefined}
          className="mt-3 flex min-h-11 w-full items-center justify-center gap-2 rounded-xl bg-slate-100 font-medium text-sm hover:not-aria-disabled:bg-slate-200 aria-disabled:cursor-wait focus-visible:outline-2 focus-visible:outline-sky-600 dark:bg-slate-800 dark:hover:not-aria-disabled:bg-slate-700"
          onClick={() => {
            if (!loading) {
              if (total !== null) {
                setFocusIndex(notices.length);
              }
              load(nextOffset);
            }
          }}
          type="button"
        >
          {loading ? <Spinner /> : null}
          {total === null ? "読み直す" : `さらに表示 (残り ${remaining} 件)`}
        </button>
      )}
    </section>
  );
}
