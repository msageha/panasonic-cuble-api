import type { PropertyValue } from "@/api/generated";

/** 機器が返したすべての property。要約に無い値を確かめるときのために、閉じた状態で置く。 */
export function PropertiesPanel({ properties }: { properties: PropertyValue[] }) {
  return (
    <details className="group rounded-2xl bg-white shadow-sm dark:bg-slate-900">
      <summary className="flex min-h-12 cursor-pointer list-none items-center justify-between gap-2 rounded-2xl px-4 font-bold text-lg focus-visible:outline-2 focus-visible:outline-sky-600 sm:px-5 [&::-webkit-details-marker]:hidden">
        <span>
          詳細データ
          <span className="ml-2 font-normal text-slate-500 text-sm dark:text-slate-400">
            {properties.length} 件
          </span>
        </span>
        <svg
          aria-hidden="true"
          className="size-5 text-slate-500 transition-transform group-open:rotate-180"
          fill="none"
          stroke="currentColor"
          strokeLinecap="round"
          strokeLinejoin="round"
          strokeWidth="2"
          viewBox="0 0 24 24"
        >
          <path d="m6 9 6 6 6-6" />
        </svg>
      </summary>
      <section
        aria-label="詳細データの表"
        className="overflow-x-auto px-4 pb-4 focus-visible:outline-2 focus-visible:outline-sky-600 sm:px-5"
        // biome-ignore lint/a11y/noNoninteractiveTabindex: 狭い画面で横にスクロールする表の中にはフォーカスできる要素が無いので、キーボードでスクロールできるよう領域をフォーカスできるようにする (WCAG 2.1.1)
        tabIndex={0}
      >
        <table className="w-full min-w-xl text-left text-sm">
          <thead className="text-slate-600 dark:text-slate-300">
            <tr>
              <th className="py-2 pr-3 font-medium" scope="col">
                番号
              </th>
              <th className="py-2 pr-3 font-medium" scope="col">
                名前
              </th>
              <th className="py-2 pr-3 font-medium" scope="col">
                値
              </th>
              <th className="py-2 font-medium" scope="col">
                意味
              </th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-200 dark:divide-slate-800">
            {properties.map((property) => (
              <tr key={property.id}>
                <td className="py-2 pr-3 font-mono tabular-nums">{property.id}</td>
                <td className="py-2 pr-3">{property.name || "—"}</td>
                <td className="break-all py-2 pr-3 font-mono">{property.value || "(空)"}</td>
                <td className="py-2">{property.label ?? "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>
    </details>
  );
}
