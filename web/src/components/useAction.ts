import { useCallback, useEffect, useRef, useState } from "react";

import { describeActionError } from "@/lib/terms";

export interface ActionState {
  /** 送信中。この間の `run` は何もせずに false を返す (ボタンの連打や Enter での二重送信を防ぐ)。 */
  busy: boolean;
  /** 直近の失敗。次に送り始めると消える。 */
  error: string | null;
  /** `send` を送る。成功したら true。画面を閉じた後に届いた結果は反映せず、成功しても false を返す (呼び出し元が後の処理をしないように)。 */
  run: (send: () => Promise<unknown>) => Promise<boolean>;
  clearError: () => void;
}

/** 状態を変える要求 (運転の操作・設定の変更) を送る。 */
export function useAction(): ActionState {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // state の更新は描画まで反映されないので、二重送信の判定は ref で行う。
  const pending = useRef<boolean>(false);
  const mounted = useRef<boolean>(true);
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);

  const run = useCallback(async (send: () => Promise<unknown>) => {
    if (pending.current) {
      return false;
    }
    pending.current = true;
    setBusy(true);
    setError(null);
    try {
      await send();
      return mounted.current;
    } catch (cause) {
      if (mounted.current) {
        setError(describeActionError(cause));
      }
      return false;
    } finally {
      pending.current = false;
      if (mounted.current) {
        setBusy(false);
      }
    }
  }, []);

  const clearError = useCallback(() => setError(null), []);
  return { busy, error, run, clearError };
}
