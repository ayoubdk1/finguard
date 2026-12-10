import { expect, test, type Page } from '@playwright/test'

async function mockApi(page: Page) {
  let loggedIn = false
  await page.route(/http:\/\/(127\.0\.0\.1|localhost):8000\/|\/api\//, async (route) => {
    const url = route.request().url()
    if (url.includes('/auth/login')) {
      loggedIn = true
      return route.fulfill({ json: { access_token: 'tok', refresh_token: 'ref', token_type: 'bearer' } })
    }
    if (url.includes('/auth/refresh')) {
      return loggedIn ? route.fulfill({ json: { access_token: 'tok2', refresh_token: 'ref2', token_type: 'bearer' } }) : route.fulfill({ status: 401, json: { detail: 'Missing refresh token' } })
    }
    if (url.includes('/auth/me')) {
      return loggedIn ? route.fulfill({ json: { id: 'u1', email: 'admin@finguard.com', full_name: 'FinGuard Admin', role: 'ADMIN', status: 'ACTIVE', mfa_enabled: false } }) : route.fulfill({ status: 401, json: { detail: 'Unauthorized' } })
    }
    if (url.endsWith('/accounts')) {
      return route.fulfill({ json: [{ id: 'acc-1', user_id: 'u1', name: 'Main', account_type: 'CUSTOMER', currency: 'EUR', created_at: '2026-01-01T00:00:00Z' }, { id: 'acc-2', user_id: 'u1', name: 'Savings', account_type: 'CUSTOMER', currency: 'EUR', created_at: '2026-01-01T00:00:00Z' }] })
    }
    if (url.includes('/balance')) {
      return route.fulfill({ json: { account_id: 'acc-1', balance_cents: 150000, currency: 'EUR' } })
    }
    if (url.includes('/transactions')) {
      return route.fulfill({ json: { account_id: 'acc-1', transactions: [] } })
    }
    if (url.includes('/transfers')) {
      return route.fulfill({ json: { transaction_id: 'tr-1', status: 'COMPLETED', source_account_id: 'acc-1', destination_account_id: 'acc-2', amount_cents: 10000, currency: 'EUR', source_balance_cents: 140000, destination_balance_cents: 60000 } })
    }
    if (url.includes('/fraud/assess') || url.includes('/risk')) {
      return route.fulfill({ json: { rule_assessment: { score: 18, decision: 'APPROVE', reason_codes: [] }, ml_assessment: { ml_prediction: 'LEGIT', fraud_probability: 0.18 }, review_recommended: false, automatic_block: false } })
    }
    return route.fulfill({ json: {} })
  })
}

test('login, transfer, and fraud workflow', async ({ page }) => {
  await mockApi(page)
  await page.goto('/')
  await page.fill('#auth-email', 'admin@finguard.com')
  await page.fill('#auth-password', 'AdminPass123!')
  await page.getByRole('button', { name: /se connecter/i }).click()
  await expect(page.getByRole('heading', { name: 'Dashboard' })).toBeVisible()

  await page.getByRole('button', { name: /new transfer/i }).click()
  await expect(page.getByRole('dialog')).toBeVisible()
  await page.getByLabel(/amount/i).fill('100')
  await page.getByRole('button', { name: /review transfer/i }).click()
  await page.getByRole('button', { name: /confirm transfer/i }).click()
  await expect(page.getByText(/COMPLETED/i)).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(page.getByRole('dialog')).toBeHidden()

  await page.getByRole('navigation', { name: 'Main navigation' }).getByRole('button', { name: 'Fraud Detection' }).click()
  await expect(page.getByRole('heading', { name: /fraud risk assessment/i })).toBeVisible()
  await page.locator('#risk-amount').fill('250')
  await page.locator('form button[type="submit"]').click()
  await expect(page.getByText(/APPROVE/i)).toBeVisible()
})

test('single-flight refresh avoids 401 bursts on reload and redirects to login when refresh fails', async ({ page }) => {
  let loggedIn = false
  let refreshCount = 0
  let refreshShouldFail = false
  let tokenVersion = 1

  await page.route('**/api/**', async (route) => {
    const url = route.request().url()
    if (url.includes('/auth/login')) {
      loggedIn = true
      return route.fulfill({ json: { access_token: 'tok-v1', refresh_token: 'ref-v1', token_type: 'bearer' } })
    }
    if (url.includes('/auth/refresh')) {
      refreshCount += 1
      if (!loggedIn || refreshShouldFail) {
        return route.fulfill({ status: 401, json: { detail: 'Refresh token expired' } })
      }
      tokenVersion += 1
      return route.fulfill({ json: { access_token: `tok-v${tokenVersion}`, refresh_token: `ref-v${tokenVersion}`, token_type: 'bearer' } })
    }
    if (url.includes('/auth/me')) {
      const auth = route.request().headers()['authorization'] || ''
      if (!loggedIn || refreshShouldFail || auth === 'Bearer tok-v1') {
        return route.fulfill({ status: 401, json: { detail: 'Token expired' } })
      }
      return route.fulfill({ json: { id: 'u1', email: 'admin@finguard.com', full_name: 'FinGuard Admin', role: 'ADMIN', status: 'ACTIVE', mfa_enabled: false } })
    }
    if (url.endsWith('/accounts')) {
      return route.fulfill({ json: [{ id: 'acc-1', name: 'Primary', currency: 'EUR', account_type: 'CUSTOMER', account_number: 'TN5910006035183598478831', user_id: 'u1', created_at: '2026-01-01T00:00:00Z' }] })
    }
    if (url.includes('/balance')) {
      return route.fulfill({ json: { account_id: 'acc-1', currency: 'EUR', balance_cents: 150000 } })
    }
    if (url.includes('/transactions')) {
      return route.fulfill({ json: { account_id: 'acc-1', transactions: [] } })
    }
    if (url.includes('/notifications')) {
      return route.fulfill({ json: [] })
    }
    return route.fulfill({ json: {} })
  })

  await page.goto('/')
  await page.fill('#auth-email', 'admin@finguard.com')
  await page.fill('#auth-password', 'AdminPass123!')
  await page.locator('form button[type="submit"]').click()
  await expect(page.getByRole('heading', { name: 'Dashboard' })).toBeVisible()

  // Reload triggers session bootstrap/refresh: must issue at most 1 refresh request
  refreshCount = 0
  await page.reload()
  await expect(page.getByRole('heading', { name: 'Dashboard' })).toBeVisible()
  expect(refreshCount).toBeLessThanOrEqual(1)

  // Now fail refresh and reload -> must return to login screen with session expired message
  refreshShouldFail = true
  await page.reload()
  await expect(page.locator('#auth-email')).toBeVisible()
  await expect(page.getByText(/session.*expired|expir/i)).toBeVisible()
})
