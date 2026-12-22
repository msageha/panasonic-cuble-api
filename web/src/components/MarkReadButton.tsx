import { useRef } from "react";

import { type Notice, postAppliancesApplianceIdNoticesRead } from "@/api/generated";
import { Spinner } from "@/components/Spinner";
import { SECONDARY_BUTTON_CLASS } from "@/components/styles";
import { useAction } from "@/components/useAction";

/**
 * 未読のお知らせを既読にする。既読にできたら `onRead` で一覧に反映する (一覧を読み直すと、読み進めた位置が戻るため)。
 * `focused` は、既読にできた時にこのボタンにフォーカスが残っていたか (既読にするとボタンが消えるので、呼び出し元がフォーカスを移す)。
 */
export function MarkReadButton({
  applianceId,
  notice,
  onRead,
}: {
  applianceId: string;
  notice: Notice;
  onRead: (id: string, focused: boolean) => void;
}) {
  const action = useAction();
  const button = useRef<HTMLButtonElement>(null);
  return (
    <div className="mt-1 flex flex-col gap-1">
      <button
        aria-disabled={action.busy || undefined}
        className={`${SECONDARY_BUTTON_CLASS} self-start`}
        ref={button}
        onClick={async () => {
          const sent = await action.run(() =>
            postAppliancesApplianceIdNoticesRead(applianceId, { notice_id: notice.id }),
          );
          if (sent) {
            onRead(notice.id, document.activeElement === button.current);
          }
        }}
        type="button"
      >
        {action.busy ? <Spinner /> : null}
        既読にする
      </button>
      {action.error === null ? null : (
        <p className="text-red-800 text-sm dark:text-red-300" role="alert">
          {action.error}
        </p>
      )}
    </div>
  );
}
