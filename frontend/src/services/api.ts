import { extractProblemMessage } from '../utils/apiErrors'
// FinGuard API Service

const API_BASE_URL = '/api'

let inMemoryAccessToken: string | null = null
let refreshPromise: Promise<string | null> | null = null
let refreshBlocked = false
let unauthorizedHandler: (() => void) | null = null

export function setUnauthorizedHandler(handler: (() => void) | null): void {
  unauthorizedHandler = handler
}

export function resetAuthClientState(): void {
  inMemoryAccessToken = null
  refreshPromise = null
  refreshBlocked = false
}

export function getAccessToken(): string | null {
  return inMemoryAccessToken
}

export function getRefreshToken(): string | null {
  return null
}

export function setTokens(accessToken: string, _refreshToken?: string): void {
  void _refreshToken
  inMemoryAccessToken = accessToken
  refreshBlocked = false
}

export function clearTokens(): void {
  inMemoryAccessToken = null
}

function getAuthHeaders(): Record<string, string> {
  const token = getAccessToken()
  return token ? { Authorization: `Bearer ${token}` } : {}
}

async function refreshAccessToken(): Promise<string | null> {
  if (refreshBlocked) {
    return null
  }
  if (refreshPromise) {
    return refreshPromise
  }

  refreshPromise = (async () => {
    try {
      const response = await fetch(`${API_BASE_URL}/auth/refresh`, {
        method: 'POST',
        credentials: 'include',
        headers: { 'Content-Type': 'application/json' },
        body: '{}',
      })

      if (!response.ok) {
        clearTokens()
        refreshBlocked = true
        unauthorizedHandler?.()
        if (typeof window !== 'undefined') window.dispatchEvent(new CustomEvent('finguard:unauthorized'))
        return null
      }

      const data = await response.json()
      setTokens(data.access_token, data.refresh_token)
      return data.access_token as string
    } catch {
      clearTokens()
      refreshBlocked = true
      unauthorizedHandler?.()
      return null
    } finally {
      refreshPromise = null
    }
  })()

  return refreshPromise
}

function randomHex(bytes: number): string {
  const arr = new Uint8Array(bytes)
  if (typeof crypto !== 'undefined' && typeof crypto.getRandomValues === 'function') {
    crypto.getRandomValues(arr)
  } else {
    for (let i = 0; i < bytes; i += 1) arr[i] = Math.floor(Math.random() * 256)
  }
  return Array.from(arr, (b) => b.toString(16).padStart(2, '0')).join('')
}

function generateTraceparent(): string {
  return `00-${randomHex(16)}-${randomHex(8)}-01`
}

async function fetchWithAuth(
  url: string,
  options: RequestInit = {}
): Promise<Response> {
  const headers = {
    traceparent: generateTraceparent(),
    ...getAuthHeaders(),
    ...(options.headers || {}),
  }

  let response = await fetch(url, { ...options, credentials: 'include', headers })

  if (
    response.status === 401 &&
    !url.includes('/auth/refresh') &&
    !url.includes('/auth/login') &&
    !url.includes('/auth/register')
  ) {
    const newToken = await refreshAccessToken()
    if (newToken) {
      const retryHeaders = {
        ...(options.headers || {}),
        Authorization: `Bearer ${newToken}`,
      }
      response = await fetch(url, { ...options, credentials: 'include', headers: retryHeaders })
    }
  }

  return response
}


// Account balance returned by FastAPI
export interface AccountBalance {
  account_id: string
  currency: string
  balance_cents: number
}
export interface CustomerAccount {
  id: string
  user_id: string | null
  name: string
  account_type: string
  currency: string
  account_number?: string | null
  created_at: string
}
// Reusable HTTP GET function with Auth & Refresh
async function apiGet<T>(endpoint: string): Promise<T> {
  const response = await fetchWithAuth(`${API_BASE_URL}${endpoint}`)

  if (!response.ok) {
    let message = `API request failed: ${response.status}`
    try {
      const errorData = await response.json()
      if (errorData && typeof errorData.detail === 'string') {
        message = errorData.detail
      }
    } catch {
      // ignore
    }
    throw new Error(message)
  }

  return response.json() as Promise<T>
}

// Check backend connection
export async function checkBackendHealth() {
  return apiGet<{ status: string }>('/health')
}
// Retrieve customer accounts available to the authenticated user
export async function getAccounts(): Promise<CustomerAccount[]> {
  return apiGet<CustomerAccount[]>('/accounts')
}

export async function createAccount(payload: {
  user_id: string
  name: string
  currency: 'TND' | 'USD' | 'EUR'
}): Promise<CustomerAccount> {
  const response = await fetchWithAuth(`${API_BASE_URL}/accounts`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  })
  if (!response.ok) {
    const errorData: unknown = await response.json().catch(() => null)
    throw new Error(extractProblemMessage(errorData, `Failed to create account (HTTP ${response.status})`))
  }
  return response.json() as Promise<CustomerAccount>
}

export async function downloadAccountStatementCsv(accountId: string): Promise<string> {
  const response = await fetchWithAuth(
    `${API_BASE_URL}/accounts/${encodeURIComponent(accountId)}/transactions?${new URLSearchParams({ format: 'csv' }).toString()}`,
  )
  if (!response.ok) {
    const errorData: unknown = await response.json().catch(() => null)
    throw new Error(extractProblemMessage(errorData, `Failed to export statement (HTTP ${response.status})`))
  }
  return response.text()
}

// Get the balance of a customer account
export async function getAccountBalance(
  accountId: string
): Promise<AccountBalance> {
  return apiGet<AccountBalance>(
    `/accounts/${encodeURIComponent(accountId)}/balance`
  )
}
// Transaction returned by FastAPI
export interface TransactionHistoryItem {
  transaction_id: string
  created_at: string
  description: string
  status: string
  amount_cents: number
  currency: string
}

// Account transaction history response
export interface TransactionHistoryResponse {
  account_id: string
  transactions: TransactionHistoryItem[]
}

// Retrieve transactions for one account
export async function getAccountTransactions(
  accountId: string
): Promise<TransactionHistoryResponse> {
  return apiGet<TransactionHistoryResponse>(
    `/accounts/${encodeURIComponent(accountId)}/transactions`
  )
}
// ============================================
// SIMULATED TRANSFER
// ============================================

export interface TransferRequest {
  source_account_id: string
  destination_account_id?: string
  destination_account_number?: string
  amount_cents: number
  description: string
}

export interface TransferResponse {
  transaction_id: string
  status: string
  source_account_id: string
  destination_account_id: string
  amount_cents: number
  currency: string
  source_balance_cents: number
  destination_balance_cents: number
}
export async function createTransfer(
  transfer: TransferRequest,
  idempotencyKey: string
): Promise<TransferResponse> {

  // Validate transfer amount
  if (
    !Number.isSafeInteger(transfer.amount_cents) ||
    transfer.amount_cents <= 0
  ) {
    throw new Error('Amount must be a positive integer in cents')
  }

  if (
    !transfer.destination_account_id &&
    !transfer.destination_account_number?.trim()
  ) {
    throw new Error('Destination account or IBAN is required')
  }

  if (
    transfer.destination_account_id &&
    transfer.source_account_id === transfer.destination_account_id
  ) {
    throw new Error('Source and destination must be different')
  }

  if (!idempotencyKey.trim()) {
    throw new Error('An idempotency key is required')
  }

  // Send the transfer to FastAPI
  const response = await fetchWithAuth(`${API_BASE_URL}/transfers`, {
    method: 'POST',

    headers: {
      'Content-Type': 'application/json',
      'Idempotency-Key': idempotencyKey,
    },

    body: JSON.stringify(transfer),
  })

  // Handle API errors
  if (!response.ok) {
    const errorData: unknown = await response
      .json()
      .catch(() => null)

    const message = extractProblemMessage(
      errorData,
      `Transfer failed (HTTP ${response.status})`,
    )

    throw new Error(message)
  }

  return response.json() as Promise<TransferResponse>
}
// ============================================
// FRAUD RISK ASSESSMENT
// ============================================

export interface RiskAssessmentRequest {
  amount_cents: number
  transfers_last_10min: number
  account_age_minutes: number
  failed_transfers_last_hour: number
}

export interface RiskAssessmentResponse {
  rule_assessment: {
    score: number
    decision: string
    reason_codes: string[]
  }

  ml_assessment: {
    ml_prediction: string
    fraud_probability: number
    model?: string
  }

  review_recommended: boolean
  automatic_block: boolean
}

export async function assessRisk(
  payload: RiskAssessmentRequest
): Promise<RiskAssessmentResponse> {

  const response = await fetchWithAuth(`${API_BASE_URL}/risk/assess`, {
    method: 'POST',

    headers: {
      'Content-Type': 'application/json',
    },

    body: JSON.stringify(payload),
  })

  if (!response.ok) {
    const errorData: unknown = await response
      .json()
      .catch(() => null)

    let message = `Risk assessment failed (HTTP ${response.status})`

    if (
      errorData !== null &&
      typeof errorData === 'object' &&
      'detail' in errorData &&
      typeof errorData.detail === 'string'
    ) {
      message = errorData.detail
    }

    throw new Error(message)
  }

  return response.json() as Promise<RiskAssessmentResponse>
}

// ============================================
// MONITORING EVENT
// ============================================

export interface MonitoringEvent {
  event_id: string
  event_type: string
  aggregate_id: string

  created_at: string
  published_at: string | null
  processed_at: string | null

  publish_attempts: number

  status: 'PENDING' | 'PUBLISHED' | 'PROCESSED'
}

export interface EventMonitoringResponse {
  total_events: number
  pending_events: number
  published_events: number
  processed_events: number
  recent_events: MonitoringEvent[]
}

export async function getEventMonitoring(): Promise<EventMonitoringResponse> {
  return apiGet<EventMonitoringResponse>('/monitoring/events')
}

// ============================================
// AUTHENTICATION API
// ============================================

export interface UserProfile {
  id: string
  email: string
  full_name: string
  role: string
  created_at: string
}

export interface AuthTokenResponse {
  access_token: string
  refresh_token?: string
  token_type: string
  mfa_required?: boolean
  mfa_token?: string | null
}

export async function loginUser(
  email: string,
  password: string
): Promise<AuthTokenResponse> {
  const response = await fetch(`${API_BASE_URL}/auth/login`, {
    method: 'POST',
    credentials: 'include',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ email, password }),
  })

  if (!response.ok) {
    let message = 'Login failed'
    try {
      const errorData = await response.json()
      if (errorData && typeof errorData.detail === 'string') {
        message = errorData.detail
      }
    } catch {
      // ignore
    }
    throw new Error(message)
  }

  const data = (await response.json()) as AuthTokenResponse
  if (!data.mfa_required && data.access_token) {
    setTokens(data.access_token, data.refresh_token)
  }
  return data
}

export async function loginMfa(
  mfaToken: string,
  code: string
): Promise<AuthTokenResponse> {
  const response = await fetch(`${API_BASE_URL}/auth/mfa/login`, {
    method: 'POST',
    credentials: 'include',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ mfa_token: mfaToken, code }),
  })

  if (!response.ok) {
    let message = 'MFA verification failed'
    try {
      const errorData = await response.json()
      if (errorData && typeof errorData.detail === 'string') {
        message = errorData.detail
      }
    } catch {
      // ignore
    }
    throw new Error(message)
  }

  const data = (await response.json()) as AuthTokenResponse
  setTokens(data.access_token, data.refresh_token)
  return data
}

export async function registerUser(
  email: string,
  fullName: string,
  password: string
): Promise<UserProfile> {
  const response = await fetch(`${API_BASE_URL}/auth/register`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ email, full_name: fullName, password }),
  })

  if (!response.ok) {
    let message = 'Registration failed'
    try {
      const errorData = await response.json()
      if (errorData && typeof errorData.detail === 'string') {
        message = errorData.detail
      }
    } catch {
      // ignore
    }
    throw new Error(message)
  }

  return response.json() as Promise<UserProfile>
}

export async function getCurrentUser(): Promise<UserProfile> {
  return apiGet<UserProfile>('/auth/me')
}

export async function logoutUser(): Promise<void> {
  try {
    await fetch(`${API_BASE_URL}/auth/logout`, {
      method: 'POST',
      credentials: 'include',
      headers: {
        'Content-Type': 'application/json',
        ...getAuthHeaders(),
      },
      body: '{}',
    })
  } catch {
    // ignore
  }
  resetAuthClientState()
}


export interface ForgotPasswordResponse {
  message: string
  reset_token?: string | null
}

export async function requestPasswordReset(email: string): Promise<ForgotPasswordResponse> {
  const response = await fetch(`${API_BASE_URL}/auth/forgot-password`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ email }),
  })

  if (!response.ok) {
    let message = 'Password reset request failed'
    try {
      const errorData = await response.json()
      if (errorData && typeof errorData.detail === 'string') {
        message = errorData.detail
      }
    } catch {
      // ignore
    }
    throw new Error(message)
  }

  return response.json() as Promise<ForgotPasswordResponse>
}

export async function confirmPasswordReset(
  resetToken: string,
  newPassword: string
): Promise<{ status: string }> {
  const response = await fetch(`${API_BASE_URL}/auth/reset-password`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ reset_token: resetToken, new_password: newPassword }),
  })

  if (!response.ok) {
    let message = 'Password reset failed'
    try {
      const errorData = await response.json()
      if (errorData && typeof errorData.detail === 'string') {
        message = errorData.detail
      }
    } catch {
      // ignore
    }
    throw new Error(message)
  }

  return response.json() as Promise<{ status: string }>
}


export type UserStatus = 'ACTIVE' | 'SUSPENDED' | 'DISABLED'
export type UserRole = 'CUSTOMER' | 'ADMIN' | 'FRAUD_ANALYST' | 'AUDITOR'

export interface AdminUser {
  id: string
  email: string
  full_name: string
  role: UserRole | string
  status: UserStatus | string
  mfa_enabled: boolean
  created_at: string
}

export interface LoginHistoryEntry {
  id: string
  user_id: string | null
  email: string
  ip_address: string | null
  user_agent: string | null
  success: boolean
  failure_reason: string | null
  created_at: string
}

export interface ActiveSessionItem {
  id: string
  family_id: string
  user_agent: string | null
  ip_address: string | null
  created_at: string
  expires_at: string
}

export interface ActiveSessionList {
  sessions: ActiveSessionItem[]
  total_active: number
}

function authHeaders(): Record<string, string> {
  const token = getAccessToken()
  return {
    'Content-Type': 'application/json',
    ...(token ? { Authorization: `Bearer ${token}` } : {}),
  }
}

async function handleAdminResponse<T>(response: Response, fallbackMsg: string): Promise<T> {
  if (!response.ok) {
    let message = fallbackMsg
    try {
      const err = await response.json()
      if (err && typeof err.detail === 'string') {
        message = err.detail
      }
    } catch {
      // ignore
    }
    throw new Error(message)
  }
  return response.json() as Promise<T>
}

export async function listAdminUsers(): Promise<AdminUser[]> {
  const res = await fetchWithAuth(`${API_BASE_URL}/admin/users`, { headers: authHeaders() })
  return handleAdminResponse<AdminUser[]>(res, 'Failed to load users')
}

export async function createAdminUser(payload: {
  email: string
  full_name: string
  password: string
  role: UserRole
  status: UserStatus
}): Promise<AdminUser> {
  const res = await fetchWithAuth(`${API_BASE_URL}/admin/users`, {
    method: 'POST',
    headers: authHeaders(),
    body: JSON.stringify(payload),
  })
  return handleAdminResponse<AdminUser>(res, 'Failed to create user')
}

export async function updateAdminUser(
  userId: string,
  payload: { full_name?: string; role?: UserRole; status?: UserStatus }
): Promise<AdminUser> {
  const res = await fetchWithAuth(`${API_BASE_URL}/admin/users/${userId}`, {
    method: 'PATCH',
    headers: authHeaders(),
    body: JSON.stringify(payload),
  })
  return handleAdminResponse<AdminUser>(res, 'Failed to update user')
}

export async function resetAdminUserPassword(userId: string, newPassword: string): Promise<{ status: string }> {
  const res = await fetchWithAuth(`${API_BASE_URL}/admin/users/${userId}/reset-password`, {
    method: 'POST',
    headers: authHeaders(),
    body: JSON.stringify({ new_password: newPassword }),
  })
  return handleAdminResponse<{ status: string }>(res, 'Failed to reset user password')
}

export async function getAdminUserLoginHistory(userId: string): Promise<LoginHistoryEntry[]> {
  const res = await fetchWithAuth(`${API_BASE_URL}/admin/users/${userId}/login-history`, { headers: authHeaders() })
  return handleAdminResponse<LoginHistoryEntry[]>(res, 'Failed to load login history')
}

export async function getAdminUserSessions(userId: string): Promise<ActiveSessionList> {
  const res = await fetchWithAuth(`${API_BASE_URL}/admin/users/${userId}/sessions`, { headers: authHeaders() })
  return handleAdminResponse<ActiveSessionList>(res, 'Failed to load active sessions')
}

export async function revokeAdminUserSession(userId: string, sessionId: string): Promise<void> {
  const res = await fetchWithAuth(`${API_BASE_URL}/admin/users/${userId}/sessions/${sessionId}`, {
    method: 'DELETE',
    headers: authHeaders(),
  })
  if (!res.ok) {
    throw new Error('Failed to revoke session')
  }
}


export interface MfaSetupData {
  secret: string
  otpauth_uri: string
  issuer?: string
}

export async function setupMfa(currentPassword: string): Promise<MfaSetupData> {
  const res = await fetchWithAuth(`${API_BASE_URL}/auth/mfa/setup`, {
    method: 'POST',
    headers: authHeaders(),
    body: JSON.stringify({ current_password: currentPassword }),
  })
  return handleAdminResponse<MfaSetupData>(res, 'Failed to start MFA setup')
}

export async function enableMfa(code: string): Promise<{ status: string; backup_codes: string[] }> {
  const res = await fetchWithAuth(`${API_BASE_URL}/auth/mfa/enable`, { method: 'POST', headers: authHeaders(), body: JSON.stringify({ code }) })
  return handleAdminResponse<{ status: string; backup_codes: string[] }>(res, 'Failed to enable MFA')
}

export async function disableMfa(password: string, code: string): Promise<{ status: string }> {
  const res = await fetchWithAuth(`${API_BASE_URL}/auth/mfa/disable`, { method: 'POST', headers: authHeaders(), body: JSON.stringify({ password, code }) })
  return handleAdminResponse<{ status: string }>(res, 'Failed to disable MFA')
}

export async function regenerateBackupCodes(): Promise<{ backup_codes: string[] }> {
  const res = await fetchWithAuth(`${API_BASE_URL}/auth/mfa/backup-codes/regenerate`, { method: 'POST', headers: authHeaders() })
  return handleAdminResponse<{ backup_codes: string[] }>(res, 'Failed to regenerate backup codes')
}

export async function getMySessions(): Promise<ActiveSessionList> {
  const res = await fetchWithAuth(`${API_BASE_URL}/auth/sessions`, { headers: authHeaders() })
  return handleAdminResponse<ActiveSessionList>(res, 'Failed to load sessions')
}

export async function revokeMySession(sessionId: string): Promise<void> {
  const res = await fetchWithAuth(`${API_BASE_URL}/auth/sessions/${sessionId}`, { method: 'DELETE', headers: authHeaders() })
  if (!res.ok) throw new Error('Failed to revoke session')
}

export async function changePassword(currentPassword: string, newPassword: string): Promise<{ status: string }> {
  const res = await fetchWithAuth(`${API_BASE_URL}/auth/change-password`, { method: 'POST', headers: authHeaders(), body: JSON.stringify({ current_password: currentPassword, new_password: newPassword }) })
  return handleAdminResponse<{ status: string }>(res, 'Failed to change password')
}


export interface BeneficiaryItem {
  id: string
  account_number: string
  name: string
  verified?: boolean
  created_at?: string
}

export async function listBeneficiaries(): Promise<BeneficiaryItem[]> {
  const response = await fetchWithAuth(`${API_BASE_URL}/beneficiaries`)
  if (!response.ok) {
    const errorData: unknown = await response.json().catch(() => null)
    throw new Error(extractProblemMessage(errorData, `Failed to load beneficiaries (HTTP ${response.status})`))
  }
  return response.json() as Promise<BeneficiaryItem[]>
}

// ============================================
// OPERATIONS: FRAUD ALERTS & MAKER-CHECKER
// ============================================

export interface FraudAlertItem {
  id: string
  transaction_id: string | null
  account_id: string
  risk_score: number
  reasons: string[]
  status: string
  analyst_notes?: string | null
  created_at: string
}

export interface ChangeRequestItem {
  id: string
  action: string
  status: string
  requested_by?: string
  approved_by?: string | null
  created_at?: string
}

export async function listFraudAlerts(): Promise<FraudAlertItem[]> {
  const response = await fetchWithAuth(`${API_BASE_URL}/fraud/alerts`)
  if (!response.ok) {
    const errorData: unknown = await response.json().catch(() => null)
    throw new Error(extractProblemMessage(errorData, `Failed to load fraud alerts (HTTP ${response.status})`))
  }
  return response.json() as Promise<FraudAlertItem[]>
}

export async function investigateFraudAlert(alertId: string): Promise<FraudAlertItem> {
  const response = await fetchWithAuth(
    `${API_BASE_URL}/fraud/alerts/${encodeURIComponent(alertId)}/investigate`,
    { method: 'POST' },
  )
  if (!response.ok) {
    const errorData: unknown = await response.json().catch(() => null)
    throw new Error(extractProblemMessage(errorData, `Failed to start investigation (HTTP ${response.status})`))
  }
  return response.json() as Promise<FraudAlertItem>
}

export async function resolveFraudAlert(
  alertId: string,
  decision: 'APPROVED' | 'BLOCKED',
  analystNotes = 'Reviewed by analyst',
): Promise<FraudAlertItem> {
  const response = await fetchWithAuth(
    `${API_BASE_URL}/fraud/alerts/${encodeURIComponent(alertId)}/resolve`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ decision, analyst_notes: analystNotes }),
    },
  )
  if (!response.ok) {
    const errorData: unknown = await response.json().catch(() => null)
    throw new Error(extractProblemMessage(errorData, `Failed to resolve alert (HTTP ${response.status})`))
  }
  return response.json() as Promise<FraudAlertItem>
}

export async function listChangeRequests(): Promise<ChangeRequestItem[]> {
  const response = await fetchWithAuth(`${API_BASE_URL}/admin/change-requests`)
  if (!response.ok) {
    const errorData: unknown = await response.json().catch(() => null)
    throw new Error(extractProblemMessage(errorData, `Failed to load change requests (HTTP ${response.status})`))
  }
  return response.json() as Promise<ChangeRequestItem[]>
}

export async function approveChangeRequest(changeRequestId: string): Promise<ChangeRequestItem> {
  const response = await fetchWithAuth(
    `${API_BASE_URL}/admin/change-requests/${encodeURIComponent(changeRequestId)}/approve`,
    { method: 'POST' },
  )
  if (!response.ok) {
    const errorData: unknown = await response.json().catch(() => null)
    throw new Error(extractProblemMessage(errorData, `Failed to approve change request (HTTP ${response.status})`))
  }
  return response.json() as Promise<ChangeRequestItem>
}

export async function rejectChangeRequest(changeRequestId: string): Promise<ChangeRequestItem> {
  const response = await fetchWithAuth(
    `${API_BASE_URL}/admin/change-requests/${encodeURIComponent(changeRequestId)}/reject`,
    { method: 'POST' },
  )
  if (!response.ok) {
    const errorData: unknown = await response.json().catch(() => null)
    throw new Error(extractProblemMessage(errorData, `Failed to reject change request (HTTP ${response.status})`))
  }
  return response.json() as Promise<ChangeRequestItem>
}


export interface ScheduledTransferItem {
  id: string
  source_account_id: string
  destination_account_id: string
  amount_cents: number
  description: string
  schedule_date: string
  status: string
}

export async function createBeneficiary(payload: {
  account_number: string
  name: string
}): Promise<BeneficiaryItem> {
  const response = await fetchWithAuth(`${API_BASE_URL}/beneficiaries`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  })
  if (!response.ok) {
    const errorData: unknown = await response.json().catch(() => null)
    throw new Error(extractProblemMessage(errorData, `Failed to add beneficiary (HTTP ${response.status})`))
  }
  return response.json() as Promise<BeneficiaryItem>
}

export async function createScheduledTransfer(payload: {
  source_account_id: string
  destination_account_id: string
  amount_cents: number
  description: string
  schedule_date: string
}): Promise<ScheduledTransferItem> {
  const response = await fetchWithAuth(`${API_BASE_URL}/transfers/scheduled`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  })
  if (!response.ok) {
    const errorData: unknown = await response.json().catch(() => null)
    throw new Error(extractProblemMessage(errorData, `Failed to schedule transfer (HTTP ${response.status})`))
  }
  return response.json() as Promise<ScheduledTransferItem>
}

export async function cancelScheduledTransfer(scheduledId: string): Promise<{ id: string; status: string }> {
  const response = await fetchWithAuth(
    `${API_BASE_URL}/transfers/scheduled/${encodeURIComponent(scheduledId)}/cancel`,
    { method: 'POST' },
  )
  if (!response.ok) {
    const errorData: unknown = await response.json().catch(() => null)
    throw new Error(extractProblemMessage(errorData, `Failed to cancel scheduled transfer (HTTP ${response.status})`))
  }
  return response.json() as Promise<{ id: string; status: string }>
}


// ============================================
// NOTIFICATIONS & AML CASES
// ============================================

export interface NotificationItem {
  id: string
  event_type: string
  title: string
  body: string
  read_at: string | null
  created_at?: string
}

export interface AmlCaseItem {
  id: string
  user_id?: string
  status: string
  reason?: string
  created_at?: string
}

export async function listNotifications(): Promise<NotificationItem[]> {
  const response = await fetchWithAuth(`${API_BASE_URL}/notifications`)
  if (!response.ok) {
    const errorData: unknown = await response.json().catch(() => null)
    throw new Error(extractProblemMessage(errorData, `Failed to load notifications (HTTP ${response.status})`))
  }
  return response.json() as Promise<NotificationItem[]>
}

export async function markNotificationRead(notificationId: string): Promise<{ id: string; read_at: string }> {
  const response = await fetchWithAuth(
    `${API_BASE_URL}/notifications/${encodeURIComponent(notificationId)}/read`,
    { method: 'POST' },
  )
  if (!response.ok) {
    const errorData: unknown = await response.json().catch(() => null)
    throw new Error(extractProblemMessage(errorData, `Failed to mark notification read (HTTP ${response.status})`))
  }
  return response.json() as Promise<{ id: string; read_at: string }>
}

export async function listAmlCases(): Promise<AmlCaseItem[]> {
  const response = await fetchWithAuth(`${API_BASE_URL}/compliance/aml/cases`)
  if (!response.ok) {
    const errorData: unknown = await response.json().catch(() => null)
    throw new Error(extractProblemMessage(errorData, `Failed to load AML cases (HTTP ${response.status})`))
  }
  return response.json() as Promise<AmlCaseItem[]>
}

export async function runAmlScan(): Promise<{ alerts_created?: number; cases_created?: number }> {
  const response = await fetchWithAuth(`${API_BASE_URL}/compliance/aml/scan`, {
    method: 'POST',
  })
  if (!response.ok) {
    const errorData: unknown = await response.json().catch(() => null)
    throw new Error(extractProblemMessage(errorData, `Failed to run AML scan (HTTP ${response.status})`))
  }
  return response.json() as Promise<{ alerts_created?: number; cases_created?: number }>
}

// ============================================
async function apiPost<T>(endpoint: string, body: unknown): Promise<T> {
  const response = await fetchWithAuth(`${API_BASE_URL}${endpoint}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  })
  if (!response.ok) {
    let message = response.statusText || `Request failed (${response.status})`
    try {
      const data = await response.json()
      message = extractProblemMessage(data, message)
    } catch {
      // ignore
    }
    throw new Error(message)
  }
  return response.json() as Promise<T>
}

// P1: DISPUTES, KYC & MANUAL DEPOSIT REQUESTS
// ============================================

export async function openDispute(payload: { transaction_id: string; reason: string }) {
  return apiPost<{ dispute_id: string; status: string; provisional_tx_id: string; deadline_at: string }>('/disputes', payload)
}

export async function resolveDispute(disputeId: string, payload: { outcome: string }) {
  return apiPost<{ dispute_id: string; status: string }>(`/disputes/${disputeId}/resolve`, payload)
}

export async function onboardComplianceCustomer(payload: {
  user_id: string
  legal_name: string
  dob: string
  nationality: string
  national_id: string
  address?: string
}) {
  return apiPost<{ customer_id: string; kyc_status: string; risk_rating: string }>('/compliance/customers', payload)
}

export async function verifyCustomerKyc(
  customerId: string,
  payload: { kyc_tier: string; doc_type: string; storage_ref: string; sha256: string },
) {
  return apiPost<{ customer_id: string; kyc_status: string; kyc_tier: string }>(
    `/compliance/customers/${customerId}/verify`,
    payload,
  )
}

export async function screenComplianceName(name: string) {
  return apiPost<Record<string, unknown>>('/compliance/screen', { name })
}

export async function submitManualDepositRequest(payload: {
  account_id: string
  amount_cents: number
  description?: string
  reason: string
}) {
  return apiPost<{ id: string; status: string; request_type: string }>('/admin/change-requests', {
    request_type: 'MANUAL_DEPOSIT',
    target_type: 'ACCOUNT',
    target_id: payload.account_id,
    reason: payload.reason,
    ttl_hours: 24,
    payload: {
      account_id: payload.account_id,
      amount_cents: payload.amount_cents,
      description: payload.description || 'Manual deposit request',
    },
  })
}