import { type FormEvent, useState } from 'react'
import type { AccountBalance } from '../services/api'
import { formatMinorAmount } from '../utils/currency'

export interface AccountSummary {
  id: string
  name: string
  currency: string
  type: string
  account_number?: string | null
}

interface AccountsPageProps {
  accounts: AccountSummary[]
  balances: AccountBalance[] | null
  balanceError: boolean | string | null
  onCreateAccount?: (name: string, currency: 'TND' | 'USD' | 'EUR') => Promise<void>
  onExportCsv?: (accountId: string, accountName: string) => Promise<void>
}

export function AccountsPage({
  accounts,
  balances,
  balanceError,
  onCreateAccount,
  onExportCsv,
}: AccountsPageProps) {
  const [newName, setNewName] = useState('')
  const [newCurrency, setNewCurrency] = useState<'TND' | 'USD' | 'EUR'>('TND')
  const [creating, setCreating] = useState(false)
  const [createError, setCreateError] = useState('')
  const [exportingId, setExportingId] = useState<string | null>(null)
  const [copiedId, setCopiedId] = useState<string | null>(null)

  async function handleOpenAccount(e: FormEvent) {
    e.preventDefault()
    if (!onCreateAccount || !newName.trim()) return
    setCreateError('')
    setCreating(true)
    try {
      await onCreateAccount(newName.trim(), newCurrency)
      setNewName('')
    } catch (err) {
      setCreateError(err instanceof Error ? err.message : 'Unable to open account')
    } finally {
      setCreating(false)
    }
  }

  async function handleCopyIban(accountId: string, iban: string) {
    if (typeof navigator !== 'undefined' && navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(iban)
    }
    setCopiedId(accountId)
    window.setTimeout(() => setCopiedId((cur) => (cur === accountId ? null : cur)), 2000)
  }

  async function handleExport(accountId: string, accountName: string) {
    if (!onExportCsv) return
    setExportingId(accountId)
    try {
      await onExportCsv(accountId, accountName)
    } finally {
      setExportingId(null)
    }
  }

  return (
    <section className="accounts-page">
      <div className="accounts-header">
        <div>
          <h2>Customer Accounts</h2>
          <p>Live account balances, currencies, and downloadable CSV statements.</p>
        </div>
        <span className="panel-tag">LIVE LEDGER</span>
      </div>

      {onCreateAccount && (
        <form className="open-account-form" onSubmit={handleOpenAccount}>
          <div className="security-field">
            <label htmlFor="new-account-name">Open a New Account</label>
            <input
              id="new-account-name"
              type="text"
              placeholder="e.g., Main Checking or EUR Savings"
              value={newName}
              onChange={(e) => setNewName(e.target.value)}
              required
            />
          </div>
          <div className="security-field">
            <label htmlFor="new-account-currency">Currency</label>
            <select
              id="new-account-currency"
              value={newCurrency}
              onChange={(e) => setNewCurrency(e.target.value as 'TND' | 'USD' | 'EUR')}
            >
              <option value="TND">TND</option>
              <option value="USD">USD</option>
              <option value="EUR">EUR</option>
            </select>
          </div>
          <button type="submit" className="primary-button" disabled={creating}>
            {creating ? 'Opening...' : '+ Open Account'}
          </button>
        </form>
      )}

      {createError && (
        <p className="transfer-error" role="alert">
          {createError}
        </p>
      )}

      {accounts.length === 0 ? (
        <div className="panel">
          <p className="security-subtitle">
            No accounts yet. Open your first account above to start receiving and sending transfers.
          </p>
        </div>
      ) : (
        <div className="account-grid">
          {accounts.map((account) => {
            const accountBalance = balances?.find((item) => item.account_id === account.id)
            const currency = accountBalance?.currency ?? account.currency ?? 'TND'
            return (
              <article className="account-card" key={account.id}>
                <div className="account-card-top">
                  <div className="account-avatar">{account.name.charAt(0)}</div>
                  <span className="account-status">{account.type || 'CUSTOMER'}</span>
                </div>

                <h3>{account.name}</h3>
                <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', flexWrap: 'wrap' }}>
                  <p className="account-id" style={{ margin: 0 }}>{account.account_number || account.id}</p>
                  {account.account_number && (
                    <button
                      type="button"
                      className="secondary-button"
                      style={{ padding: '0.2rem 0.55rem', fontSize: '0.75rem' }}
                      onClick={() => void handleCopyIban(account.id, account.account_number!)}
                    >
                      {copiedId === account.id ? 'Copied!' : 'Copy IBAN'}
                    </button>
                  )}
                </div>

                <div className="account-balance">
                  <span>Available Balance</span>
                  <h2>
                    {accountBalance
                      ? formatMinorAmount(accountBalance.balance_cents, currency)
                      : balanceError
                        ? 'Unavailable'
                        : 'Loading...'}
                  </h2>
                </div>

                <div className="account-footer">
                  <span>Currency</span>
                  <strong>{currency}</strong>
                </div>

                {onExportCsv && (
                  <div className="account-card-actions">
                    <button
                      type="button"
                      className="secondary-button"
                      disabled={exportingId === account.id}
                      onClick={() => void handleExport(account.id, account.name)}
                    >
                      {exportingId === account.id ? 'Exporting...' : 'Export CSV Statement'}
                    </button>
                  </div>
                )}
              </article>
            )
          })}
        </div>
      )}

      {balanceError && accounts.length > 0 && (
        <p className="transfer-error" role="alert">
          Could not retrieve account balances.
        </p>
      )}
    </section>
  )
}
