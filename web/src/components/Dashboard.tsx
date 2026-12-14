import { useEffect, useState } from "react";

import { checkHealth } from "@/api/client";

type Health = { state: "loading" } | { state: "ok" } | { state: "error"; message: string };

function describe(health: Health): string {
  if (health.state === "loading") {
    return "API に接続しています…";
  }
  if (health.state === "ok") {
    return "API は応答しています";
  }
  return `API を呼び出せませんでした (${health.message})`;
}

export function Dashboard() {
  const [health, setHealth] = useState<Health>({ state: "loading" });

  useEffect(() => {
    const controller = new AbortController();
    checkHealth(controller.signal).then(
      () => setHealth({ state: "ok" }),
      (error: unknown) => {
        if (!controller.signal.aborted) {
          setHealth({
            state: "error",
            message: error instanceof Error ? error.message : String(error),
          });
        }
      },
    );
    return () => controller.abort();
  }, []);

  return (
    <main className="mx-auto max-w-xl p-6">
      <h1 className="font-bold text-xl">洗濯機 (Panasonic cuble)</h1>
      <p className="mt-4">{describe(health)}</p>
    </main>
  );
}
