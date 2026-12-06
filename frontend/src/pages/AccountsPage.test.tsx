import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { AccountsPage } from './AccountsPage'

describe('AccountsPage', () => {
  it('renders formatted currency balances and triggers CSV export', async () => {
    const user = userEvent.setup()
    const onExportCsv = vi.fn().mockResolvedValue(undefined)

    render(
      <AccountsPage
        accounts={[{ id: 'acc-1', name: 'Main TND', currency: 'TND', type: 'CUSTOMER' }]}
        balances={[{ account_id: 'acc-1', currency: 'TND', balance_cents: 12500 }]}
        balanceError=""
        onExportCsv={onExportCsv}
      />,
    )

    expect(screen.getByText(/12\.500/)).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: /Export CSV Statement/i }))
    expect(onExportCsv).toHaveBeenCalledWith('acc-1', 'Main TND')
  })

  it('shows empty state and submits the Open Account form', async () => {
    const user = userEvent.setup()
    const onCreateAccount = vi.fn().mockResolvedValue(undefined)

    render(
      <AccountsPage
        accounts={[]}
        balances={[]}
        balanceError=""
        onCreateAccount={onCreateAccount}
      />,
    )

    expect(screen.getByText(/No accounts yet/i)).toBeInTheDocument()
    await user.type(screen.getByLabelText(/Open a New Account/i), 'EUR Savings')
    await user.selectOptions(screen.getByLabelText(/Currency/i), 'EUR')
    await user.click(screen.getByRole('button', { name: /Open Account/i }))

    expect(onCreateAccount).toHaveBeenCalledWith('EUR Savings', 'EUR')
  })


  it('copies account IBAN to clipboard', async () => {
    const user = userEvent.setup()
    const writeText = vi.fn().mockResolvedValue(undefined)
    Object.defineProperty(navigator, 'clipboard', {
      value: { writeText },
      configurable: true,
    })

    render(
      <AccountsPage
        accounts={[
          {
            id: 'acc-1',
            name: 'Main TND',
            currency: 'TND',
            type: 'CUSTOMER',
            account_number: 'TN5910006035183598478831',
          },
        ]}
        balances={[{ account_id: 'acc-1', currency: 'TND', balance_cents: 12500 }]}
        balanceError=""
      />,
    )

    await user.click(screen.getByRole('button', { name: /Copy IBAN/i }))
    expect(writeText).toHaveBeenCalledWith('TN5910006035183598478831')
    expect(screen.getByRole('button', { name: /Copied!/i })).toBeInTheDocument()
  })

})
