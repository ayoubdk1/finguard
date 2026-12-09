import { useState, type FormEvent } from 'react'
import { openDispute, resolveDispute } from '../../services/api'

export function DisputesPage() {
  const [transactionId, setTransactionId] = useState('')
  const [reason, setReason] = useState('')
  const [disputeId, setDisputeId] = useState('')
  const [outcome, setOutcome] = useState('CUSTOMER_WINS')
  const [statusMsg, setStatusMsg] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [submitting, setSubmitting] = useState(false)

  async function handleOpen(e: FormEvent) {
    e.preventDefault()
    setError(null)
    setStatusMsg(null)
    setSubmitting(true)
    try {
      const res = await openDispute({ transaction_id: transactionId.trim(), reason: reason.trim() })
      setDisputeId(res.dispute_id)
      setStatusMsg(`Dispute ${res.dispute_id} opened (${res.status})`)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to open dispute')
    } finally {
      setSubmitting(false)
    }
  }

  async function handleResolve(e: FormEvent) {
    e.preventDefault()
    setError(null)
    setStatusMsg(null)
    setSubmitting(true)
    try {
      const res = await resolveDispute(disputeId.trim(), { outcome })
      setStatusMsg(`Dispute ${res.dispute_id} resolved (${res.status})`)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to resolve dispute')
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <section className="panel">
      <div className="panel-header">
        <div>
          <h2>Disputes Management</h2>
          <p>Open provisional-credit disputes and resolve outcomes with audit logging.</p>
        </div>
      </div>

      {error && <div className="auth-error" role="alert">{error}</div>}
      {statusMsg && <div className="info-banner" role="status">{statusMsg}</div>}

      <div className="grid-two" style={{ display: 'grid', gap: '16px', gridTemplateColumns: 'repeat(auto-fit, minmax(280px, 1fr))' }}>
        <form onSubmit={handleOpen} className="panel-card" style={{ display: 'flex', flexDirection: 'column', gap: '10px' }}>
          <h3>Open Dispute</h3>
          <label>
            Transaction ID
            <input value={transactionId} onChange={(e) => setTransactionId(e.target.value)} placeholder="UUID" required />
          </label>
          <label>
            Reason
            <input value={reason} onChange={(e) => setReason(e.target.value)} placeholder="Unauthorized charge" required />
          </label>
          <button type="submit" className="primary-button" disabled={submitting}>Open Dispute</button>
        </form>

        <form onSubmit={handleResolve} className="panel-card" style={{ display: 'flex', flexDirection: 'column', gap: '10px' }}>
          <h3>Resolve Dispute</h3>
          <label>
            Dispute ID
            <input value={disputeId} onChange={(e) => setDisputeId(e.target.value)} placeholder="UUID" required />
          </label>
          <label>
            Outcome
            <select value={outcome} onChange={(e) => setOutcome(e.target.value)}>
              <option value="CUSTOMER_WINS">CUSTOMER_WINS</option>
              <option value="BANK_WINS">BANK_WINS</option>
            </select>
          </label>
          <button type="submit" className="secondary-button" disabled={submitting}>Resolve Dispute</button>
        </form>
      </div>
    </section>
  )
}