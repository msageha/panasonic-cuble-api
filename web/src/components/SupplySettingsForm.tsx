import { type SubmitEvent, useEffect, useId, useState } from "react";

import {
  type ApplianceStatus,
  getSupplyBrands,
  postAppliancesApplianceIdSupplySettings,
  type SupplyBrand,
  type SupplyBrands,
  type SupplyChoice,
  type SupplySettings,
  type SupplyStatus,
} from "@/api/generated";
import { Spinner } from "@/components/Spinner";
import {
  ERROR_CLASS,
  FIELD_CLASS,
  HINT_CLASS,
  LABEL_CLASS,
  PRIMARY_BUTTON_CLASS,
  SECONDARY_BUTTON_CLASS,
} from "@/components/styles";
import { useAction } from "@/components/useAction";
import { describeError } from "@/lib/terms";

/** 量を決められる銘柄 (「その他」) で選べる量 (ml)。API と同じ範囲。 */
const MIN_AMOUNT_ML = 3;
const MAX_AMOUNT_ML = 30;
/** 銘柄の選択で「今の銘柄のまま」を表す値。本体で選んだ銘柄は一覧に無いので、変えずに残せるようにする。 */
const KEEP = "";

interface SupplyChoiceState {
  brandId: string;
  /** 量を決められる銘柄の量 (ml)。入力の途中は空文字になりうる。 */
  amount: string;
}

function initialChoice(supply: SupplyStatus, brands: SupplyBrand[]): SupplyChoiceState {
  const brand = brands.find((candidate) => candidate.id === supply.brand_id);
  return {
    brandId: brand?.id ?? KEEP,
    amount: String(supply.amount_ml ?? brand?.amount_ml ?? ""),
  };
}

/**
 * 今の設定から変えた銘柄・量を、API に送る形にする。変えていなければ null。量を決められない銘柄は、銘柄が変わったときだけ送る。
 */
function changedChoice(
  choice: SupplyChoiceState,
  supply: SupplyStatus,
  brands: SupplyBrand[],
): SupplyChoice | null {
  const brand = brands.find((candidate) => candidate.id === choice.brandId);
  if (brand === undefined) {
    return null;
  }
  if (!brand.amount_adjustable) {
    return brand.id === supply.brand_id ? null : { brand_id: brand.id };
  }
  const amount = Number(choice.amount);
  if (brand.id === supply.brand_id && amount === supply.amount_ml) {
    return null;
  }
  return { brand_id: brand.id, amount_ml: amount };
}

function amountValid(choice: SupplyChoiceState, brands: SupplyBrand[]): boolean {
  const brand = brands.find((candidate) => candidate.id === choice.brandId);
  if (brand === undefined || !brand.amount_adjustable) {
    return true;
  }
  const amount = Number(choice.amount);
  return Number.isInteger(amount) && amount >= MIN_AMOUNT_ML && amount <= MAX_AMOUNT_ML;
}

function brandLabel(brand: SupplyBrand): string {
  return brand.amount_adjustable ? brand.name : `${brand.name} (${brand.amount_ml} ml)`;
}

/** 洗剤か柔軟剤の、銘柄と (「その他」のときの) 量の入力。 */
function SupplyFields({
  label,
  supply,
  brands,
  choice,
  onChange,
}: {
  label: string;
  supply: SupplyStatus;
  brands: SupplyBrand[];
  choice: SupplyChoiceState;
  onChange: (choice: SupplyChoiceState) => void;
}) {
  const brandFieldId = useId();
  const amountId = useId();
  const amountErrorId = useId();
  const brand = brands.find((candidate) => candidate.id === choice.brandId);
  const invalid = !amountValid(choice, brands);
  return (
    <fieldset className="flex flex-col gap-2 rounded-xl bg-slate-100 p-3 dark:bg-slate-800">
      <legend className="sr-only">{label}</legend>
      <label className={LABEL_CLASS} htmlFor={brandFieldId}>
        {label}の銘柄
      </label>
      <select
        className={FIELD_CLASS}
        id={brandFieldId}
        onChange={(event) => {
          const next = brands.find((candidate) => candidate.id === event.target.value);
          onChange({ brandId: event.target.value, amount: String(next?.amount_ml ?? "") });
        }}
        value={choice.brandId}
      >
        {supply.brand_id === null && (
          <option value={KEEP}>今の銘柄のまま ({supply.brand ?? "未設定"})</option>
        )}
        {brands.map((candidate) => (
          <option key={candidate.id} value={candidate.id}>
            {brandLabel(candidate)}
          </option>
        ))}
      </select>
      {brand?.amount_adjustable === true && (
        <>
          <label className={LABEL_CLASS} htmlFor={amountId}>
            1 回の量 (ml)
          </label>
          <input
            aria-describedby={amountErrorId}
            aria-invalid={invalid || undefined}
            className={`${FIELD_CLASS} max-w-32`}
            id={amountId}
            inputMode="numeric"
            max={MAX_AMOUNT_ML}
            min={MIN_AMOUNT_ML}
            onChange={(event) => onChange({ ...choice, amount: event.target.value })}
            required={true}
            type="number"
            value={choice.amount}
          />
          <span
            className={invalid ? "text-red-800 text-sm dark:text-red-300" : HINT_CLASS}
            id={amountErrorId}
          >
            {MIN_AMOUNT_ML}〜{MAX_AMOUNT_ML} ml の整数で入力してください。
          </span>
        </>
      )}
    </fieldset>
  );
}

type BrandsState =
  | { state: "loading" }
  | { state: "loaded"; brands: SupplyBrands }
  | { state: "error"; message: string };

/** 洗剤・柔軟剤の自動投入の銘柄と量、すすぎの回数を変える。 */
export function SupplySettingsForm({
  applianceId,
  status,
  onDone,
  onCancel,
  busyChanged,
}: {
  applianceId: string;
  status: ApplianceStatus;
  onDone: (message: string) => void;
  onCancel: () => void;
  busyChanged: (busy: boolean) => void;
}) {
  // 開いた時の設定を初期値と変更の判定の基準にする。開いている間に状態を読み直しても、入力を上書きしない。
  const [initial] = useState(status);
  const [brands, setBrands] = useState<BrandsState>({ state: "loading" });
  const [detergent, setDetergent] = useState<SupplyChoiceState | null>(null);
  const [softener, setSoftener] = useState<SupplyChoiceState | null>(null);
  const [rinse, setRinse] = useState<1 | 2 | null>(
    initial.rinse_times === 1 || initial.rinse_times === 2 ? initial.rinse_times : null,
  );
  const [formError, setFormError] = useState<string | null>(null);
  const action = useAction();
  useEffect(() => busyChanged(action.busy), [action.busy, busyChanged]);

  useEffect(() => {
    const controller = new AbortController();
    getSupplyBrands({ signal: controller.signal })
      .then((result) => {
        if (!controller.signal.aborted) {
          setBrands({ state: "loaded", brands: result });
          setDetergent(initialChoice(initial.detergent, result.detergents));
          setSoftener(initialChoice(initial.softener, result.softeners));
        }
      })
      .catch((cause: unknown) => {
        if (!controller.signal.aborted) {
          setBrands({ state: "error", message: describeError(cause) });
        }
      });
    return () => controller.abort();
  }, [initial]);

  if (brands.state === "error") {
    return <p className={ERROR_CLASS}>銘柄の一覧を読み込めませんでした。{brands.message}</p>;
  }
  if (brands.state === "loading" || detergent === null || softener === null) {
    return (
      <p className={`flex items-center gap-2 ${HINT_CLASS}`}>
        <Spinner /> 銘柄の一覧を読み込んでいます
      </p>
    );
  }
  const { detergents, softeners } = brands.brands;

  const submit = async (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!(amountValid(detergent, detergents) && amountValid(softener, softeners))) {
      setFormError("量を直してください。");
      return;
    }
    const body: SupplySettings = {
      detergent: changedChoice(detergent, initial.detergent, detergents),
      softener: changedChoice(softener, initial.softener, softeners),
      rinse_times: rinse !== null && rinse !== initial.rinse_times ? rinse : null,
    };
    if (body.detergent === null && body.softener === null && body.rinse_times === null) {
      setFormError("今の設定から変えた項目がありません。");
      return;
    }
    setFormError(null);
    const sent = await action.run(() => postAppliancesApplianceIdSupplySettings(applianceId, body));
    if (sent) {
      onDone("自動投入の設定を変えました。");
    }
  };

  return (
    <form className="flex flex-col gap-4" onSubmit={submit}>
      <SupplyFields
        brands={detergents}
        choice={detergent}
        label="洗剤"
        onChange={(next) => {
          setDetergent(next);
          setFormError(null);
        }}
        supply={initial.detergent}
      />
      <SupplyFields
        brands={softeners}
        choice={softener}
        label="柔軟剤"
        onChange={(next) => {
          setSoftener(next);
          setFormError(null);
        }}
        supply={initial.softener}
      />
      <fieldset className="flex flex-col gap-1">
        <legend className={LABEL_CLASS}>自動投入を使うときのすすぎ</legend>
        <div className="flex gap-4">
          {([1, 2] as const).map((times) => (
            <label className="flex min-h-11 items-center gap-2" key={times}>
              <input
                checked={rinse === times}
                name="rinse"
                onChange={() => {
                  setRinse(times);
                  setFormError(null);
                }}
                type="radio"
              />
              {times} 回
            </label>
          ))}
        </div>
      </fieldset>
      <p className={HINT_CLASS}>
        銘柄を変えると、投入の設定も変わります
        (「未設定」は手で入れる設定に、ほかの銘柄はその量で自動投入する設定に)。
      </p>
      {formError !== null && (
        <p className={ERROR_CLASS} role="alert">
          {formError}
        </p>
      )}
      {action.error !== null && (
        <p className={ERROR_CLASS} role="alert">
          {action.error}
        </p>
      )}
      <div className="flex flex-wrap justify-end gap-2">
        <button className={SECONDARY_BUTTON_CLASS} onClick={onCancel} type="button">
          やめる
        </button>
        <button
          aria-disabled={action.busy || undefined}
          className={PRIMARY_BUTTON_CLASS}
          type="submit"
        >
          {action.busy ? <Spinner /> : null}
          設定を変える
        </button>
      </div>
    </form>
  );
}
