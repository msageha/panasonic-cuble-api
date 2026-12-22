import { useEffect, useState } from "react";

import { type Course, getAppliancesApplianceIdCourses } from "@/api/generated";
import { describeError } from "@/lib/terms";

export type CoursesState =
  | { state: "loading" }
  | { state: "loaded"; courses: Course[] }
  | { state: "error"; message: string };

/** 機種のコースを読む。機種のコースは変わらないので、画面を開いた時に 1 回だけ読む。 */
export function useCourses(applianceId: string): CoursesState {
  const [courses, setCourses] = useState<CoursesState>({ state: "loading" });
  useEffect(() => {
    const controller = new AbortController();
    getAppliancesApplianceIdCourses(applianceId, { signal: controller.signal })
      .then((result) => {
        if (!controller.signal.aborted) {
          setCourses({ state: "loaded", courses: result.courses });
        }
      })
      .catch((cause: unknown) => {
        if (!controller.signal.aborted) {
          setCourses({ state: "error", message: describeError(cause) });
        }
      });
    return () => controller.abort();
  }, [applianceId]);
  return courses;
}
