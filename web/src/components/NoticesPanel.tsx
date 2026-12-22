import { useCallback, useEffect, useId, useRef, useState } from "react";

import { getAppliancesApplianceIdNotices, type Notice, type Notices } from "@/api/generated";
import { MarkReadButton } from "@/components/MarkReadButton";
import { Spinner } from "@/components/Spinner";
import { noticeBody, safeLink } from "@/lib/noticeBody";
import { formatDate } from "@/lib/terms";

const PAGE_SIZE = 10;

/** 本文を開く・リンク先を開く文字の操作。指で押しやすいよう、高さを 44px 以上にする。 */
const LINK_CLASS =
  "inline-flex min-h-11 cursor-pointer items-center text-sky-700 underline underline-offset-4 hover:text-sky-900 focus-visible:outline-2 focus-visible:outline-sky-600 dark:text-sky-300 dark:hover:text-sky-100";
/** 本文の文中のリンク。長い URL がそのまま文字になっていることが多いので、どこでも折り返す。 */
const INLINE_LINK_CLASS =
  "break-all text-sky-700 underline underline-offset-4 hover:text-sky-900 focus-visible:outline-2 focus-visible:outline-sky-600 dark:text-sky-300 dark:hover:text-sky-100";

/** 表示中のお知らせと、続きを読む位置。 */
interface NoticeList {
  notices: Notice[];
  total: number;
  /** 次に読む位置。 */
  nextOffset: number;
  hasMore: boolean;
  /**
   * 先頭から読み進める間に、お知らせの総数が変わった。クラウドは位置 (offset) でしか続きを返さないので、増減した分だけ
   * 読み飛ばしたり、新しく届いたものが表示に入らなかったりしうる。
   */
  totalChanged: boolean;
}

interface PageResult {
  list: NoticeList;
  /**
   * 読み込みを始めたボタンにフォーカスが残っていたときに移す先。足した先頭の項目の位置か、見出し。
   * 足せた項目が無くてもボタンが残るなら、ボタンに残す (null)。
   */
  focus: number | "heading" | null;
}

/** 表示中の一覧 `current` (まだ無ければ null) に、`offset` から読んだページを反映した結果を返す。 */
function applyPage(current: NoticeList | null, page: Notices, offset: number): PageResult {
  const shown = current?.notices ?? [];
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
  return {
    list: {
      notices: [...shown, ...added],
      total: page.total,
      nextOffset,
      hasMore,
      totalChanged: current !== null && (current.totalChanged || current.total !== page.total),
    },
    focus,
  };
}

/** 表示していないお知らせがありうるときに、そのことを伝える文。 */
function shortageMessage(list: NoticeList): string | null {
  // 総数に届かないまま、クラウドが続きを返さなくなった。
  if (!list.hasMore && list.nextOffset < list.total) {
    return list.notices.length === 0
      ? "お知らせを読み込めませんでした。"
      : "残りのお知らせを読み込めませんでした。";
  }
  if (list.totalChanged) {
    return "読み込む間にお知らせが増減したので、表示していないものがあるかもしれません。画面を読み込み直してください。";
  }
  return null;
}

/** `focus` は「さらに表示」で足した先頭の項目に付け、キーボードで続きをそのまま読めるようにする。 */
function NoticeItem({
  applianceId,
  notice,
  focus,
  onRead,
}: {
  applianceId: string;
  notice: Notice;
  focus: boolean;
  onRead: (id: string) => void;
}) {
  const ref = useRef<HTMLLIElement>(null);
  useEffect(() => {
    if (focus) {
      ref.current?.focus();
    }
  }, [focus]);
  const link = safeLink(notice.link_url);
  const body = notice.content_html === null ? [] : noticeBody(notice.content_html);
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
      <p className="mt-0.5 font-medium text-lg">
        {notice.read ? null : (
          <span className="mr-2 inline-block rounded-full bg-sky-100 px-2 align-middle font-medium text-sky-900 text-xs dark:bg-sky-900 dark:text-sky-100">
            未読
          </span>
        )}
        {headline}
      </p>
      {body.length > 0 && (
        <details className="group">
          <summary className={LINK_CLASS}>
            <span className="group-open:hidden">本文を読む</span>
            <span className="hidden group-open:inline">本文を閉じる</span>
          </summary>
          <p className="mt-1 whitespace-pre-line break-words text-slate-700 leading-relaxed dark:text-slate-200">
            {body.map((part) =>
              part.href === null ? (
                <span key={part.start}>{part.text}</span>
              ) : (
                <a
                  className={INLINE_LINK_CLASS}
                  href={part.href}
                  key={part.start}
                  rel="noopener noreferrer"
                  target="_blank"
                >
                  {part.text}
                  <span className="sr-only"> (新しいタブで開きます)</span>
                </a>
              ),
            )}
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
      {notice.read ? null : (
        <MarkReadButton
          applianceId={applianceId}
          notice={notice}
          onRead={(id, focused) => {
            onRead(id);
            // 押したボタンは既読にすると消えるので、フォーカスがまだボタンにあれば、失わないようそのお知らせの項目へ移す
            // (待つ間に利用者が移した先は奪わない)。
            if (focused) {
              ref.current?.focus();
            }
          }}
        />
      )}
    </li>
  );
}

/** アプリの「お知らせ」。PAGE_SIZE 件ずつ読み、続きは利用者が求めたときに読む。 */
export function NoticesPanel({ applianceId }: { applianceId: string }) {
  const [list, setList] = useState<NoticeList | null>(null);
  // 「さらに表示」で足した先頭の項目の位置。そこへフォーカスを移す。
  const [focusIndex, setFocusIndex] = useState<number | null>(null);
  // 見出しへフォーカスを移す求め。読み込んだ結果を描いた後に移す (先に移すと、前の件数を読み上げる)。
  const [headingFocusRequest, setHeadingFocusRequest] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  // この画面で既読にしたお知らせ。一覧とは別に持ち、既読にする前に読み始めた続きの読み込みが一覧を置き換えても、
  // 未読の表示に戻らないようにする。
  const [readIds, setReadIds] = useState<ReadonlySet<string>>(new Set());
  // 既読にできたことの読み上げ。ボタンが消えるので、結果を音声でも伝える。
  const [readMessage, setReadMessage] = useState("");
  const inFlight = useRef<AbortController | null>(null);
  const moreButton = useRef<HTMLButtonElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const headingId = useId();

  const load = useCallback(
    /** `current` (表示中の一覧。まだ無ければ null) の続きを読む。 */
    async (current: NoticeList | null) => {
      const offset = current?.nextOffset ?? 0;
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
        const result = applyPage(current, page, offset);
        setList(result.list);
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
          // 状態の読み取りも同じ原因 (ログインできない等) で失敗していれば、その案内が画面の上部に出る。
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
    load(null);
    return () => inFlight.current?.abort();
  }, [load]);

  useEffect(() => {
    if (headingFocusRequest > 0) {
      heading.current?.focus();
    }
  }, [headingFocusRequest]);

  const shortage = list === null ? null : shortageMessage(list);
  const hasMore = list?.hasMore === true;
  let buttonLabel = "もう一度読み込む";
  if (error === null && list !== null) {
    buttonLabel = `さらに表示 (残り ${list.total - list.nextOffset} 件)`;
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
        {list !== null && (
          <span className="ml-2 font-normal text-slate-500 text-sm dark:text-slate-400">
            {list.total} 件
          </span>
        )}
      </h2>
      {list?.total === 0 && (
        <p className="mt-3 text-slate-600 dark:text-slate-300">お知らせはありません。</p>
      )}
      {list !== null && list.notices.length > 0 && (
        <ul className="mt-1 divide-y divide-slate-200 dark:divide-slate-800">
          {list.notices.map((notice, index) => (
            <NoticeItem
              applianceId={applianceId}
              focus={index === focusIndex}
              key={notice.id}
              notice={readIds.has(notice.id) ? { ...notice, read: true } : notice}
              onRead={(id) => {
                setReadIds((current) => new Set(current).add(id));
                // 続けて既読にしても読み上げが変わるよう、どのお知らせかを含める。
                setReadMessage(`「${notice.summary || notice.title}」を既読にしました。`);
              }}
            />
          ))}
        </ul>
      )}
      {error !== null && (
        <p className="mt-3 text-red-800 dark:text-red-300" role="alert">
          {error}
        </p>
      )}
      {/* 読み込んだ結果で案内が出たときに読み上げる。案内が無いときから置いておかないと、出た時に読み上げられない。 */}
      <p className="sr-only" role="status">
        {readMessage}
      </p>
      <p aria-live="polite" className="sr-only">
        {error === null ? shortage : null}
      </p>
      {error === null && shortage !== null && (
        <p className="mt-3 text-slate-600 dark:text-slate-300">{shortage}</p>
      )}
      {loading && list === null && (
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
              load(list);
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
