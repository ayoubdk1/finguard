import { useCallback, useEffect, useState } from 'react'
import {
  type AmlCaseItem,
  approveChangeRequest,
  listAmlCases,
  runAmlScan,
  type ChangeRequestItem,
  type FraudAlertItem,
  investigateFraudAlert,
  listChangeRequests,
  listFraudAlerts,
  rejectChangeRequest,
  resolveFraudAlert,
} from '../services/api'

interface OpsConsolePageProps {
  userRole?: string
}

export function OpsConsolePage({ userRole }: OpsConsolePageProps) {
  const [alerts, setAlerts] = useState<FraudAlertItem[]>([])
  const [requests, setRequests] = useState<ChangeRequestItem[]>([])
  const [amlCases, setAmlCases] = useState<AmlCaseItem[]>([])
  const [notes, setNotes] = useState('Verified via operations console')
  const [opsError, setOpsError] = useState('')
  const [opsMsg, setOpsMsg] = useState('')
  const [loading, setLoading] = useState(false)

  const loadOpsData = useCallback(async () => {
    setLoading(true)
    setOpsError('')
    try {
      const canCompliance = userRole === 'ADMIN' || userRole === 'COMPLIANCE_OFFICER'
      const [alertList, crList, amlList] = await Promise.all([
        listFraudAlerts().catch(() => []),
        userRole === 'ADMIN' ? listChangeRequests().catch(() => []) : Promise.resolve([]),
        canCompliance ? listAmlCases().catch(() => []) : Promise.resolve([]),
      ])
      setAlerts(Array.isArray(alertList) ? alertList : [])
      setRequests(Array.isArray(crList) ? crList : [])
      setAmlCases(Array.isArray(amlList) ? amlList : [])
    } catch (err) {
      setOpsError(err instanceof Error ? err.message : 'Failed to load operations queue')
    } finally {
      setLoading(false)
    }
  }, [userRole])

  useEffect(() => {
    let cancelled = false
    const canCompliance = userRole === 'ADMIN' || userRole === 'COMPLIANCE_OFFICER'
    void Promise.all([
      listFraudAlerts().catch(() => []),
      userRole === 'ADMIN' ? listChangeRequests().catch(() => []) : Promise.resolve([]),
      canCompliance ? listAmlCases().catch(() => []) : Promise.resolve([]),
    ]).then(([alertList, crList, amlList]) => {
      if (!cancelled) {
        setAlerts(Array.isArray(alertList) ? alertList : [])
        setRequests(Array.isArray(crList) ? crList : [])
        setAmlCases(Array.isArray(amlList) ? amlList : [])
      }
    })
    return () => {
      cancelled = true
    }
  }, [userRole])

  async function handleInvestigate(id: string) {
    setOpsError('')
    setOpsMsg('')
    try {
      const updated = await investigateFraudAlert(id)
      setAlerts((prev) => prev.map((a) => (a.id === id ? updated : a)))
      setOpsMsg('Alert moved to UNDER_REVIEW.')
    } catch (err) {
      setOpsError(err instanceof Error ? err.message : 'Failed to start investigation')
    }
  }

  async function handleResolve(id: string, decision: 'APPROVED' | 'BLOCKED') {
    setOpsError('')
    setOpsMsg('')
    const trimmed = notes.trim().length >= 3 ? notes.trim() : 'Reviewed by analyst'
    try {
      const updated = await resolveFraudAlert(id, decision, trimmed)
      setAlerts((prev) => prev.map((a) => (a.id === id ? updated : a)))
      setOpsMsg(`Alert ${decision.toLowerCase()}.`)
    } catch (err) {
      setOpsError(err instanceof Error ? err.message : 'Failed to resolve alert')
    }
  }

  async function handleChangeDecision(id: string, action: 'approve' | 'reject') {
    setOpsError('')
    setOpsMsg('')
    try {
      const updated = action === 'approve' ? await approveChangeRequest(id) : await rejectChangeRequest(id)
      setRequests((prev) => prev.map((r) => (r.id === id ? updated : r)))
      setOpsMsg(`Change request ${action}d.`)
    } catch (err) {
      setOpsError(err instanceof Error ? err.message : `Failed to ${action} change request`)
    }
  }

  async function handleRunAmlScan() {
    setOpsError('')
    setOpsMsg('')
    try {
      await runAmlScan()
      await loadOpsData()
      setOpsMsg('AML structuring scan completed.')
    } catch (err) {
      setOpsError(err instanceof Error ? err.message : 'AML scan failed')
    }
  }

  return (
    <div className="security-grid">
      <section className="panel security-card-wide" aria-labelledby="ops-alerts-heading">
        <div className="panel-header">
          <div>
            <h2 id="ops-alerts-heading">Fraud Alerts Queue ({alerts.length})</h2>
            <p className="security-subtitle">
              Investigate flagged transactions and approve or block held transfers.
            </p>
          </div>
          <button type="button" className="secondary-button" onClick={() => void loadOpsData()} disabled={loading}>
            {loading ? 'Refreshing...' : 'Refresh Queue'}
          </button>
        </div>

        {opsError && <p className="security-alert-error" role="alert">{opsError}</p>}
        {opsMsg && <p className="security-alert-success" aria-live="polite">{opsMsg}</p>}

        <div className="security-field" style={{ marginBottom: '1rem' }}>
          <label htmlFor="ops-analyst-notes">Analyst Resolution Notes</label>
          <input
            id="ops-analyst-notes"
            type="text"
            value={notes}
            onChange={(e) => setNotes(e.target.value)}
            minLength={3}
          />
        </div>

        {alerts.length === 0 ? (
          <p className="security-subtitle">No fraud alerts in queue.</p>
        ) : (
          <ul className="security-session-list">
            {alerts.map((alert) => (
              <li key={alert.id} className="security-session-item">
                <div className="security-session-meta">
                  <span className="security-session-device">
                    Score {alert.risk_score.toFixed(1)} &bull; {alert.status}
                  </span>
                  <span className="security-session-sub">
                    Reasons: {alert.reasons.join(', ') || 'Rule trigger'} &bull; Account {alert.account_id}
                  </span>
                </div>
                <div className="security-actions-row">
                  {alert.status === 'OPEN' && (
                    <button
                      type="button"
                      className="secondary-button"
                      onClick={() => void handleInvestigate(alert.id)}
                    >
                      Investigate
                    </button>
                  )}
                  {(alert.status === 'OPEN' || alert.status === 'UNDER_REVIEW') && (
                    <>
                      <button
                        type="button"
                        className="primary-button"
                        onClick={() => void handleResolve(alert.id, 'APPROVED')}
                      >
                        Approve
                      </button>
                      <button
                        type="button"
                        className="danger-button"
                        onClick={() => void handleResolve(alert.id, 'BLOCKED')}
                      >
                        Block
                      </button>
                    </>
                  )}
                </div>
              </li>
            ))}
          </ul>
        )}
      </section>

      {userRole === 'ADMIN' && (
        <section className="panel security-card-wide" aria-labelledby="ops-cr-heading">
          <div className="panel-header">
            <div>
              <h2 id="ops-cr-heading">Maker-Checker Approvals ({requests.length})</h2>
              <p className="security-subtitle">
                Four-eyes governance queue for privileged administrative actions.
              </p>
            </div>
          </div>

          {requests.length === 0 ? (
            <p className="security-subtitle">No pending change requests.</p>
          ) : (
            <ul className="security-session-list">
              {requests.map((req) => (
                <li key={req.id} className="security-session-item">
                  <div className="security-session-meta">
                    <span className="security-session-device">{req.action}</span>
                    <span className="security-session-sub">Status: {req.status}</span>
                  </div>
                  {req.status === 'PENDING' && (
                    <div className="security-actions-row">
                      <button
                        type="button"
                        className="primary-button"
                        onClick={() => void handleChangeDecision(req.id, 'approve')}
                      >
                        Approve Change
                      </button>
                      <button
                        type="button"
                        className="danger-button"
                        onClick={() => void handleChangeDecision(req.id, 'reject')}
                      >
                        Reject
                      </button>
                    </div>
                  )}
                </li>
              ))}
            </ul>
          )}
        </section>
      )}

      {(userRole === 'ADMIN' || userRole === 'COMPLIANCE_OFFICER') && (
        <section className="panel security-card-wide" aria-labelledby="ops-aml-heading">
          <div className="panel-header">
            <div>
              <h2 id="ops-aml-heading">AML Compliance Cases ({amlCases.length})</h2>
              <p className="security-subtitle">
                Run anti-money-laundering structuring scans and review flagged cases.
              </p>
            </div>
            <button type="button" className="primary-button" onClick={() => void handleRunAmlScan()}>
              Run AML Scan
            </button>
          </div>
          {amlCases.length === 0 ? (
            <p className="security-subtitle">No AML cases open.</p>
          ) : (
            <ul className="security-session-list">
              {amlCases.map((c) => (
                <li key={c.id} className="security-session-item">
                  <div className="security-session-meta">
                    <span className="security-session-device">Case {c.id.slice(0, 8)} &bull; {c.status}</span>
                    {c.reason && <span className="security-session-sub">{c.reason}</span>}
                  </div>
                </li>
              ))}
            </ul>
          )}
        </section>
      )}
    </div>
  )
}
