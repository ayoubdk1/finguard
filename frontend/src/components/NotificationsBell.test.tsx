import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { NotificationsBell } from './NotificationsBell'

describe('NotificationsBell', () => {
  it('shows unread badge and marks notifications read', async () => {
    const user = userEvent.setup()
    const onMarkRead = vi.fn().mockResolvedValue(undefined)

    render(
      <NotificationsBell
        notifications={[
          {
            id: 'n1',
            event_type: 'TRANSFER_POSTED',
            title: 'Transfer Posted',
            body: '10.000 TND sent',
            read_at: null,
          },
          {
            id: 'n2',
            event_type: 'LOGIN',
            title: 'New Sign-in',
            body: 'Chrome on Windows',
            read_at: '2026-12-08T10:00:00Z',
          },
        ]}
        onMarkRead={onMarkRead}
      />,
    )

    const bell = screen.getByRole('button', { name: /Notifications/i })
    expect(bell.textContent).toContain('1')

    await user.click(bell)
    expect(screen.getByText('Transfer Posted')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: /Mark read/i }))
    expect(onMarkRead).toHaveBeenCalledWith('n1')
  })
})
