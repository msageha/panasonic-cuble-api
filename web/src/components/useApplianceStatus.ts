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
  /** 読み直す。読めたら true、失敗したか、より新しい読み取りに打ち切られたら false。 */
  refresh: () => Promise<boolean>;
}

/** 洗濯機の状態を、開いた時・一定の間隔・タブが見えるようになった時に読み直す。タブが隠れている間は読まない。 */
export function useApplianceStatus(applianceId: string): ApplianceStatusState {
  const [status, setStatus] = useState<ApplianceStatus | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [updatedAt, setUpdatedAt] = useState<Date | null>(null);
  const [loading, setLoading] = useState(false);
  const inFlight = useRef<AbortController | null>(null);

  const refresh = useCallback(async () => {
    inFlight.current?.abort();
    const controller = new AbortController();
    inFlight.current = controller;
    setLoading(true);
    try {
      const next = await getAppliancesApplianceIdStatus(applianceId, {
        signal: controller.signal,
      });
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
  }, [applianceId]);

  useEffect(() => {
    const poll = () => {
      if (!document.hidden && inFlight.current === null) {
        refresh();
      }
    };
    poll();
    const timer = window.setInterval(poll, POLL_INTERVAL_MS);
    document.addEventListener("visibilitychange", poll);
    return () => {
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", poll);
      // 打ち切った読み取りが終わるのを待たずに、次の effect が読み始められるようにする。
      inFlight.current?.abort();
      inFlight.current = null;
    };
  }, [refresh]);

  return { status, error, updatedAt, loading, refresh };
}
