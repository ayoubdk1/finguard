import type { HeldTransferPayload } from '../utils/apiErrors'
import { formatMinorAmount } from '../utils/currency'

interface HeldTransferBannerProps {
  hold: HeldTransferPayload
  locale?: string
  onDismiss?: () => void
}

export function HeldTransferBanner({
  hold,
  locale = 'en-US',
  onDismiss,
}: HeldTransferBannerProps) {
  const formattedAmount =
    typeof hold.amount_cents === 'number' && hold.currency
      ? formatMinorAmount(hold.amount_cents, hold.currency, locale)
      : null

  return (
    <div role="status" aria-live="polite" className="held-transfer-banner">
      <div className="held-transfer-banner-row">
        <div>
          <p className="held-transfer-title">
            Transfer held for review
            {hold.hold_type ? ` (${hold.hold_type})` : ''}
          </p>
          <p className="held-transfer-meta">
            Reference: <code>{hold.hold_id}</code>
            {formattedAmount ? ` ? ${formattedAmount}` : ''}
          </p>
          {hold.reason ? (
            <p className="held-transfer-meta">{hold.reason}</p>
          ) : null}
        </div>
        {onDismiss ? (
          <button type="button" onClick={onDismiss} className="secondary-button">
            Dismiss
          </button>
        ) : null}
      </div>
    </div>
  )
}
