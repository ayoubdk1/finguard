import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { OpsConsolePage } from './OpsConsolePage'
import * as api from '../services/api'

vi.mock('../services/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../services/api')>()
  return {
    ...actual,
    listFraudAlerts: vi.fn().mockResolvedValue([
      {
        id: 'alert-1',
        transaction_id: 'tx-1',
        account_id: 'acc-1',
        risk_score: 88.5,
        reasons: ['HIGH_VELOCITY'],
        status: 'OPEN',
        created_at: '2026-12-05T12:00:00Z',
      },
    ]),
    resolveFraudAlert: vi.fn().mockResolvedValue({
      id: 'alert-1',
      transaction_id: 'tx-1',
      account_id: 'acc-1',
      risk_score: 88.5,
      reasons: ['HIGH_VELOCITY'],
      status: 'APPROVED',
      created_at: '2026-12-05T12:00:00Z',
    }),
    listChangeRequests: vi.fn().mockResolvedValue([
      { id: 'cr-1', action: 'USER_STATUS_CHANGE', status: 'PENDING' },
    ]),
    approveChangeRequest: vi.fn().mockResolvedValue({
      id: 'cr-1',
      action: 'USER_STATUS_CHANGE',
      status: 'APPROVED',
    }),
  }
})

describe('OpsConsolePage', () => {
  it('resolves fraud alerts and approves maker-checker change requests', async () => {
    const user = userEvent.setup()
    render(<OpsConsolePage userRole="ADMIN" />)

    expect(await screen.findByText(/Score 88\.5/i)).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: /^Approve$/i }))
    expect(api.resolveFraudAlert).toHaveBeenCalledWith(
      'alert-1',
      'APPROVED',
      'Verified via operations console',
    )

    expect(await screen.findByText('USER_STATUS_CHANGE')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: /Approve Change/i }))
    expect(api.approveChangeRequest).toHaveBeenCalledWith('cr-1')
  })
})
