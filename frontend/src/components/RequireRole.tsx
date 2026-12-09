import React from 'react'
import { Navigate } from 'react-router-dom'
import { canAccessRoute, type AppRouteId } from '../navigation/navConfig'

interface RequireRoleProps {
  routeId: AppRouteId
  role?: string | null
  children: React.ReactNode
}

export function RequireRole({ routeId, role, children }: RequireRoleProps) {
  if (role && !canAccessRoute(role, routeId)) {
    return <Navigate to="/dashboard" replace />
  }
  return <>{children}</>
}