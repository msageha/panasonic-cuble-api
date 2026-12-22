import { useCallback, useEffect, useRef, useState } from "react";

import { type ApplianceStatus, getAppliancesApplianceIdStatus } from "@/api/generated";
import { describeError } from "@/lib/terms";

/** 読むたびに API が Panasonic のクラウドへ問い合わせるので、残り時間 (分単位) を追える程度の間隔にする。 */
const POLL_INTERVAL_MS = 30_000;

export interface ApplianceStatusState {
  status: ApplianceStatus | null;
  /** 直近の読み取りの失敗。成功すると消える。失敗しても、前に読めた status は残す。 */
  error: string | null;
  /** status を読めた時刻。残り時間から終わる時刻を出す基準にする。 */
  updatedAt: Date | null;
  loading: boolean;
  /**
   * 読み直す。読めたら true、失敗したか、より新しい読み取りに打ち切られたら false。`live` なら、クラウドが持つ状態ではなく
   * 洗濯機から直接読む (クラウドが洗濯機と通信できないときは失敗する)。
   */
  refresh: (options?: { live: boolean }) => Promise<boolean>;
}

/**
 * 洗濯機の状態を、開いた時と、前に読み始めてから一定の間隔が過ぎた時に読み直す。タブが隠れている間は読まず、
 * 見えるようになった時に間隔が過ぎていれば読む。
 */
export function useApplianceStatus(applianceId: string): ApplianceStatusState {
  const [status, setStatus] = useState<ApplianceStatus | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [updatedAt, setUpdatedAt] = useState<Date | null>(null);
  const [loading, setLoading] = useState(false);
  const inFlight = useRef<AbortController | null>(null);
  // 最後に読み始めた時刻 (performance.now())。利用者が「更新」で読んだときも、次に読むまでの間隔をここから数える。
  const lastReadStartedAt = useRef(Number.NEGATIVE_INFINITY);

  const refresh = useCallback(
    async ({ live } = { live: false }) => {
      inFlight.current?.abort();
      const controller = new AbortController();
      inFlight.current = controller;
      lastReadStartedAt.current = performance.now();
      setLoading(true);
      try {
        const next = await getAppliancesApplianceIdStatus(
          applianceId,
          live ? { live } : undefined,
          {
            signal: controller.signal,
          },
        );
        // 応答を受け取った後に打ち切られたときは、より新しい読み取りの結果を上書きしない。
        if (controller.signal.aborted) {
          return false;
        }
        setStatus(next);
        setError(null);
        setUpdatedAt(new Date());
        return true;
      } catch (cause) {
        if (!controller.signal.aborted) {
          setError(describeError(cause));
        }
        return false;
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
    let timer: number | undefined;
    const poll = () => {
      window.clearTimeout(timer);
      if (document.hidden) {
        return;
      }
      // 読み取り中は打ち切らない (「更新」で始めた読み取りなら、その結果を読み上げるため)。
      if (
        inFlight.current === null &&
        performance.now() - lastReadStartedAt.current >= POLL_INTERVAL_MS
      ) {
        refresh();
      }
      // 読み取りが間隔より長く続いているときは、間隔の後に見直す。
      const untilNext = lastReadStartedAt.current + POLL_INTERVAL_MS - performance.now();
      timer = window.setTimeout(poll, untilNext > 0 ? untilNext : POLL_INTERVAL_MS);
    };
    poll();
    document.addEventListener("visibilitychange", poll);
    return () => {
      window.clearTimeout(timer);
      document.removeEventListener("visibilitychange", poll);
      // 打ち切った読み取りが終わるのを待たずに、次の effect がすぐ読み始められるようにする。
      inFlight.current?.abort();
      inFlight.current = null;
      lastReadStartedAt.current = Number.NEGATIVE_INFINITY;
    };
  }, [refresh]);

  return { status, error, updatedAt, loading, refresh };
}
