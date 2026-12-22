import { useEffect, useState } from "react";

import { ApiError } from "@/api/fetcher";
import { getAppliancesApplianceIdRuns, type RunRange, type Runs } from "@/api/generated";
import { describeRunsError } from "@/lib/terms";

/** 記録は scrape の間隔 (分の単位) でしか増えないので、状態より長い間隔で読み直す。 */
const POLL_INTERVAL_MS = 60_000;

/** API に記録先 (Prometheus) が設定されていないときの応答。 */
const HTTP_NOT_FOUND = 404;

type Outcome = { runs: Runs } | { unavailable: true } | { error: string };

async function readRuns(
  applianceId: string,
  range: RunRange,
  signal: AbortSignal,
): Promise<Outcome> {
  try {
    return { runs: await getAppliancesApplianceIdRuns(applianceId, { range }, { signal }) };
  } catch (cause) {
    if (cause instanceof ApiError && cause.status === HTTP_NOT_FOUND) {
      return { unavailable: true };
    }
    return { error: describeRunsError(cause) };
  }
}

export interface RunsState {
  /** 今の range の記録。range を変えた後は、読めるまで null。 */
  runs: Runs | null;
  /** 今の range の直近の読み取りの失敗。成功すると消える。 */
  error: string | null;
  loading: boolean;
  /** API が記録を出せる (記録先が設定されている) か。最初の応答までは null。 */
  available: boolean | null;
}

/** range の記録を、開いた時・range を変えた時・一定の間隔・タブが見えるようになった時に読み直す。タブが隠れている間は読まない。 */
export function useRuns(applianceId: string, range: RunRange): RunsState {
  const [loaded, setLoaded] = useState<{ range: RunRange; runs: Runs } | null>(null);
  const [failed, setFailed] = useState<{ range: RunRange; error: string } | null>(null);
  const [loading, setLoading] = useState(false);
  const [available, setAvailable] = useState<boolean | null>(null);

  useEffect(() => {
    // range を変えた後や画面を閉じた後に、前の読み取りの結果で表示を上書きしない。
    let current: AbortController | null = null;
    const load = async () => {
      const controller = new AbortController();
      current = controller;
      setLoading(true);
      const outcome = await readRuns(applianceId, range, controller.signal);
      if (controller.signal.aborted) {
        return;
      }
      current = null;
      setLoading(false);
      // 記録を出せないと応答した後に、サーバーに記録先が設定されることがあるので、応答ごとに決め直す。
      setAvailable(!("unavailable" in outcome));
      if ("runs" in outcome) {
        setLoaded({ range, runs: outcome.runs });
        setFailed(null);
      } else if ("error" in outcome) {
        setFailed({ range, error: outcome.error });
      }
    };
    const poll = () => {
      if (!document.hidden && current === null) {
        load();
      }
    };
    load();
    const timer = window.setInterval(poll, POLL_INTERVAL_MS);
    document.addEventListener("visibilitychange", poll);
    return () => {
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", poll);
      current?.abort();
    };
  }, [applianceId, range]);

  return {
    // 前の range の記録を今の range のものと取り違えないよう、今の range のものだけを返す。
    runs: loaded?.range === range ? loaded.runs : null,
    error: failed?.range === range ? failed.error : null,
    loading,
    available,
  };
}
