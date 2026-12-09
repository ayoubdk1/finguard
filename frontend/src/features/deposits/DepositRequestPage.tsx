import { useState, type FormEvent } from 'react'
import { submitManualDepositRequest } from '../../services/api'

interface DepositAccountOption {
  id: string
  name: string
  currency: string
}

export function DepositRequestPage({ accounts }: { accounts: DepositAccountOption[] }) {
  const [accountId, setAccountId] = useState(accounts[0]?.id ?? '')
  const [amountCents, setAmountCents] = useState('')
  const [description, setDescription] = useState('')
  const [reason, setReason] = useState('')
  const [resultMsg, setResultMsg] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [submitting, setSubmitting] = useState(false)

  async function handleSubmit(e: FormEvent) {
    e.preventDefault()
    setError(null)
    setResultMsg(null)
    setSubmitting(true)
    try {
      const parsed = Number(amountCents)
      const res = await submitManualDepositRequest({
        account_id: accountId.trim(),
        amount_cents: parsed,
        description: description.trim() || undefined,
        reason: reason.trim(),
      })
      setResultMsg(`Manual deposit request ${res.id} submitted (${res.status})`)
      setAmountCents('')
      setDescription('')
      setReason('')
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to submit deposit request')
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <section className="panel">
      <div className="panel-header">
        <div>
          <h2>Manual Deposit Request</h2>
          <p>All manual deposits require four-eyes maker-checker approval.</p>
        </div>
      </div>

      {error && <div className="auth-error" role="alert">{error}</div>}
      {resultMsg && <div className="info-banner" role="status">{resultMsg}</div>}

      <form onSubmit={handleSubmit} style={{ display: 'flex', flexDirection: 'column', gap: '10px', maxWidth: '420px' }}>
        <label>
          Target Account
          {accounts.length > 0 ? (
            <select value={accountId} onChange={(e) => setAccountId(e.target.value)} required>
              {accounts.map((a) => (
                <option key={a.id} value={a.id}>{a.name} ({a.currency})</option>
              ))}
            </select>
          ) : (
            <input value={accountId} onChange={(e) => setAccountId(e.target.value)} placeholder="Account UUID" required />
          )}
        </label>
        <label>
          Amount (minor units)
          <input type="number" min={1} max={100000000} value={amountCents} onChange={(e) => setAmountCents(e.target.value)} required />
        </label>
        <label>
          Description
          <input value={description} onChange={(e) => setDescription(e.target.value)} placeholder="Wire reference" />
        </label>
        <label>
          Justification
          <input value={reason} onChange={(e) => setReason(e.target.value)} placeholder="Bank settlement confirmed" required />
        </label>
        <button type="submit" className="primary-button" disabled={submitting}>Submit Deposit Request</button>
      </form>
    </section>
  )
}