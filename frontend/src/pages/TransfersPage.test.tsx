import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { TransfersPage } from './TransfersPage'
import * as api from '../services/api'

vi.mock('../services/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../services/api')>()
  return {
    ...actual,
    listBeneficiaries: vi.fn().mockResolvedValue([
      { id: 'ben-1', name: 'Existing Supplier', account_number: 'TN5910006035183598478831' },
    ]),
    createBeneficiary: vi.fn().mockResolvedValue({
      id: 'ben-2',
      name: 'New Partner',
      account_number: 'TN5910006035183598478832',
    }),
    createScheduledTransfer: vi.fn().mockResolvedValue({
      id: 'sched-1',
      source_account_id: 'a1',
      destination_account_id: 'a2',
      amount_cents: 15000,
      description: 'Rent',
      schedule_date: '2026-12-15',
      status: 'SCHEDULED',
    }),
    cancelScheduledTransfer: vi.fn().mockResolvedValue({ id: 'sched-1', status: 'CANCELLED' }),
  }
})

describe('TransfersPage', () => {
  const accounts = [
    { id: 'a1', name: 'Main TND', currency: 'TND', type: 'CUSTOMER' },
    { id: 'a2', name: 'Reserve TND', currency: 'TND', type: 'CUSTOMER' },
  ]

  it('loads and adds beneficiaries', async () => {
    const user = userEvent.setup()
    render(<TransfersPage accounts={accounts} onOpenNewTransfer={vi.fn()} />)

    expect(await screen.findByText('Existing Supplier')).toBeInTheDocument()
    await user.type(screen.getByLabelText(/Beneficiary Name/i), 'New Partner')
    await user.type(screen.getByLabelText(/IBAN \/ Account Number/i), 'TN5910006035183598478832')
    await user.click(screen.getByRole('button', { name: /Save Beneficiary/i }))

    expect(api.createBeneficiary).toHaveBeenCalledWith({
      name: 'New Partner',
      account_number: 'TN5910006035183598478832',
    })
    expect(await screen.findByText('New Partner')).toBeInTheDocument()
  })

  it('schedules and cancels a future transfer', async () => {
    const user = userEvent.setup()
    render(<TransfersPage accounts={accounts} onOpenNewTransfer={vi.fn()} />)

    await user.type(screen.getByLabelText(/Amount \(minor units\)/i), '15000')
    await user.type(screen.getByLabelText(/Execution Date/i), '2026-12-15')
    await user.type(screen.getByLabelText(/Description/i), 'Rent')
    await user.click(screen.getByRole('button', { name: /^Schedule Transfer$/i }))

    expect(api.createScheduledTransfer).toHaveBeenCalledWith({
      source_account_id: 'a1',
      destination_account_id: 'a2',
      amount_cents: 15000,
      description: 'Rent',
      schedule_date: '2026-12-15',
    })

    await user.click(await screen.findByRole('button', { name: /^Cancel$/i }))
    expect(api.cancelScheduledTransfer).toHaveBeenCalledWith('sched-1')
  })
})
