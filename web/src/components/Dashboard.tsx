import { type ReactNode, useCallback, useEffect, useRef, useState } from "react";

import { type Appliance, getAppliances } from "@/api/generated";
import { NoticesPanel } from "@/components/NoticesPanel";
import { PropertiesPanel } from "@/components/PropertiesPanel";
import { Spinner } from "@/components/Spinner";
import { Alerts, StatusPanel, SupplyPanel } from "@/components/StatusPanel";
import { useApplianceStatus } from "@/components/useApplianceStatus";
import { describeError, formatMinutes, STATE_LABELS } from "@/lib/terms";

const REFRESH_BUTTON_CLASS =
  "flex min-h-11 shrink-0 items-center gap-2 rounded-full bg-white px-4 font-medium text-slate-700 shadow-sm hover:not-aria-disabled:bg-slate-100 aria-disabled:cursor-wait focus-visible:outline-2 focus-visible:outline-sky-600 dark:bg-slate-900 dark:text-slate-300 dark:hover:not-aria-disabled:bg-slate-800";

function ErrorMessage({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (
    <div
      className="flex flex-wrap items-center justify-between gap-3 rounded-xl bg-red-100 px-4 py-3 text-red-900 dark:bg-red-950 dark:text-red-200"
      role="alert"
    >
      <p className="whitespace-pre-line">{message}</p>
      {onRetry !== undefined && (
        <button
          className="min-h-11 rounded-lg bg-white/70 px-4 font-medium hover:bg-white focus-visible:outline-2 focus-visible:outline-red-700 dark:bg-red-900 dark:hover:bg-red-800"
          onClick={onRetry}
          type="button"
        >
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
  /** 見出しの下に「・」で区切って並べる補足。文字を大きくして折り返すときも、それぞれの途中では折り返さない。 */
  subtitle: string[];
  action?: ReactNode;
}) {
  return (
    <header className="flex items-center justify-between gap-3">
      <div className="min-w-0">
        <h1 className="truncate font-bold text-2xl">{title}</h1>
        <p className="text-slate-600 text-sm dark:text-slate-300">
          {subtitle.map((part, index) => (
            // 区切りは折り返さない塊の外に置き、区切りの位置で改行できるようにする。
            <span key={part}>
              {index > 0 && " ・ "}
              <span className="whitespace-nowrap">{part}</span>
            </span>
          ))}
        </p>
      </div>
      {action}
    </header>
  );
}

const REFRESHING = "状態を読み直しています";

/** 1 台の洗濯機の状態・自動投入・お知らせ。 */
function ApplianceView({ appliance }: { appliance: Appliance }) {
  const { status, error, updatedAt, loading, refresh } = useApplianceStatus(appliance.appliance_id);
  // 読み上げに伝える、利用者が始めた読み直しの結果 (定期的な読み取りでは変えない)。
  const [announcement, setAnnouncement] = useState("");
  const updated =
    updatedAt === null
      ? []
      : [`${updatedAt.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })} に更新`];
  const firstLoad = status === null && error === null;
  const name = appliance.nickname || "洗濯機";

  // ほかのタブを見ていても分かるよう、タブの名前に残り時間か運転の状態を出す。
  useEffect(() => {
    if (status === null) {
      return;
    }
    const remaining = status.remaining_minutes;
    const summary =
      status.state === "running" && remaining !== null
        ? `残り ${formatMinutes(remaining)}`
        : STATE_LABELS[status.state];
    document.title = `${summary} ・ ${name}`;
  }, [status, name]);

  const liveText = firstLoad ? "状態を読み込んでいます" : announcement;
  return (
    <>
      <Header
        action={
          <button
            aria-disabled={loading || undefined}
            className={REFRESH_BUTTON_CLASS}
            title="最新の様子を読み直す"
            // 読み取り中は disabled にしない。フォーカスが外れ、キーボードで操作を続けられなくなる。
            onClick={async () => {
              if (!loading) {
                setAnnouncement(REFRESHING);
                const refreshed = await refresh();
                setAnnouncement(refreshed ? "状態を読み直しました" : "状態を読み直せませんでした");
              }
            }}
            type="button"
          >
            {loading ? <Spinner /> : <RefreshIcon />}
            更新
          </button>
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
          <SupplyPanel status={status} />
        </div>
      ) : null}
      {firstLoad ? <Placeholder /> : null}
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
          className="min-h-11 rounded-full bg-white px-5 font-medium shadow-sm hover:bg-slate-100 focus-visible:outline-2 focus-visible:outline-sky-600 aria-pressed:bg-sky-700 aria-pressed:text-white dark:bg-slate-900 dark:hover:bg-slate-800 dark:aria-pressed:bg-sky-500 dark:aria-pressed:text-slate-950"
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

export function Dashboard() {
  const [appliances, setAppliances] = useState<AppliancesState>({ state: "loading" });
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const inFlight = useRef<AbortController | null>(null);

  const load = useCallback(async () => {
    inFlight.current?.abort();
    const controller = new AbortController();
    inFlight.current = controller;
    setAppliances({ state: "loading" });
    try {
      const list = await getAppliances({ signal: controller.signal });
      if (!controller.signal.aborted) {
        setAppliances({ state: "loaded", appliances: list });
      }
    } catch (cause) {
      if (!controller.signal.aborted) {
        setAppliances({ state: "error", message: describeError(cause) });
      }
    }
  }, []);

  useEffect(() => {
    load();
    return () => inFlight.current?.abort();
  }, [load]);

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
        {appliances.state === "loading" && <Placeholder />}
        {appliances.state === "error" && (
          <ErrorMessage message={appliances.message} onRetry={load} />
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
      aria-busy={appliances.state === "loading" || undefined}
      className="mx-auto flex max-w-5xl flex-col gap-4 pt-[max(1.5rem,env(safe-area-inset-top))] pr-[max(0.75rem,env(safe-area-inset-right))] pb-[max(1.5rem,env(safe-area-inset-bottom))] pl-[max(0.75rem,env(safe-area-inset-left))] sm:pr-[max(1.5rem,env(safe-area-inset-right))] sm:pl-[max(1.5rem,env(safe-area-inset-left))]"
    >
      {body}
    </main>
  );
}
