import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { DisputesPage } from './disputes'
import { KycPage } from './kyc'
import { DepositRequestPage } from './deposits'
import * as api from '../services/api'

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
})

describe('P1 missing screens (Disputes, KYC, Manual Deposit Request)', () => {
  it('submits a dispute in DisputesPage', async () => {
    const spy = vi.spyOn(api, 'openDispute').mockResolvedValue({
      dispute_id: 'disp-1',
      status: 'OPEN',
      provisional_tx_id: 'tx-prov-1',
      deadline_at: '2026-12-20T00:00:00Z',
    })
    const user = userEvent.setup()
    render(<DisputesPage />)
    await user.type(screen.getAllByPlaceholderText('UUID')[0], '11111111-1111-1111-1111-111111111111')
    await user.type(screen.getByPlaceholderText('Unauthorized charge'), 'Double debit')
    await user.click(screen.getByRole('button', { name: 'Open Dispute' }))
    expect(spy).toHaveBeenCalledWith({
      transaction_id: '11111111-1111-1111-1111-111111111111',
      reason: 'Double debit',
    })
    expect(await screen.findByText(/Dispute disp-1 opened/)).toBeInTheDocument()
  })

  it('screens a name in KycPage', async () => {
    const spy = vi.spyOn(api, 'screenComplianceName').mockResolvedValue({ match: false })
    const user = userEvent.setup()
    render(<KycPage />)
    await user.type(screen.getByPlaceholderText('Full name to screen'), 'Alice Doe')
    await user.click(screen.getByRole('button', { name: 'Screen Name' }))
    expect(spy).toHaveBeenCalledWith('Alice Doe')
    expect(await screen.findByText(/Screening result:/)).toBeInTheDocument()
  })

  it('submits a manual deposit change request in DepositRequestPage', async () => {
    const spy = vi.spyOn(api, 'submitManualDepositRequest').mockResolvedValue({
      id: 'cr-1',
      status: 'PENDING',
      request_type: 'MANUAL_DEPOSIT',
    })
    const user = userEvent.setup()
    render(<DepositRequestPage accounts={[{ id: 'acc-1', name: 'Alice', currency: 'TND' }]} />)
    await user.type(screen.getByLabelText(/Amount/i), '25000')
    await user.type(screen.getByLabelText(/Justification/i), 'Cashier check verified')
    await user.click(screen.getByRole('button', { name: 'Submit Deposit Request' }))
    expect(spy).toHaveBeenCalledWith(expect.objectContaining({
      account_id: 'acc-1',
      amount_cents: 25000,
      reason: 'Cashier check verified',
    }))
    expect(await screen.findByText(/Manual deposit request cr-1 submitted/)).toBeInTheDocument()
  })
})