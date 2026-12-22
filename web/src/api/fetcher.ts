/**
 * 応答が止まったときに、画面が待ち続けて操作を受け付けなくならないよう、どの要求にも期限を付ける。
 * API はクラウドの遅れをこれより短い期限で 504 にする (`api/src/api/routes.py`) ので、変えるときはそちらも合わせる。
 */
const REQUEST_TIMEOUT_MS = 30_000;
const HTTP_NO_CONTENT = 204;

/**
 * 成功の応答の本文を JSON として読む。本文の受信も期限で止まるので、本文が途中で止まった・途切れた応答と、
 * 空か JSON でない本文 (reverse proxy のエラーページなど、API 以外が返したもの) は、受け取った status の ApiError にする。
 */
async function readJsonBody(response: Response, signal: AbortSignal | undefined): Promise<unknown> {
  let text: string;
  try {
    text = await response.text();
  } catch (cause) {
    if (signal?.aborted === true) {
      throw cause;
    }
    throw new ApiError(`HTTP ${response.status} with an incomplete body`, {
      status: response.status,
      cause,
    });
  }
  try {
    return JSON.parse(text);
  } catch (cause) {
    throw new ApiError(`HTTP ${response.status} with a body that is not JSON`, {
      status: response.status,
      cause,
    });
  }
}

export class ApiError extends Error {
  /** API から応答を得られなかった失敗 (通信断・期限切れ) は、HTTP ステータスと区別して 0 で表す。 */
  readonly status: number;

  constructor(message: string, { status, ...options }: ErrorOptions & { status: number }) {
    super(message, options);
    this.name = "ApiError";
    this.status = status;
  }
}

/**
 * orval が生成する API の関数 (`generated.ts`) が要求を送る fetch。成功の応答の本文 (204 では undefined) を返す。失敗の応答と、本文が空か
 * JSON でないか途中で途切れた成功の応答は、その HTTP status の ApiError にする。
 * 呼び出し元の中断 (`init.signal`) と期限 (REQUEST_TIMEOUT_MS) の両方で止まる。呼び出し元が中断したときは fetch の
 * reject をそのまま投げ、応答の status を受け取れなかった失敗は status 0 の ApiError にする。
 * 中断か期限切れかは、fetch が投げる例外の種類ではなく signal の状態で決める (fetch が中断の理由を
 * AbortError に置き換えるブラウザがある)。AbortSignal.any は Safari 17.4 より前に無いので、自前で合成する。
 */
export async function fetcher<T>(url: string, init: RequestInit): Promise<T> {
  const signal = init.signal ?? undefined;
  const timeout = AbortSignal.timeout(REQUEST_TIMEOUT_MS);
  const controller = new AbortController();
  for (const source of signal === undefined ? [timeout] : [signal, timeout]) {
    if (source.aborted) {
      controller.abort(source.reason);
    }
    source.addEventListener("abort", () => controller.abort(source.reason), { once: true });
  }
  let response: Response;
  try {
    response = await fetch(url, { ...init, signal: controller.signal });
  } catch (cause) {
    if (signal?.aborted === true) {
      throw cause;
    }
    const message = cause instanceof Error ? cause.message : String(cause);
    throw new ApiError(`the API could not be reached: ${message}`, { status: 0, cause });
  }
  if (!response.ok) {
    // 本文は使わないので、受信を止める。
    controller.abort();
    throw new ApiError(`HTTP ${response.status}`, { status: response.status });
  }
  // 状態を変える API は 204 (本文なし) を返し、生成した関数の型も Promise<void> なので、本文を読まずに返す。
  if (response.status === HTTP_NO_CONTENT) {
    return undefined as T;
  }
  // 本文の形は API の OpenAPI から生成した呼び出し側の型 (T) に従う。
  return (await readJsonBody(response, signal)) as T;
}
