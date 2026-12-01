import { type FormEvent, useEffect, useState } from 'react'
import type { BeneficiaryItem, ScheduledTransferItem } from '../services/api'
import {
  cancelScheduledTransfer,
  createBeneficiary,
  createScheduledTransfer,
  listBeneficiaries,
} from '../services/api'
import { formatMinorAmount } from '../utils/currency'
import type { AccountSummary } from './AccountsPage'

interface TransfersPageProps {
  accounts: AccountSummary[]
  onOpenNewTransfer: () => void
}

export function TransfersPage({ accounts, onOpenNewTransfer }: TransfersPageProps) {
  const [beneficiaries, setBeneficiaries] = useState<BeneficiaryItem[]>([])
  const [benName, setBenName] = useState('')
  const [benIban, setBenIban] = useState('')
  const [benError, setBenError] = useState('')
  const [benMsg, setBenMsg] = useState('')

  const [sourceId, setSourceId] = useState(accounts[0]?.id ?? '')
  const [destId, setDestId] = useState(accounts[1]?.id ?? accounts[0]?.id ?? '')
  const [schedAmount, setSchedAmount] = useState('')
  const [schedDate, setSchedDate] = useState('')
  const [schedDesc, setSchedDesc] = useState('')
  const [schedError, setSchedError] = useState('')
  const [schedMsg, setSchedMsg] = useState('')
  const [scheduledItems, setScheduledItems] = useState<ScheduledTransferItem[]>([])

  useEffect(() => {
    let cancelled = false
    void (async () => {
      try {
        const list = await listBeneficiaries()
        if (!cancelled && Array.isArray(list)) {
          setBeneficiaries(list)
        }
      } catch {
        // Ignore initial load error if unauthenticated in test harness
      }
    })()
    return () => {
      cancelled = true
    }
  }, [])

  async function handleAddBeneficiary(e: FormEvent) {
    e.preventDefault()
    setBenError('')
    setBenMsg('')
    try {
      const created = await createBeneficiary({
        name: benName.trim(),
        account_number: benIban.trim(),
      })
      setBeneficiaries((prev) => [created, ...prev])
      setBenName('')
      setBenIban('')
      setBenMsg('Beneficiary saved.')
    } catch (err) {
      setBenError(err instanceof Error ? err.message : 'Unable to save beneficiary')
    }
  }

  async function handleScheduleTransfer(e: FormEvent) {
    e.preventDefault()
    setSchedError('')
    setSchedMsg('')
    const amountMinor = Number(schedAmount.trim())
    if (!Number.isSafeInteger(amountMinor) || amountMinor <= 0) {
      setSchedError('Amount must be a positive whole number in minor units.')
      return
    }
    if (!sourceId || !destId || sourceId === destId) {
      setSchedError('Select two different accounts.')
      return
    }
    if (!schedDate) {
      setSchedError('Select a future execution date.')
      return
    }
    try {
      const created = await createScheduledTransfer({
        source_account_id: sourceId,
        destination_account_id: destId,
        amount_cents: amountMinor,
        description: schedDesc.trim(),
        schedule_date: schedDate,
      })
      setScheduledItems((prev) => [created, ...prev])
      setSchedAmount('')
      setSchedDesc('')
      setSchedMsg('Scheduled transfer created.')
    } catch (err) {
      setSchedError(err instanceof Error ? err.message : 'Unable to schedule transfer')
    }
  }

  async function handleCancelScheduled(id: string) {
    setSchedError('')
    try {
      await cancelScheduledTransfer(id)
      setScheduledItems((prev) =>
        prev.map((item) => (item.id === id ? { ...item, status: 'CANCELLED' } : item)),
      )
    } catch (err) {
      setSchedError(err instanceof Error ? err.message : 'Unable to cancel scheduled transfer')
    }
  }

  const fromCurrency = accounts.find((a) => a.id === sourceId)?.currency ?? 'TND'

  return (
    <div className="security-grid">
      <section className="panel" aria-labelledby="sched-heading">
        <div className="panel-header">
          <div>
            <h2 id="sched-heading">Schedule a Transfer</h2>
            <p className="security-subtitle">
              Queue a future-dated transfer or launch an immediate payment.
            </p>
          </div>
          <button type="button" className="primary-button" onClick={onOpenNewTransfer}>
            + Immediate Transfer
          </button>
        </div>

        {schedError && <p className="security-alert-error" role="alert">{schedError}</p>}
        {schedMsg && <p className="security-alert-success" aria-live="polite">{schedMsg}</p>}

        <form onSubmit={handleScheduleTransfer} className="security-form">
          <div className="security-field">
            <label htmlFor="sched-from">From Account</label>
            <select
              id="sched-from"
              value={sourceId}
              onChange={(e) => setSourceId(e.target.value)}
            >
              {accounts.map((a) => (
                <option key={a.id} value={a.id}>
                  {a.name} ({a.currency})
                </option>
              ))}
            </select>
          </div>

          <div className="security-field">
            <label htmlFor="sched-to">To Account</label>
            <select
              id="sched-to"
              value={destId}
              onChange={(e) => setDestId(e.target.value)}
            >
              {accounts.map((a) => (
                <option key={a.id} value={a.id}>
                  {a.name} ({a.currency})
                </option>
              ))}
            </select>
          </div>

          <div className="security-field">
            <label htmlFor="sched-amount">Amount (minor units)</label>
            <input
              id="sched-amount"
              type="text"
              inputMode="numeric"
              placeholder="e.g., 10000"
              value={schedAmount}
              onChange={(e) => setSchedAmount(e.target.value)}
              required
            />
            {schedAmount.trim() && Number(schedAmount) > 0 && (
              <span className="security-subtitle">
                Equivalent: {formatMinorAmount(Number(schedAmount), fromCurrency)}
              </span>
            )}
          </div>

          <div className="security-field">
            <label htmlFor="sched-date">Execution Date</label>
            <input
              id="sched-date"
              type="date"
              value={schedDate}
              onChange={(e) => setSchedDate(e.target.value)}
              required
            />
          </div>

          <div className="security-field">
            <label htmlFor="sched-desc">Description</label>
            <input
              id="sched-desc"
              type="text"
              placeholder="Monthly rent or supplier invoice"
              value={schedDesc}
              onChange={(e) => setSchedDesc(e.target.value)}
            />
          </div>

          <div className="security-actions-row">
            <button type="submit" className="primary-button">Schedule Transfer</button>
          </div>
        </form>

        {scheduledItems.length > 0 && (
          <ul className="security-session-list" style={{ marginTop: '1rem' }}>
            {scheduledItems.map((item) => (
              <li key={item.id} className="security-session-item">
                <div className="security-session-meta">
                  <span className="security-session-device">
                    {formatMinorAmount(item.amount_cents, fromCurrency)} on {item.schedule_date}
                  </span>
                  <span className="security-session-sub">
                    Status: {item.status} {item.description ? `• ${item.description}` : ''}
                  </span>
                </div>
                {item.status === 'SCHEDULED' && (
                  <button
                    type="button"
                    className="danger-button"
                    onClick={() => void handleCancelScheduled(item.id)}
                  >
                    Cancel
                  </button>
                )}
              </li>
            ))}
          </ul>
        )}
      </section>

      <section className="panel" aria-labelledby="ben-heading">
        <div className="panel-header">
          <div>
            <h2 id="ben-heading">Saved Beneficiaries ({beneficiaries.length})</h2>
            <p className="security-subtitle">
              Register IBAN or account numbers for trusted recipients.
            </p>
          </div>
        </div>

        {benError && <p className="security-alert-error" role="alert">{benError}</p>}
        {benMsg && <p className="security-alert-success" aria-live="polite">{benMsg}</p>}

        <form onSubmit={handleAddBeneficiary} className="security-form">
          <div className="security-field">
            <label htmlFor="ben-name">Beneficiary Name</label>
            <input
              id="ben-name"
              type="text"
              placeholder="e.g., Tunis Logistics SARL"
              value={benName}
              onChange={(e) => setBenName(e.target.value)}
              required
            />
          </div>
          <div className="security-field">
            <label htmlFor="ben-iban">IBAN / Account Number</label>
            <input
              id="ben-iban"
              type="text"
              placeholder="TN59..."
              value={benIban}
              onChange={(e) => setBenIban(e.target.value)}
              minLength={15}
              maxLength={34}
              required
            />
          </div>
          <div className="security-actions-row">
            <button type="submit" className="primary-button">Save Beneficiary</button>
          </div>
        </form>

        <ul className="security-session-list" style={{ marginTop: '1rem' }}>
          {beneficiaries.map((b) => (
            <li key={b.id} className="security-session-item">
              <div className="security-session-meta">
                <span className="security-session-device">{b.name}</span>
                <span className="security-session-sub"><code>{b.account_number}</code></span>
              </div>
              <span className="panel-tag">{b.verified ? 'Verified' : 'Saved'}</span>
            </li>
          ))}
        </ul>
      </section>
    </div>
  )
}
