import { render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import SecuritySettings from './SecuritySettings'
import { formatSessionDevice } from './utils/sessionDevice'

vi.mock('./services/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('./services/api')>()
  return {
    ...actual,
    getMySessions: vi.fn().mockResolvedValue({
      sessions: [
        {
          id: 'sess-1',
          family_id: 'fam-1',
          user_agent: 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/158.0.0.0 Safari/537.36',
          ip_address: '172.18.0.1',
          created_at: '2026-12-01T10:00:00Z',
          expires_at: '2026-12-08T10:00:00Z',
        },
      ],
      total_active: 1,
    }),
  }
})

describe('SecuritySettings', () => {
  it('formats user-agent strings into readable device names', () => {
    expect(
      formatSessionDevice('Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/158.0.0.0 Safari/537.36'),
    ).toBe('Chrome on Windows')
    expect(formatSessionDevice('Mozilla/5.0 (X11; Linux x86_64) Firefox/132.0')).toBe('Firefox on Linux')
    expect(formatSessionDevice(null)).toBe('Unknown device')
  })

  it('renders FinGuard panel cards and human-readable sessions', async () => {
    render(<SecuritySettings currentUser={{ email: 'a@b.com', mfa_enabled: false }} onUserUpdated={vi.fn()} />)

    expect(screen.getByRole('heading', { name: 'Two-Factor Authentication (MFA)' })).toBeTruthy()
    expect(screen.getByRole('heading', { name: 'Change Password' })).toBeTruthy()
    expect(await screen.findByText('Chrome on Windows')).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Set up MFA' }).className).toContain('primary-button')
  })
})
