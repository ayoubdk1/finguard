import {
    describe,
    it,
    expect,
    vi,
} from 'vitest'

import {
  createTransfer,
  getAccounts,
  getCurrentUser,
  resetAuthClientState,
  setTokens,
  setUnauthorizedHandler,
  logoutUser,
  listAdminUsers,
} from './api'

// ============================================
// TEST DATA
// ============================================

const validTransfer = {
    source_account_id: 'alice-account-id',
    destination_account_id: 'bob-account-id',
    amount_cents: 100,
    description: 'Automated transfer test',
}

// ============================================
// TRANSFER API TESTS
// ============================================

describe('FinGuard Transfer API', () => {

    // ==========================================
    // TEST 1 — SUCCESSFUL TRANSFER REQUEST
    // ==========================================

    it('sends a valid transfer to FastAPI', async () => {

        const mockResponse = {
            transaction_id: 'transaction-123',
            status: 'POSTED',
            amount_cents: 100,
        }

        const fetchMock = vi.fn().mockResolvedValue({
            ok: true,
            json: async () => mockResponse,
        })

        vi.stubGlobal('fetch', fetchMock)

        const result = await createTransfer(
            validTransfer,
            'test-key-123'
        )

        expect(result.status).toBe('POSTED')

        expect(fetchMock).toHaveBeenCalledWith(
            '/api/transfers',
            {
                method: 'POST',
                credentials: 'include',

                headers: {
                    traceparent: expect.stringMatching(/^00-[0-9a-f]{32}-[0-9a-f]{16}-01$/),
                    'Content-Type': 'application/json',
                    'Idempotency-Key': 'test-key-123',
                },

                body: JSON.stringify(validTransfer),
            }
        )
    })

    // ==========================================
    // TEST 2 — INVALID AMOUNT
    // ==========================================

    it('rejects a transfer with amount zero', async () => {

        const fetchMock = vi.fn()

        vi.stubGlobal('fetch', fetchMock)

        await expect(
            createTransfer(
                {
                    ...validTransfer,
                    amount_cents: 0,
                },
                'test-key-456'
            )
        ).rejects.toThrow(
            'Amount must be a positive integer in cents'
        )

        expect(fetchMock).not.toHaveBeenCalled()
    })

    // ==========================================
    // TEST 3 — SAME SOURCE AND DESTINATION
    // ==========================================

    it('rejects transfers to the same account', async () => {

        const fetchMock = vi.fn()

        vi.stubGlobal('fetch', fetchMock)

        await expect(
            createTransfer(
                {
                    ...validTransfer,
                    destination_account_id: 'alice-account-id',
                },
                'test-key-789'
            )
        ).rejects.toThrow(
            'Source and destination must be different'
        )

        expect(fetchMock).not.toHaveBeenCalled()
    })

    // ==========================================
    // TEST 4 — IDEMPOTENCY KEY REUSE
    // ==========================================

    it('preserves the same key when retrying a request', async () => {

        const fetchMock = vi.fn().mockResolvedValue({
            ok: true,

            json: async () => ({
                transaction_id: 'transaction-123',
                status: 'POSTED',
            }),
        })

        vi.stubGlobal('fetch', fetchMock)

        const sameKey = 'stable-transfer-key'

        await createTransfer(validTransfer, sameKey)

        await createTransfer(validTransfer, sameKey)

        expect(fetchMock).toHaveBeenCalledTimes(2)

        for (const call of fetchMock.mock.calls) {

            const requestOptions = call[1]

            expect(
                requestOptions.headers['Idempotency-Key']
            ).toBe(sameKey)

            expect(
                requestOptions.body
            ).toBe(JSON.stringify(validTransfer))
        }
    })

})


describe('Single-Flight Auth Refresh & Circuit Breaker', () => {
    it('deduplicates concurrent 401 refreshes into a single /auth/refresh call', async () => {
        resetAuthClientState()
        let refreshCalls = 0

        const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
            const url = String(input)
            if (url.endsWith('/auth/refresh')) {
                refreshCalls += 1
                return new Response(JSON.stringify({ access_token: 'fresh-token' }), {
                    status: 200,
                    headers: { 'Content-Type': 'application/json' },
                })
            }
            if (refreshCalls === 0) {
                return new Response(JSON.stringify({ detail: 'Unauthorized' }), {
                    status: 401,
                    headers: { 'Content-Type': 'application/json' },
                })
            }
            if (url.endsWith('/auth/me')) {
                return new Response(JSON.stringify({ id: 'u1', email: 'a@b.com', full_name: 'Alice', role: 'CUSTOMER', created_at: '' }), {
                    status: 200,
                    headers: { 'Content-Type': 'application/json' },
                })
            }
            return new Response(JSON.stringify([]), {
                status: 200,
                headers: { 'Content-Type': 'application/json' },
            })
        })

        vi.stubGlobal('fetch', fetchMock)

        const [me, accounts] = await Promise.all([getCurrentUser(), getAccounts()])
        expect(me.email).toBe('a@b.com')
        expect(accounts).toEqual([])
        expect(refreshCalls).toBe(1)
    })

    it('trips the circuit breaker and stops refreshing after refresh returns 401', async () => {
        resetAuthClientState()
        const onUnauthorized = vi.fn()
        setUnauthorizedHandler(onUnauthorized)

        let refreshCalls = 0
        const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
            const url = String(input)
            if (url.endsWith('/auth/refresh')) {
                refreshCalls += 1
            }
            return new Response(JSON.stringify({ detail: 'Unauthorized' }), {
                status: 401,
                headers: { 'Content-Type': 'application/json' },
            })
        })

        vi.stubGlobal('fetch', fetchMock)

        await expect(getCurrentUser()).rejects.toThrow('Unauthorized')
        await expect(getAccounts()).rejects.toThrow('Unauthorized')

        expect(refreshCalls).toBe(1)
        expect(onUnauthorized).toHaveBeenCalledTimes(1)

        // Resetting tokens on login re-enables refresh
        setTokens('new-login-token')
        setUnauthorizedHandler(null)
    })
})


describe('Authenticated Transfer, Admin Refresh & Server Logout', () => {
    it('calls /api/auth/logout with credentials include and clears tokens', async () => {
        resetAuthClientState()
        setTokens('active-token')

        const fetchMock = vi.fn().mockResolvedValue(
            new Response(JSON.stringify({ status: 'logged_out' }), { status: 200 })
        )
        vi.stubGlobal('fetch', fetchMock)

        await logoutUser()

        expect(fetchMock).toHaveBeenCalledWith(
            '/api/auth/logout',
            expect.objectContaining({
                method: 'POST',
                credentials: 'include',
                headers: expect.objectContaining({
                    Authorization: 'Bearer active-token',
                }),
            })
        )
    })

    it('refreshes expired tokens on admin endpoints via fetchWithAuth', async () => {
        resetAuthClientState()
        setTokens('expired-token')

        let calls = 0
        const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
            const url = String(input)
            if (url.endsWith('/auth/refresh')) {
                return new Response(JSON.stringify({ access_token: 'refreshed-admin-token' }), {
                    status: 200,
                    headers: { 'Content-Type': 'application/json' },
                })
            }
            calls += 1
            if (calls === 1) {
                return new Response(JSON.stringify({ detail: 'Expired' }), { status: 401 })
            }
            return new Response(JSON.stringify([]), {
                status: 200,
                headers: { 'Content-Type': 'application/json' },
            })
        })
        vi.stubGlobal('fetch', fetchMock)

        const users = await listAdminUsers()
        expect(users).toEqual([])
        expect(calls).toBe(2)
    })
})
