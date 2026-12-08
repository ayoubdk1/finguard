import { useState } from 'react'
import type { NotificationItem } from '../services/api'

interface NotificationsBellProps {
  notifications: NotificationItem[]
  onMarkRead: (id: string) => Promise<void> | void
}

export function NotificationsBell({ notifications, onMarkRead }: NotificationsBellProps) {
  const [open, setOpen] = useState(false)
  const unreadCount = notifications.filter((n) => !n.read_at).length

  return (
    <div className="notif-wrapper">
      <button
        type="button"
        className="secondary-button"
        aria-label="Notifications"
        aria-expanded={open}
        onClick={() => setOpen((prev) => !prev)}
      >
        Notifications
        {unreadCount > 0 && <span className="notif-badge">{unreadCount}</span>}
      </button>

      {open && (
        <div className="notif-popover" role="region" aria-label="Notifications list">
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '0.5rem' }}>
            <strong>Notifications ({notifications.length})</strong>
            <button type="button" className="secondary-button" onClick={() => setOpen(false)}>
              Close
            </button>
          </div>

          {notifications.length === 0 ? (
            <p className="security-subtitle" style={{ margin: 0 }}>No notifications yet.</p>
          ) : (
            notifications.map((n) => (
              <div key={n.id} className="notif-item">
                <div>
                  <div style={{ fontWeight: n.read_at ? 500 : 700, fontSize: '0.88rem' }}>{n.title}</div>
                  <div className="security-session-sub">{n.body}</div>
                </div>
                {!n.read_at && (
                  <button
                    type="button"
                    className="secondary-button"
                    style={{ padding: '0.2rem 0.5rem', fontSize: '0.75rem' }}
                    onClick={() => void onMarkRead(n.id)}
                  >
                    Mark read
                  </button>
                )}
              </div>
            ))
          )}
        </div>
      )}
    </div>
  )
}
