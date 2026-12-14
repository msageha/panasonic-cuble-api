import { useCallback, useEffect, useId, useRef, useState } from "react";

import { getAppliancesApplianceIdNotices, type Notice, type Notices } from "@/api/generated";
import { Spinner } from "@/components/Spinner";
import { formatDate } from "@/lib/terms";

const PAGE_SIZE = 10;

/** 本文を開く・リンク先を開く文字の操作。指で押しやすいよう、高さを 44px 以上にする。 */
const LINK_CLASS =
  "inline-flex min-h-11 cursor-pointer items-center text-sky-700 underline underline-offset-4 hover:text-sky-900 focus-visible:outline-2 focus-visible:outline-sky-600 dark:text-sky-300 dark:hover:text-sky-100";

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
const BLOCK_ELEMENTS =
  "address, article, aside, blockquote, dd, div, dl, dt, figcaption, figure, footer, h1, h2, h3, h4, h5, h6, header, hr, li, main, nav, ol, p, pre, section, table, tr, ul";
/** 表のセルは、同じ行の隣のセルと区切る。 */
const CELL_ELEMENTS = "td, th";
/** HTML が空白として扱う文字の並び (全角スペースは含まない)。 */
const HTML_WHITESPACE = /[ \t\n\r\f]+/gu;
/** 行の端にある HTML の空白。段落の先頭の全角スペース (字下げ) は残す。 */
const LINE_EDGE_WHITESPACE = /^[ \t]+|[ \t]+$/gu;
/** 画面に表示されない要素。中身を本文に含めない。 */
const HIDDEN_ELEMENTS = "script, style, template, noscript";

/**
 * お知らせの本文の HTML をプレーンテキストにする。HTML はクラウドが返す値なので、画面の DOM には入れない
 * (DOMParser で作った文書はスクリプトを実行せず、画像なども読み込まない)。
 */
function plainText(html: string): string {
  const document_ = new DOMParser().parseFromString(html, "text/html");
  // ソースの改行やインデントは、ブラウザでは空白 1 つとして描かれるので、そのとおりにまとめる。
  // 改行は、下で段落と <br> の位置にだけ入れる。全角スペースは HTML の空白ではないので残す。
  const walker = document_.createTreeWalker(document_.body, NodeFilter.SHOW_TEXT);
  for (let node = walker.nextNode(); node !== null; node = walker.nextNode()) {
    node.textContent = (node.textContent ?? "").replaceAll(HTML_WHITESPACE, " ");
  }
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
  return (document_.body.textContent ?? "")
    .split("\n")
    .map((line) => line.replaceAll(LINE_EDGE_WHITESPACE, ""))
    .join("\n")
    .replaceAll(/\n{3,}/gu, "\n\n")
    .replaceAll(/^\n+|\n+$/gu, "");
}

interface PageResult {
  /** 表示する一覧。 */
  notices: Notice[];
  /** 次に読む位置。 */
  nextOffset: number;
  hasMore: boolean;
  /**
   * 読み込みを始めたボタンにフォーカスが残っていたときに移す先。足した先頭の項目の位置か、見出し。
   * 足せた項目が無くてもボタンが残るなら、ボタンに残す (null)。
   */
  focus: number | "heading" | null;
}

/** 表示中の一覧 `shown` に、`offset` から読んだページを反映した結果を返す。 */
function applyPage(shown: Notice[], page: Notices, offset: number): PageResult {
  // 読む間にお知らせが増えると、前に読んだものが次のページにずれて来るので、id で重複を除く (同じページの中も)。
  const ids = new Set(shown.map((notice) => notice.id));
  const added: Notice[] = [];
  for (const notice of page.notices) {
    if (!ids.has(notice.id)) {
      ids.add(notice.id);
      added.push(notice);
    }
  }
  // 重複を除くと表示の件数とずれるので、次に読む位置は読んだ件数で進める。
  const nextOffset = offset + page.notices.length;
  // API の limit は上限で、少なく返ることもあるので、読んだ件数が総数に届くまで続ける。空のページが返ったら、
  // 総数と実際の件数が食い違っているので止める (同じページを読み続けない)。
  const hasMore = page.notices.length > 0 && nextOffset < page.total;
  let focus: PageResult["focus"] = null;
  if (added.length > 0) {
    focus = shown.length;
  } else if (!hasMore) {
    focus = "heading";
  }
  return { notices: [...shown, ...added], nextOffset, hasMore, focus };
}

/** 総数に届かないまま、クラウドが続きを返さなくなったときに、読めなかった分があることを伝える文。 */
function shortageMessage({
  total,
  hasMore,
  nextOffset,
  shown,
}: {
  total: number | null;
  hasMore: boolean;
  nextOffset: number;
  shown: number;
}): string | null {
  if (total === null || hasMore || nextOffset >= total) {
    return null;
  }
  return shown === 0
    ? "お知らせを読み込めませんでした。"
    : "残りのお知らせを読み込めませんでした。";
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
  const published = notice.published_at === null ? null : formatDate(new Date(notice.published_at));
  const hasSummary = notice.summary !== "";
  const headline = hasSummary ? notice.summary : notice.title;
  return (
    <li
      className="py-3 focus-visible:outline-2 focus-visible:outline-sky-600"
      ref={ref}
      tabIndex={-1}
    >
      {/* 題名は「パナソニックからのお知らせ」のように同じものが続くので、概要があれば概要を主にする。 */}
      {(hasSummary || published !== null) && (
        <p className="text-slate-600 text-sm dark:text-slate-300">
          {[hasSummary ? notice.title : null, published]
            .filter((part) => part !== null)
            .join(" ・ ")}
        </p>
      )}
      <p className="mt-0.5 font-medium text-lg">{headline}</p>
      {body !== "" && (
        <details className="group">
          <summary className={LINK_CLASS}>
            <span className="group-open:hidden">本文を読む</span>
            <span className="hidden group-open:inline">本文を閉じる</span>
          </summary>
          <p className="mt-1 whitespace-pre-line break-words text-slate-700 leading-relaxed dark:text-slate-200">
            {body}
          </p>
        </details>
      )}
      {link !== null && (
        <a className={LINK_CLASS} href={link} rel="noopener noreferrer" target="_blank">
          詳しく見る
          {/* リンクの一覧で読み上げたときも、どのお知らせのリンクかと、新しいタブで開くことが分かるように。 */}
          <span className="sr-only">: {headline} (新しいタブで開きます)</span>
        </a>
      )}
    </li>
  );
}

/** アプリの「お知らせ」。PAGE_SIZE 件ずつ読み、続きは利用者が求めたときに読む。 */
export function NoticesPanel({ applianceId }: { applianceId: string }) {
  const [notices, setNotices] = useState<Notice[]>([]);
  // 読み込みの中で、表示中の一覧から重複を除くために読む。一覧を変えるのは load だけで、state と同時に更新する。
  const shownNotices = useRef<Notice[]>([]);
  const [total, setTotal] = useState<number | null>(null);
  const [nextOffset, setNextOffset] = useState(0);
  const [hasMore, setHasMore] = useState(false);
  // 「さらに表示」で足した先頭の項目の位置。そこへフォーカスを移す。
  const [focusIndex, setFocusIndex] = useState<number | null>(null);
  // 見出しへフォーカスを移す求め。読み込んだ結果を描いた後に移す (先に移すと、前の件数を読み上げる)。
  const [headingFocusRequest, setHeadingFocusRequest] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const inFlight = useRef<AbortController | null>(null);
  const moreButton = useRef<HTMLButtonElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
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
        const result = applyPage(shownNotices.current, page, offset);
        shownNotices.current = result.notices;
        setNotices(result.notices);
        setNextOffset(result.nextOffset);
        setHasMore(result.hasMore);
        setTotal(page.total);
        setError(null);
        // 押したボタンにフォーカスが残っているときだけ移す (待つ間に利用者が移した先は奪わない)。
        if (document.activeElement === moreButton.current) {
          if (result.focus === "heading") {
            setHeadingFocusRequest((request) => request + 1);
          } else {
            setFocusIndex(result.focus);
          }
        }
      } catch {
        if (!controller.signal.aborted) {
          // 状態の読み取りも同じ原因 (ログインが切れた等) で失敗していれば、その案内が画面の上部に出る。
          // 同じ長い案内を 2 度出さないよう、ここでは短く言う。
          setError("お知らせを読み込めませんでした。");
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

  useEffect(() => {
    if (headingFocusRequest > 0) {
      heading.current?.focus();
    }
  }, [headingFocusRequest]);

  const shortage = shortageMessage({ total, hasMore, nextOffset, shown: notices.length });

  let buttonLabel = `さらに表示 (残り ${Math.max((total ?? 0) - nextOffset, 0)} 件)`;
  if (error !== null) {
    buttonLabel = "もう一度読み込む";
  }
  return (
    <section
      aria-labelledby={headingId}
      className="rounded-2xl bg-white p-4 shadow-sm sm:p-5 dark:bg-slate-900"
    >
      <h2
        className="font-bold text-lg focus-visible:outline-2 focus-visible:outline-sky-600"
        id={headingId}
        ref={heading}
        tabIndex={-1}
      >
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
        <p className="mt-3 text-red-800 dark:text-red-300" role="alert">
          {error}
        </p>
      )}
      {error === null && shortage !== null && (
        <p className="mt-3 text-slate-600 dark:text-slate-300">{shortage}</p>
      )}
      {loading && total === null && (
        <p className="mt-3 flex items-center gap-2 text-slate-600 dark:text-slate-300">
          <Spinner /> 読み込んでいます
        </p>
      )}
      {(hasMore || error !== null) && (
        <button
          aria-disabled={loading || undefined}
          className="mt-3 flex min-h-11 w-full items-center justify-center gap-2 rounded-xl bg-slate-100 font-medium hover:not-aria-disabled:bg-slate-200 aria-disabled:cursor-wait focus-visible:outline-2 focus-visible:outline-sky-600 dark:bg-slate-800 dark:hover:not-aria-disabled:bg-slate-700"
          onClick={() => {
            if (!loading) {
              load(nextOffset);
            }
          }}
          ref={moreButton}
          type="button"
        >
          {loading ? <Spinner /> : null}
          {buttonLabel}
        </button>
      )}
    </section>
  );
}
