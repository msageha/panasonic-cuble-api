/**
 * API の呼び出し。`generated.ts` は、`mise run openapi-client` が API の OpenAPI から orval で生成する。
 */
import { getHealth } from "./generated";

/**
 * API が応答できるかを確かめる。reverse proxy など API 以外が JSON を返したときに成功と誤らないよう、
 * 本文が API の health の応答の形かを確かめ、違えば投げる。
 */
export async function checkHealth(signal: AbortSignal): Promise<void> {
  const body: unknown = await getHealth({ signal });
  if (typeof body !== "object" || body === null || !("status" in body) || body.status !== "ok") {
    throw new Error(`unexpected health response: ${JSON.stringify(body)}`);
  }
}
