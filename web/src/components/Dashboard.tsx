import { type ReactNode, useCallback, useEffect, useRef, useState } from "react";

import { type Appliance, getAppliances } from "@/api/generated";
import { MyHomePanel } from "@/components/MyHomePanel";
import { NoticesPanel } from "@/components/NoticesPanel";
import { OperationPanel } from "@/components/OperationPanel";
import { PropertiesPanel } from "@/components/PropertiesPanel";
import { Spinner } from "@/components/Spinner";
import { Alerts, StatusPanel, SupplyPanel } from "@/components/StatusPanel";
import { useApplianceStatus } from "@/components/useApplianceStatus";
import { useCourses } from "@/components/useCourses";
import { describeError, formatClock, STATE_LABELS, timeAfter } from "@/lib/terms";

const REFRESH_BUTTON_CLASS =
  "flex min-h-11 shrink-0 items-center gap-2 rounded-full bg-white px-4 font-medium text-slate-700 shadow-sm hover:not-aria-disabled:bg-slate-100 aria-disabled:cursor-wait focus-visible:outline-2 focus-visible:outline-sky-600 dark:bg-slate-900 dark:text-slate-300 dark:hover:not-aria-disabled:bg-slate-800";

function ErrorMessage({
  message,
  onRetry,
  retrying = false,
}: {
  message: string;
  onRetry?: () => void;
  /** 読み直している途中か。途中もボタンを残し、押したボタンからフォーカスが外れないようにする。 */
  retrying?: boolean;
}) {
  return (
    <div
      className="flex flex-wrap items-center justify-between gap-3 rounded-xl bg-red-100 px-4 py-3 text-red-900 dark:bg-red-950 dark:text-red-200"
      role="alert"
    >
      <p className="whitespace-pre-line">{message}</p>
      {onRetry !== undefined && (
        <button
          aria-disabled={retrying || undefined}
          className="flex min-h-11 items-center gap-2 rounded-lg bg-white/70 px-4 font-medium hover:not-aria-disabled:bg-white aria-disabled:cursor-wait focus-visible:outline-2 focus-visible:outline-red-700 dark:bg-red-900 dark:hover:not-aria-disabled:bg-red-800"
          onClick={() => {
            if (!retrying) {
              onRetry();
            }
          }}
          type="button"
        >
          {retrying ? <Spinner /> : null}
          読み直す
        </button>
      )}
    </div>
  );
}

/** 初めて状態を読めるまでの間、カードの場所を確保しておく (読めた後にレイアウトがずれないように)。 */
function Placeholder() {
  return (
    <div aria-hidden="true" className="grid gap-4 motion-safe:animate-pulse lg:grid-cols-2">
      <div className="h-72 rounded-2xl bg-slate-200 dark:bg-slate-800" />
      <div className="h-72 rounded-2xl bg-slate-200 dark:bg-slate-800" />
    </div>
  );
}

function RefreshIcon() {
  return (
    <svg
      aria-hidden="true"
      className="size-4"
      fill="none"
      stroke="currentColor"
      strokeLinecap="round"
      strokeLinejoin="round"
      strokeWidth="2"
      viewBox="0 0 24 24"
    >
      <path d="M21 12a9 9 0 1 1-2.64-6.36M21 3v6h-6" />
    </svg>
  );
}

function Header({
  title,
  subtitle,
  action,
}: {
  title: string;
  /** 見出しの下に「・」で区切って並べる補足。文字を大きくして折り返すときは、なるべく区切りの位置で折り返す。 */
  subtitle: string[];
  action?: ReactNode;
}) {
  return (
    // 名前が長いときや文字を大きくしたときは、名前を省略せずに折り返し、ボタンを次の行へ回す。
    <header className="flex flex-wrap items-center justify-between gap-3">
      <div className="min-w-0">
        <h1 className="font-bold text-2xl wrap-anywhere">{title}</h1>
        <p className="text-slate-600 text-sm dark:text-slate-300">
          {subtitle.map((part, index) => (
            // 区切りの位置で改行し、塊は幅に収まる限り途中で折り返さない (inline-block)。
            <span key={part}>
              {index > 0 && " ・ "}
              <span className="inline-block">{part}</span>
            </span>
          ))}
        </p>
      </div>
      {action}
    </header>
  );
}

const REFRESHING = "状態を読み直しています";
const READING_LIVE = "洗濯機から直接読んでいます";

/** 1 台の洗濯機の状態・自動投入・お知らせ。 */
function ApplianceView({ appliance }: { appliance: Appliance }) {
  const { status, error, updatedAt, loading, refresh } = useApplianceStatus(appliance.appliance_id);
  const courses = useCourses(appliance.appliance_id);
  // 読み上げに伝える、利用者が始めた読み直しの結果 (定期的な読み取りでは変えない)。
  const [announcement, setAnnouncement] = useState("");
  const updated = updatedAt === null ? [] : [`${formatClock(updatedAt)} に更新`];
  const firstLoad = status === null && error === null;
  const name = appliance.nickname || "洗濯機";

  // ほかのタブを見ていても分かるよう、タブの名前に終わる時刻の目安か運転の状態を出す。タブが隠れている間は
  // 読み直さないので、時間とともに古くなる残り時間や「明日」ではなく、変わらない時刻だけを出す。
  // 状態をまだ読めていないときは、前に表示した機器の状態を残さないよう、機器の名前だけにする。
  useEffect(() => {
    if (status === null || updatedAt === null) {
      document.title = name;
      return;
    }
    // 読み直せていない間は、前に読めた値をタブだけ見る人に今の様子だと思わせない。
    if (error !== null) {
      document.title = `更新できません ・ ${name}`;
      return;
    }
    const remaining = status.remaining_minutes;
    const summary =
      status.state === "running" && remaining !== null
        ? `${formatClock(timeAfter(updatedAt, remaining))} ごろ終了`
        : STATE_LABELS[status.state];
    document.title = `${summary} ・ ${name}`;
  }, [status, updatedAt, error, name]);

  const liveText = firstLoad ? "状態を読み込んでいます" : announcement;
  return (
    <>
      <Header
        action={
          <div className="flex flex-wrap gap-2">
            <button
              aria-disabled={loading || undefined}
              className={REFRESH_BUTTON_CLASS}
              title="クラウドが持つ状態ではなく、洗濯機から直接読みます。洗濯機と通信できないときは読めません"
              onClick={async () => {
                if (!loading) {
                  setAnnouncement(READING_LIVE);
                  const refreshed = await refresh(true);
                  setAnnouncement(
                    refreshed ? "洗濯機から直接読みました" : "洗濯機から直接読めませんでした",
                  );
                }
              }}
              type="button"
            >
              本体から読む
            </button>
            <button
              aria-disabled={loading || undefined}
              className={REFRESH_BUTTON_CLASS}
              title="最新の様子を読み直す"
              // 読み取り中は disabled にしない。フォーカスが外れ、キーボードで操作を続けられなくなる。
              onClick={async () => {
                if (!loading) {
                  setAnnouncement(REFRESHING);
                  const refreshed = await refresh();
                  setAnnouncement(
                    refreshed ? "状態を読み直しました" : "状態を読み直せませんでした",
                  );
                }
              }}
              type="button"
            >
              {loading ? <Spinner /> : <RefreshIcon />}
              更新
            </button>
          </div>
        }
        subtitle={[...updated, appliance.product_number]}
        title={name}
      />
      <p className="sr-only" role="status">
        {liveText}
      </p>
      {error !== null && <ErrorMessage message={error} />}
      {status !== null && <Alerts status={status} />}
      {status !== null && updatedAt !== null ? (
        <div className="grid grid-cols-1 items-start gap-4 lg:grid-cols-2">
          <StatusPanel status={status} updatedAt={updatedAt} />
          <div className="flex flex-col gap-4">
            <OperationPanel
              applianceId={appliance.appliance_id}
              courses={courses}
              onChanged={refresh}
              status={status}
            />
            <SupplyPanel applianceId={appliance.appliance_id} onChanged={refresh} status={status} />
          </div>
        </div>
      ) : null}
      {firstLoad ? <Placeholder /> : null}
      <MyHomePanel applianceId={appliance.appliance_id} courses={courses} />
      {/* お知らせは状態とは別に読むので、状態を読めないときも出す。 */}
      <NoticesPanel applianceId={appliance.appliance_id} />
      {status !== null && <PropertiesPanel properties={status.properties} />}
    </>
  );
}

/** 複数の洗濯機を登録しているときの切り替え。 */
function AppliancePicker({
  appliances,
  selectedId,
  onSelect,
}: {
  appliances: Appliance[];
  selectedId: string;
  onSelect: (applianceId: string) => void;
}) {
  return (
    <fieldset className="flex flex-wrap gap-2">
      <legend className="sr-only">表示する洗濯機</legend>
      {appliances.map((appliance) => (
        <button
          aria-pressed={appliance.appliance_id === selectedId}
          className="min-h-11 max-w-full rounded-full bg-white px-5 font-medium wrap-anywhere shadow-sm hover:bg-slate-100 focus-visible:outline-2 focus-visible:outline-sky-600 aria-pressed:bg-sky-700 aria-pressed:text-white dark:bg-slate-900 dark:hover:bg-slate-800 dark:aria-pressed:bg-sky-500 dark:aria-pressed:text-slate-950"
          key={appliance.appliance_id}
          onClick={() => onSelect(appliance.appliance_id)}
          type="button"
        >
          {appliance.nickname || appliance.product_number}
        </button>
      ))}
    </fieldset>
  );
}

type AppliancesState =
  | { state: "loading" }
  | { state: "loaded"; appliances: Appliance[] }
  | { state: "error"; message: string };

async function fetchAppliances(signal: AbortSignal): Promise<AppliancesState> {
  try {
    return { state: "loaded", appliances: await getAppliances({ signal }) };
  } catch (cause) {
    return { state: "error", message: describeError(cause) };
  }
}

export function Dashboard() {
  const [appliances, setAppliances] = useState<AppliancesState>({ state: "loading" });
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [retrying, setRetrying] = useState(false);
  // 再試行の結果の読み上げ。読み直すたびに空に戻すので、同じ理由で続けて失敗しても、そのたびに読み上げる。
  const [retryResult, setRetryResult] = useState("");
  // ページの本体へフォーカスを移す求め。読み込んだ一覧を描いた後に移す (先に移すと、前のエラーの文を読み上げる)。
  const [mainFocusRequest, setMainFocusRequest] = useState(0);
  const inFlight = useRef<AbortController | null>(null);
  const main = useRef<HTMLElement>(null);

  // 失敗の後の読み直しでは、失敗の表示と「読み直す」ボタンを残したまま読む。
  const load = useCallback(async (isRetry: boolean) => {
    inFlight.current?.abort();
    const controller = new AbortController();
    inFlight.current = controller;
    setRetrying(true);
    setRetryResult("");
    const result = await fetchAppliances(controller.signal);
    // 打ち切られたときは、より新しい読み込み (か、画面を閉じたこと) に任せる。
    if (controller.signal.aborted) {
      return;
    }
    setRetrying(false);
    // 「読み直す」ボタンは成功すると消えるので、押した人のフォーカスをページの本体へ移す。
    if (result.state === "loaded" && main.current?.contains(document.activeElement) === true) {
      setMainFocusRequest((request) => request + 1);
    }
    setAppliances(result);
    setRetryResult(result.state === "error" && isRetry ? "読み直せませんでした。" : "");
  }, []);

  useEffect(() => {
    load(false);
    return () => inFlight.current?.abort();
  }, [load]);

  useEffect(() => {
    if (mainFocusRequest > 0) {
      main.current?.focus();
    }
  }, [mainFocusRequest]);

  let body: ReactNode;
  if (appliances.state === "loaded" && appliances.appliances.length > 0) {
    const list = appliances.appliances;
    const selected = list.find((a) => a.appliance_id === selectedId) ?? list[0];
    body = selected !== undefined && (
      <>
        {/* 切り替えのボタンは、機器ごとに作り直す画面の外に置く (中に置くと、押したボタンごと作り直されてフォーカスが外れる)。 */}
        {list.length > 1 && (
          <AppliancePicker
            appliances={list}
            onSelect={setSelectedId}
            selectedId={selected.appliance_id}
          />
        )}
        <ApplianceView appliance={selected} key={selected.appliance_id} />
      </>
    );
  } else {
    body = (
      <>
        <Header subtitle={["Panasonic cuble"]} title="洗濯機" />
        {appliances.state === "loading" && (
          <>
            <p className="flex items-center gap-2 text-slate-600 dark:text-slate-300" role="status">
              <Spinner /> 読み込んでいます
            </p>
            <Placeholder />
          </>
        )}
        {appliances.state === "error" && (
          <>
            <ErrorMessage
              message={appliances.message}
              onRetry={() => load(true)}
              retrying={retrying}
            />
            <p className="sr-only" role="status">
              {retryResult}
            </p>
          </>
        )}
        {appliances.state === "loaded" && (
          <p className="rounded-2xl bg-white p-5 shadow-sm dark:bg-slate-900">
            Panasonic
            のアカウントに洗濯機が登録されていません。公式アプリ「スマホで洗濯」で洗濯機を登録してから、画面を読み込み直してください。
          </p>
        )}
      </>
    );
  }

  return (
    // viewport-fit=cover で画面の端まで描くので、ノッチやホームバーに重ならないよう safe area を余白に足す。
    <main
      ref={main}
      // 機器一覧を読み直せたときにフォーカスを移す先。読み上げの起点にするだけなので、枠は描かない。
      tabIndex={-1}
      className="mx-auto flex max-w-5xl flex-col gap-4 outline-none pt-[max(1.5rem,env(safe-area-inset-top))] pr-[max(0.75rem,env(safe-area-inset-right))] pb-[max(1.5rem,env(safe-area-inset-bottom))] pl-[max(0.75rem,env(safe-area-inset-left))] sm:pr-[max(1.5rem,env(safe-area-inset-right))] sm:pl-[max(1.5rem,env(safe-area-inset-left))]"
    >
      {body}
    </main>
  );
}
