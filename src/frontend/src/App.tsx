import React, { useState } from 'react'
import { Navigate, Route, Routes } from 'react-router'
import { AdminPage } from './pages/AdminPage'
import { LoginPage } from './pages/LoginPage'
import { UserChatPage } from './pages/UserChatPage'

interface Toast {
  id: string
  message: string
  type: 'success' | 'error' | 'info'
}

export const App: React.FC = () => {
  const [toasts, setToasts] = useState<Toast[]>([])

  const showToast = (message: string, type: 'success' | 'error' | 'info' = 'info') => {
    const id = Math.random().toString(36).substring(2, 9)
    setToasts((prev) => [...prev, { id, message, type }])
    setTimeout(() => {
      setToasts((prev) => prev.filter((t) => t.id !== id))
    }, 3500)
  }

  return (
    <div className="app">
      <Routes>
        {/* Authentication */}
        <Route path="/login" element={<LoginPage showToast={showToast} />} />

        {/* User page: standalone chat frame + DB-backed conversation history sidebar */}
        <Route path="/user" element={<UserChatPage showToast={showToast} />} />
        <Route path="/user/*" element={<Navigate to="/user" replace />} />

        {/* Admin page: document loading, review queue, and knowledge graph */}
        <Route path="/admin/*" element={<AdminPage showToast={showToast} />} />

        {/* Convenience redirects */}
        <Route path="/" element={<Navigate to="/user" replace />} />
        <Route path="/chat" element={<Navigate to="/user" replace />} />
        <Route path="/assistant" element={<Navigate to="/user" replace />} />
        <Route path="/documents" element={<Navigate to="/admin" replace />} />
        <Route path="/graph" element={<Navigate to="/admin/graph" replace />} />
        <Route path="*" element={<Navigate to="/user" replace />} />
      </Routes>

      {/* Floating Toast Alerts */}
      <div className="toasts" role="status" aria-live="polite">
        {toasts.map((t) => (
          <div key={t.id} className={`toast toast-${t.type}`}>{t.message}</div>
        ))}
      </div>
    </div>
  )
}

export default App
