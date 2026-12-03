import React, { useEffect, useState } from 'react'
import { Lock, LogIn, MessageSquare, RefreshCw } from 'lucide-react'
import { Link, Navigate, Route, Routes, useLocation, useNavigate } from 'react-router'
import { clearAuthSession, getAuthToken, getMe, logout } from '../api'
import { DocumentManager } from '../components/DocumentManager'
import { GraphExplorer } from '../components/GraphExplorer'
import { Navbar } from '../components/Navbar'
import { PromptTracking } from '../components/PromptTracking'
import { ReviewQueue } from '../components/ReviewQueue'
import { useI18n } from '../i18n'
import { AuthUser, DocumentRecord } from '../types'

interface AdminPageProps {
  showToast: (msg: string, type?: 'success' | 'error' | 'info') => void
}

export const AdminPage: React.FC<AdminPageProps> = ({ showToast }) => {
  const { pathname } = useLocation()
  const navigate = useNavigate()
  const { t } = useI18n()
  const [authState, setAuthState] = useState<'checking' | 'ok' | 'unauthenticated' | 'forbidden'>(() =>
    getAuthToken() ? 'checking' : 'unauthenticated'
  )
  const [user, setUser] = useState<AuthUser | null>(null)
  const [heldOutCount, setHeldOutCount] = useState<number>(0)

  const [documents, setDocuments] = useState<DocumentRecord[]>(() => {
    try {
      const saved = localStorage.getItem('kg_docs')
      return saved ? JSON.parse(saved) : []
    } catch {
      return []
    }
  })

  useEffect(() => {
    if (!getAuthToken()) {
      setAuthState('unauthenticated')
      return
    }
    let cancelled = false
    setAuthState('checking')
    getMe()
      .then((me) => {
        if (cancelled) return
        setUser(me)
        setAuthState(me.role === 'ADMIN' ? 'ok' : 'forbidden')
      })
      .catch(() => {
        if (cancelled) return
        clearAuthSession()
        setUser(null)
        setAuthState('unauthenticated')
      })
    return () => {
      cancelled = true
    }
  }, [])

  useEffect(() => {
    try {
      localStorage.setItem('kg_docs', JSON.stringify(documents))
    } catch (e) {
      console.error(e)
    }
  }, [documents])

  const handleLogout = async () => {
    await logout()
    showToast(t('admin.signedOut'), 'info')
    navigate('/login?redirect=/admin', { replace: true })
  }

  if (authState === 'checking') {
    return (
      <div className="login-shell">
        <div className="login-card access-denied">
          <RefreshCw size={22} className="spinner" />
          <p className="muted" style={{ marginTop: '0.75rem' }}>
            {t('admin.verifying')}
          </p>
        </div>
      </div>
    )
  }

  if (authState === 'unauthenticated') {
    const redirect = encodeURIComponent(pathname || '/admin')
    return <Navigate to={`/login?redirect=${redirect}`} replace />
  }

  if (authState === 'forbidden') {
    return (
      <div className="login-shell">
        <div className="login-card access-denied">
          <div className="chat-empty-icon">
            <Lock size={20} />
          </div>
          <h2>{t('admin.requiredTitle')}</h2>
          <p className="muted">
            {t('admin.requiredBody', {
              username: user?.username ?? '',
              role: user?.role === 'ADMIN' ? t('role.ADMIN') : t('role.USER'),
            })}
          </p>
          <div className="access-denied-actions">
            <Link to="/user" className="btn btn-primary">
              <MessageSquare size={15} />
              <span>{t('admin.goToChat')}</span>
            </Link>
            <button
              className="btn btn-secondary"
              onClick={async () => {
                await logout()
                navigate('/login?redirect=/admin', { replace: true })
              }}
            >
              <LogIn size={15} />
              <span>{t('admin.signInAsAdmin')}</span>
            </button>
          </div>
        </div>
      </div>
    )
  }

  const isGraph = pathname.startsWith('/admin/graph')

  const documentsView = (
    <>
      <DocumentManager
        documents={documents}
        setDocuments={setDocuments}
        showToast={showToast}
        userName={user?.username}
      />
      {/* Held-out drafts live with their documents; the section shows only when something waits for review */}
      <section className="review-section" hidden={heldOutCount === 0}>
        <h2 className="section-title">
          {t('admin.needsReview')} <span className="nav-count">{heldOutCount}</span>
        </h2>
        <ReviewQueue showToast={showToast} onQueueUpdate={setHeldOutCount} />
      </section>
    </>
  )

  return (
    <div className="admin-shell">
      <Navbar heldOutCount={heldOutCount} user={user} onLogout={handleLogout} />
      <main className={isGraph ? 'admin-graph-main' : 'container'}>
        <Routes>
          <Route index element={documentsView} />
          <Route path="documents" element={documentsView} />
          <Route path="graph" element={<GraphExplorer showToast={showToast} />} />
          <Route path="prompts" element={<PromptTracking showToast={showToast} />} />
          <Route path="*" element={<Navigate to="/admin" replace />} />
        </Routes>
      </main>
    </div>
  )
}
