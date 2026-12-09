export type AppRouteId =
  | 'dashboard'
  | 'accounts'
  | 'transfers'
  | 'transactions'
  | 'disputes'
  | 'kyc'
  | 'deposit-request'
  | 'fraud'
  | 'monitoring'
  | 'operations'
  | 'users'
  | 'security'

export interface NavItemConfig {
  id: AppRouteId
  path: string
  label: string
  i18nKey: string
  allowedRoles: readonly string[]
}

export const NAV_ITEMS: readonly NavItemConfig[] = [
  {
    id: 'dashboard',
    path: '/dashboard',
    label: 'Dashboard',
    i18nKey: 'nav.dashboard',
    allowedRoles: ['CUSTOMER', 'SUPPORT', 'AUDITOR', 'COMPLIANCE_OFFICER', 'RISK_ANALYST', 'ADMIN'],
  },
  {
    id: 'accounts',
    path: '/accounts',
    label: 'Accounts',
    i18nKey: 'nav.accounts',
    allowedRoles: ['CUSTOMER', 'SUPPORT', 'AUDITOR', 'COMPLIANCE_OFFICER', 'RISK_ANALYST', 'ADMIN'],
  },
  {
    id: 'transfers',
    path: '/transfers',
    label: 'Transfers',
    i18nKey: 'nav.transfers',
    allowedRoles: ['CUSTOMER', 'ADMIN'],
  },
  {
    id: 'transactions',
    path: '/transactions',
    label: 'Transactions',
    i18nKey: 'nav.transactions',
    allowedRoles: ['CUSTOMER', 'SUPPORT', 'AUDITOR', 'COMPLIANCE_OFFICER', 'RISK_ANALYST', 'ADMIN'],
  },
  {
    id: 'disputes',
    path: '/disputes',
    label: 'Disputes',
    i18nKey: 'nav.disputes',
    allowedRoles: ['CUSTOMER', 'SUPPORT', 'AUDITOR', 'COMPLIANCE_OFFICER', 'RISK_ANALYST', 'ADMIN'],
  },
  {
    id: 'kyc',
    path: '/kyc',
    label: 'KYC & Compliance',
    i18nKey: 'nav.kyc',
    allowedRoles: ['AUDITOR', 'COMPLIANCE_OFFICER', 'ADMIN'],
  },
  {
    id: 'deposit-request',
    path: '/deposit-request',
    label: 'Deposit Request',
    i18nKey: 'nav.depositRequest',
    allowedRoles: ['SUPPORT', 'ADMIN'],
  },
  {
    id: 'fraud',
    path: '/fraud',
    label: 'Fraud Detection',
    i18nKey: 'nav.fraud',
    allowedRoles: ['COMPLIANCE_OFFICER', 'RISK_ANALYST', 'ADMIN'],
  },
  {
    id: 'monitoring',
    path: '/monitoring',
    label: 'Event Monitoring',
    i18nKey: 'nav.monitoring',
    allowedRoles: ['SUPPORT', 'AUDITOR', 'COMPLIANCE_OFFICER', 'RISK_ANALYST', 'ADMIN'],
  },
  {
    id: 'operations',
    path: '/operations',
    label: 'Operations',
    i18nKey: 'nav.operations',
    allowedRoles: ['COMPLIANCE_OFFICER', 'RISK_ANALYST', 'ADMIN'],
  },
  {
    id: 'users',
    path: '/users',
    label: 'Users',
    i18nKey: 'nav.users',
    allowedRoles: ['ADMIN'],
  },
  {
    id: 'security',
    path: '/security',
    label: 'Security',
    i18nKey: 'nav.security',
    allowedRoles: ['CUSTOMER', 'SUPPORT', 'AUDITOR', 'COMPLIANCE_OFFICER', 'RISK_ANALYST', 'ADMIN'],
  },
]

export function getVisibleNavItems(role?: string | null): NavItemConfig[] {
  if (!role) {
    return NAV_ITEMS.filter((item) => item.id !== 'users')
  }
  const effectiveRole = role.toUpperCase()
  return NAV_ITEMS.filter((item) => item.allowedRoles.includes(effectiveRole))
}

export function canAccessRoute(role: string | null | undefined, id: AppRouteId): boolean {
  const effectiveRole = (role ?? 'CUSTOMER').toUpperCase()
  const item = NAV_ITEMS.find((entry) => entry.id === id)
  return item ? item.allowedRoles.includes(effectiveRole) : false
}