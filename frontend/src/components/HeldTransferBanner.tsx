import type { HeldTransferPayload } from "../utils/apiErrors";
import { formatMinorAmount } from "../utils/currency";

interface HeldTransferBannerProps {
  hold: HeldTransferPayload;
  locale?: string;
  onDismiss?: () => void;
}

export function HeldTransferBanner({
  hold,
  locale = "en-US",
  onDismiss,
}: HeldTransferBannerProps) {
  const formattedAmount =
    typeof hold.amount_cents === "number" && hold.currency
      ? formatMinorAmount(hold.amount_cents, hold.currency, locale)
      : null;

  return (
    <div
      role="status"
      aria-live="polite"
      className="rounded-lg border border-amber-300 bg-amber-50 p-4 text-amber-950"
    >
      <div className="flex items-start justify-between gap-3">
        <div>
          <p className="font-semibold">
            Transfer held for review
            {hold.hold_type ? ` (${hold.hold_type})` : ""}
          </p>
          <p className="mt-1 text-sm">
            Reference: <code className="font-mono">{hold.hold_id}</code>
            {formattedAmount ? ` ? ${formattedAmount}` : ""}
          </p>
          {hold.reason ? (
            <p className="mt-1 text-sm text-amber-900">{hold.reason}</p>
          ) : null}
        </div>
        {onDismiss ? (
          <button
            type="button"
            onClick={onDismiss}
            className="rounded px-2 py-1 text-xs font-medium text-amber-900 hover:bg-amber-100"
          >
            Dismiss
          </button>
        ) : null}
      </div>
    </div>
  );
}
