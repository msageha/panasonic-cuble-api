import { useCallback, useEffect, useRef, useState } from "react";

import {
  getAppliancesApplianceIdCoursesCourseCodeMyHomeCourses,
  type MyHomeCourse,
} from "@/api/generated";
import { describeError } from "@/lib/terms";

export type MyHomeCoursesState =
  | { state: "idle" }
  | { state: "loading" }
  /** `stale` は、読み直している間の前の一覧 (登録・変更・削除の前の内容のことがある)。 */
  | { state: "loaded"; code: string; courses: MyHomeCourse[]; stale: boolean }
  | { state: "error"; message: string };

/**
 * わが家流のコース `code` に登録したわが家流コースを読む。`code` が null なら読まない。
 * `reload` で読み直す (登録・変更・削除の後に)。
 */
export function useMyHomeCourses(
  applianceId: string,
  code: string | null,
): { courses: MyHomeCoursesState; reload: () => void } {
  const [courses, setCourses] = useState<MyHomeCoursesState>({ state: "idle" });
  const inFlight = useRef<AbortController | null>(null);

  const load = useCallback(() => {
    inFlight.current?.abort();
    if (code === null) {
      setCourses({ state: "idle" });
      return;
    }
    const controller = new AbortController();
    inFlight.current = controller;
    // 同じコースの読み直しの間は前の一覧を残し、一覧が消えて画面がずれないようにする。別のコースの一覧は残さない
    // (残すと、新しいコースに前のコースのわが家流コースを選べてしまう)。
    setCourses((current) =>
      current.state === "loaded" && current.code === code
        ? { ...current, stale: true }
        : { state: "loading" },
    );
    getAppliancesApplianceIdCoursesCourseCodeMyHomeCourses(applianceId, code, {
      signal: controller.signal,
    })
      .then((result) => {
        if (!controller.signal.aborted) {
          setCourses({ state: "loaded", code, courses: result.courses, stale: false });
        }
      })
      .catch((cause: unknown) => {
        if (!controller.signal.aborted) {
          setCourses({ state: "error", message: describeError(cause) });
        }
      });
  }, [applianceId, code]);

  useEffect(() => {
    load();
    return () => inFlight.current?.abort();
  }, [load]);

  return { courses, reload: load };
}
