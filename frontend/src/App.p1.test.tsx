import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup } from '@testing-library/react'
import { getVisibleNavItems } from './navigation/navConfig'
import { applyDocumentDirection, formatMinorAmount } from './utils/currency'
import * as api from './services/api'

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
  api.resetAuthClientState()
  applyDocumentDirection('en-US')
})

describe('P1 frontend safeguards', () => {
  it('hides Users and admin-only items from CUSTOMER, and tailors AUDITOR/SUPPORT/COMPLIANCE_OFFICER', () => {
    const customerIds = getVisibleNavItems('CUSTOMER').map((i) => i.id)
    expect(customerIds).not.toContain('users')
    expect(customerIds).not.toContain('fraud')
    expect(customerIds).not.toContain('operations')

    const auditorIds = getVisibleNavItems('AUDITOR').map((i) => i.id)
    expect(auditorIds).toContain('kyc')
    expect(auditorIds).toContain('monitoring')
    expect(auditorIds).not.toContain('users')

    const supportIds = getVisibleNavItems('SUPPORT').map((i) => i.id)
    expect(supportIds).toContain('disputes')
    expect(supportIds).toContain('deposit-request')
    expect(supportIds).not.toContain('users')

    const complianceIds = getVisibleNavItems('COMPLIANCE_OFFICER').map((i) => i.id)
    expect(complianceIds).toContain('kyc')
    expect(complianceIds).toContain('fraud')
    expect(complianceIds).toContain('operations')
    expect(complianceIds).not.toContain('users')
  })

  it('applies RTL direction for Arabic and formats per-currency totals without mixing currencies', () => {
    expect(applyDocumentDirection('ar-TN')).toBe('rtl')
    expect(document.documentElement.dir).toBe('rtl')
    expect(formatMinorAmount(150000, 'TND', 'fr-FR')).toContain('150')
    expect(formatMinorAmount(500000, 'USD', 'en-US')).toContain('5,000.00')
  })

  it('deduplicates concurrent 401 refresh calls and fires finguard:unauthorized when refresh fails', async () => {
    api.setTokens('expired-token')
    const onUnauthorized = vi.fn()
    window.addEventListener('finguard:unauthorized', onUnauthorized)

    let refreshCalls = 0
    const fetchMock = vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = String(input)
      if (url.endsWith('/auth/refresh')) {
        refreshCalls += 1
        return new Response(JSON.stringify({ detail: 'Refresh expired' }), { status: 401 })
      }
      return new Response(JSON.stringify({ detail: 'Unauthorized' }), { status: 401 })
    })

    await Promise.allSettled([api.getAccounts(), api.getEventMonitoring(), api.getCurrentUser()])
    expect(refreshCalls).toBe(1)
    expect(onUnauthorized).toHaveBeenCalled()
    expect(fetchMock).toHaveBeenCalled()
    window.removeEventListener('finguard:unauthorized', onUnauthorized)
  })
})