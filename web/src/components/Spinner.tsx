/** 通信中を示す回転する円。色は親の文字色に合わせる。 */
export function Spinner() {
  return (
    <svg
      aria-hidden="true"
      className="size-4 motion-safe:animate-spin"
      fill="none"
      viewBox="0 0 24 24"
    >
      <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4" />
      <path
        className="opacity-75"
        d="M22 12a10 10 0 0 0-10-10"
        stroke="currentColor"
        strokeWidth="4"
      />
    </svg>
  );
}
