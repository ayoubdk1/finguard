import {
  beforeEach,
  describe,
  expect,
  it,
  vi,
} from 'vitest'

import {
  render,
  screen,
  waitFor,
} from '@testing-library/react'

import userEvent from '@testing-library/user-event'

import App from './App'

import {
  createTransfer,
  getAccounts,
  getAccountBalance,
  getAccountTransactions,
} from './services/api'

// ============================================
// MOCK FASTAPI
// ============================================

vi.mock('./services/api', () => ({
  getAccounts: vi.fn(),
    getAccountBalance: vi.fn(),
  getAccountTransactions: vi.fn(),
  createTransfer: vi.fn(),
  assessRisk: vi.fn(),
  getEventMonitoring: vi.fn(),
}))

const ALICE_ID =
  '007c9f83-03db-48fd-bdae-9024fea8f52a'

const BOB_ID =
  'b72238cf-a238-4fac-81a1-6421f192f7c7'

// ============================================
// TEST SETUP
// ============================================

beforeEach(() => {
  sessionStorage.clear()

  vi.clearAllMocks()
        vi.mocked(getAccounts).mockResolvedValue([
            { id: ALICE_ID, name: 'Primary', currency: 'TND', account_type: 'CUSTOMER', user_id: null, created_at: '' },
            { id: BOB_ID, name: 'Savings', currency: 'TND', account_type: 'CUSTOMER', user_id: null, created_at: '' },
        ])

  vi.stubGlobal('crypto', {
    randomUUID: () =>
      '11111111-1111-4111-8111-111111111111',
  })

  vi.mocked(getAccountBalance).mockImplementation(
    async (accountId) => ({
      account_id: accountId,
      currency: 'TND',
      balance_cents:
        accountId === ALICE_ID ? 2900 : 2100,
    })
  )

  vi.mocked(getAccountTransactions).mockImplementation(
    async (accountId) => ({
      account_id: accountId,
      transactions: [],
    })
  )
})

// ============================================
// HELPER: OPEN TRANSFER FORM
// ============================================

async function openTransferForm() {
  const user = userEvent.setup()

  render(<App />)

  // Wait until balances have loaded
  await screen.findByText(/Live balance across your accounts/i)

  await user.click(
    screen.getByRole('button', {
      name: /New Transfer/i,
    })
  )

  return user
}

// ============================================
// TRANSFER FORM TESTS
// ============================================

describe('FinGuard Transfer Form', () => {

  // TEST 1 — OPEN MODAL

  it('opens the New Transfer modal', async () => {
    await openTransferForm()

    expect(
      screen.getByRole('dialog', {
        name: /New Transfer/i,
      })
    ).toBeInTheDocument()
  })

  // TEST 2 — INVALID AMOUNT

  it('rejects zero-cent transfers', async () => {
    const user = await openTransferForm()

    await user.type(
      screen.getByLabelText(/Amount \(cents\)/i),
      '0'
    )

    await user.click(
      screen.getByRole('button', {
        name: /Review Transfer/i,
      })
    )

    expect(
      screen.getByRole('alert')
    ).toHaveTextContent(/positive whole number/i)

    expect(createTransfer).not.toHaveBeenCalled()
  })

  // TEST 3 — SAME ACCOUNT

  it('excludes the source account from destination options', async () => {
    await openTransferForm()

    const toSelect = screen.getByLabelText(/To Account/i)
    expect(toSelect.querySelector(`option[value="${ALICE_ID}"]`)).toBeNull()
    expect(toSelect.querySelector(`option[value="${BOB_ID}"]`)).not.toBeNull()
  })

  // TEST 4 — INSUFFICIENT FUNDS

  it('rejects transfers exceeding available balance', async () => {
    const user = await openTransferForm()

    await user.type(
      screen.getByLabelText(/Amount \(cents\)/i),
      '3000'
    )

    await user.click(
      screen.getByRole('button', {
        name: /Review Transfer/i,
      })
    )

    expect(
      screen.getByRole('alert')
    ).toHaveTextContent(/Insufficient funds/i)

    expect(createTransfer).not.toHaveBeenCalled()
  })

  // TEST 5 — REVIEW BEFORE SUBMISSION

  it('reviews a valid transfer before submitting', async () => {
    const user = await openTransferForm()

    await user.type(
      screen.getByLabelText(/Amount \(cents\)/i),
      '100'
    )

    await user.type(
      screen.getByLabelText(/Description/i),
      'Automated UI test'
    )

    await user.click(
      screen.getByRole('button', {
        name: /Review Transfer/i,
      })
    )

    expect(
      screen.getByRole('heading', {
        name: 'Review Transfer',
      })
    ).toBeInTheDocument()

    expect(
      screen.getByText('100 cents')
    ).toBeInTheDocument()

    // No transfer until confirmation
    expect(createTransfer).not.toHaveBeenCalled()
  })

  // TEST 6 — PREVENT DOUBLE SUBMISSION

  it('disables confirmation while a transfer is processing', async () => {
    // Simulate a request that has not completed yet
    vi.mocked(createTransfer).mockImplementation(
      () => new Promise(() => {})
    )

    const user = await openTransferForm()

    await user.type(
      screen.getByLabelText(/Amount \(cents\)/i),
      '100'
    )

    await user.click(
      screen.getByRole('button', {
        name: /Review Transfer/i,
      })
    )

    await user.click(
      screen.getByRole('button', {
        name: /Confirm Transfer/i,
      })
    )

    await waitFor(() => {
      expect(createTransfer).toHaveBeenCalledTimes(1)
    })

    expect(
      screen.getByRole('button', {
        name: /Processing Transfer/i,
      })
    ).toBeDisabled()

    // The same request must retain its key
    expect(createTransfer).toHaveBeenCalledWith(
      {
        source_account_id: ALICE_ID,
        destination_account_id: BOB_ID,
        amount_cents: 100,
        description: '',
      },
      '11111111-1111-4111-8111-111111111111'
    )
  })



  it('shows formatted TND equivalent preview for minor units', async () => {
    const user = await openTransferForm()
    await user.type(screen.getByLabelText(/Amount \(cents\)/i), '12500')
    expect(screen.getByText(/Equivalent:/i)).toHaveTextContent(/12\.500/)
  })

  it('renders HeldTransferBanner when transfer is HELD', async () => {
    vi.mocked(createTransfer).mockResolvedValue({
      transaction_id: 'hold-tx-99',
      status: 'HELD',
      source_account_id: ALICE_ID,
      destination_account_id: BOB_ID,
      amount_cents: 100,
      currency: 'TND',
      source_balance_cents: 2900,
      destination_balance_cents: 2100,
    })

    const user = await openTransferForm()
    await user.type(screen.getByLabelText(/Amount \(cents\)/i), '100')
    await user.click(screen.getByRole('button', { name: /Review Transfer/i }))
    await user.click(screen.getByRole('button', { name: /Confirm Transfer/i }))

    expect(await screen.findByText(/Transfer held for review/i)).toBeInTheDocument()
    expect(screen.getAllByText(/hold-tx-99/i).length).toBeGreaterThanOrEqual(1)
  })

})
