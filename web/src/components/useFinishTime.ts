import { useCallback, useState } from "react";

import { checkFinish, earliestFinish, nextOccurrence, timeInputValue } from "@/lib/terms";

export interface FinishTimeState {
  /** `<input type="time">` の値 ("HH:MM")。 */
  value: string;
  /** 選んだ終わる日時。時刻を選んだ時点で、それより後で最も近いその時刻に決める。 */
  at: Date | null;
  /** 選べない時刻を送ろうとしたときのエラー。 */
  error: string | null;
  change: (value: string) => void;
  /** 選べる最も早い時刻を選び直す。 */
  reset: () => void;
  /** 送る前に確かめる。選べる時刻なら API に送る値を返し、選べなければエラーを出して null を返す。 */
  check: () => string | null;
}

/**
 * 予約の終わる時刻の入力。日付は時刻を選んだ時点で決めて保つ。送る時に決め直すと、画面を開いたまま選んだ時刻を
 * 過ぎたときに、画面に出していない翌日の同じ時刻を予約してしまうため。
 */
export function useFinishTime(leadMinutes: number): FinishTimeState {
  const [value, setValue] = useState(() => timeInputValue(earliestFinish(new Date(), leadMinutes)));
  const [at, setAt] = useState<Date | null>(() => earliestFinish(new Date(), leadMinutes));
  const [error, setError] = useState<string | null>(null);

  const change = useCallback((next: string) => {
    setValue(next);
    setAt(next === "" ? null : nextOccurrence(next, new Date()));
    setError(null);
  }, []);
  const reset = useCallback(() => {
    const earliest = earliestFinish(new Date(), leadMinutes);
    setValue(timeInputValue(earliest));
    setAt(earliest);
    setError(null);
  }, [leadMinutes]);
  const check = () => {
    const result = checkFinish(at, leadMinutes);
    if (result.error !== null) {
      setError(result.error);
      return null;
    }
    return result.finishAt;
  };
  return { value, at, error, change, reset, check };
}
