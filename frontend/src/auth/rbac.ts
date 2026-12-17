/**
 * Espejo frontend de backend/app/rbac.py ROLE_PERMISSIONS.
 *
 * El backend es la FUENTE DE VERDAD: este mirror solo sirve para ocultar
 * acciones que el usuario no puede ejecutar (UX). Si el mirror se equivoca,
 * el backend responderá 403 y la UI mostrará el error.
 */

export const PERMISSIONS = [
  'company_manage', 'user_manage',
  'client_read', 'client_write',
  'loan_read', 'loan_write', 'loan_approve', 'loan_restructure',
  'payment_register', 'collection_manage',
  'accounting_read', 'accounting_write',
  'investor_read', 'investor_manage',
  'report_read', 'audit_read', 'superadmin',
  'portal_read', 'portal_write',
] as const

export type Permission = (typeof PERMISSIONS)[number]

export const ROLE_PERMISSIONS: Record<string, readonly Permission[]> = {
  company_admin: [
    'company_manage', 'user_manage', 'client_read', 'client_write',
    'loan_read', 'loan_write', 'loan_approve', 'loan_restructure',
    'payment_register', 'collection_manage', 'accounting_read',
    'accounting_write', 'investor_read', 'investor_manage',
    'report_read', 'audit_read',
  ],
  manager: [
    'client_read', 'client_write', 'loan_read', 'loan_write', 'loan_approve',
    'loan_restructure', 'payment_register', 'collection_manage',
    'accounting_read', 'investor_read', 'report_read',
  ],
  credit_officer: [
    'client_read', 'client_write', 'loan_read', 'loan_write',
    'payment_register', 'report_read',
  ],
  cashier: ['client_read', 'loan_read', 'payment_register'],
  collector: ['client_read', 'loan_read', 'payment_register', 'collection_manage'],
  accountant: [
    'client_read', 'loan_read', 'accounting_read', 'accounting_write', 'report_read',
  ],
  auditor: ['client_read', 'loan_read', 'accounting_read', 'report_read', 'audit_read'],
  client: ['portal_read', 'portal_write'],
  investor: ['investor_read'],
  superadmin: [...PERMISSIONS], // '*' en el backend
}

export function permissionsForRole(role: string): readonly Permission[] {
  return ROLE_PERMISSIONS[role] ?? []
}