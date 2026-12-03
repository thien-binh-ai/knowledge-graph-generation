import React, { useEffect, useRef, useState } from 'react'
import {
  Check,
  ChevronDown,
  FileText,
  ListChecks,
  LogOut,
  MessageSquare,
  Monitor,
  Moon,
  Network,
  RefreshCw,
  Server,
  Settings,
  Shield,
  Sun,
} from 'lucide-react'
import { Link, NavLink, useLocation } from 'react-router'
import { getApiBaseUrl, pingBackend, setApiBaseUrl } from '../api'
import { useI18n } from '../i18n'
import { applyThemePreference, getThemePreference, ThemePreference } from '../theme'
import { AuthUser } from '../types'

interface NavbarProps {
  heldOutCount?: number
  user?: AuthUser | null
  onLogout?: () => void
}

export const Navbar: React.FC<NavbarProps> = ({ heldOutCount = 0, user, onLogout }) => {
  const { pathname } = useLocation()
  const { lang, setLang, t } = useI18n()
  const [online, setOnline] = useState<boolean | null>(null)
  const [checkingApi, setCheckingApi] = useState(false)
  const [menuOpen, setMenuOpen] = useState(false)
  const [customUrl, setCustomUrl] = useState(getApiBaseUrl())
  const [urlSaved, setUrlSaved] = useState(false)
  const [theme, setTheme] = useState<ThemePreference>(getThemePreference)
  const menuRef = useRef<HTMLDivElement>(null)

  const applyTheme = (next: ThemePreference) => {
    applyThemePreference(next)
    setTheme(next)
  }

  const checkStatus = async () => {
    setCheckingApi(true)
    try {
      setOnline(await pingBackend())
    } finally {
      setCheckingApi(false)
    }
  }

  useEffect(() => {
    checkStatus()
    const interval = setInterval(checkStatus, 10000)
    return () => clearInterval(interval)
  }, [])

  // Close settings dropdown on outside click or Escape
  useEffect(() => {
    if (!menuOpen) return
    const onPointerDown = (e: MouseEvent) => {
      if (menuRef.current && !menuRef.current.contains(e.target as Node)) {
        setMenuOpen(false)
      }
    }
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setMenuOpen(false)
    }
    document.addEventListener('mousedown', onPointerDown)
    document.addEventListener('keydown', onKeyDown)
    return () => {
      document.removeEventListener('mousedown', onPointerDown)
      document.removeEventListener('keydown', onKeyDown)
    }
  }, [menuOpen])

  const docsActive = pathname === '/admin' || pathname === '/admin/' || pathname === '/admin/documents'
  const isWide = pathname.startsWith('/admin/graph')

  const saveUrl = () => {
    setApiBaseUrl(customUrl)
    setUrlSaved(true)
    setTimeout(() => setUrlSaved(false), 1500)
    checkStatus()
  }

  return (
    <header className="header">
      <div className={`header-content${isWide ? ' header-wide' : ''}`}>
        <div className="header-left">
          <Link to="/admin" className="brand">
            <img className="brand-logo" src="/certabot-mark.png" alt="" width={28} height={28} />
            <span>{t('nav.brand')}</span>
          </Link>

          <span className="header-divider" aria-hidden="true" />

          <nav className="nav-tabs" aria-label="Admin sections">
            <NavLink to="/admin" end className={`nav-tab ${docsActive ? 'active' : ''}`}>
              <FileText size={14} />
              <span>{t('nav.documents')}</span>
              {heldOutCount > 0 && (
                <span className="nav-count" title={t('nav.waitingReview', { count: heldOutCount })}>{heldOutCount}</span>
              )}
            </NavLink>
            <NavLink to="/admin/graph" className={({ isActive }) => `nav-tab ${isActive ? 'active' : ''}`}>
              <Network size={14} />
              <span>{t('nav.graph')}</span>
            </NavLink>
            <NavLink to="/admin/prompts" className={({ isActive }) => `nav-tab ${isActive ? 'active' : ''}`}>
              <ListChecks size={14} />
              <span>{t('nav.prompts')}</span>
            </NavLink>
          </nav>
        </div>

        <div className="header-right">
          <Link to="/user" className="nav-ghost-link" title={t('nav.openUserChat')}>
            <MessageSquare size={14} />
            <span>{t('nav.userChat')}</span>
          </Link>

          <span className="header-divider" aria-hidden="true" />

          <div className="lang-toggle-group" role="group" aria-label={t('nav.language')}>
            <button
              type="button"
              className={`lang-pill ${lang === 'en' ? 'active' : ''}`}
              onClick={() => setLang('en')}
              aria-pressed={lang === 'en'}
            >
              EN
            </button>
            <button
              type="button"
              className={`lang-pill ${lang === 'vi' ? 'active' : ''}`}
              onClick={() => setLang('vi')}
              aria-pressed={lang === 'vi'}
            >
              VI
            </button>
          </div>

          {/* Settings Dropdown Trigger + Menu */}
          <div className="settings-menu-wrap" ref={menuRef}>
            <button
              type="button"
              className={`settings-trigger ${menuOpen ? 'open' : ''}`}
              onClick={() => setMenuOpen((o) => !o)}
              aria-haspopup="menu"
              aria-expanded={menuOpen}
              aria-label={t('nav.settings')}
              title={t('nav.settings')}
            >
              <span className={`status-dot ${online === null ? 'pending' : online ? 'up' : 'down'}`} />
              <Settings size={15} />
              <ChevronDown size={13} className="settings-chevron" />
            </button>

            {menuOpen && (
              <div className="settings-dropdown" role="menu" aria-label={t('nav.settings')}>
                {user && (
                  <div className="sd-section sd-account">
                    <div className="sd-avatar">
                      <Shield size={14} />
                    </div>
                    <div className="sd-account-info">
                      <div className="sd-account-name">{user.username}</div>
                      <div className="sd-account-role">
                        {user.role === 'ADMIN' ? t('role.ADMIN') : t('role.USER')}
                      </div>
                    </div>
                  </div>
                )}

                <div className="sd-section">
                  <div className="sd-label">{t('nav.appearance')}</div>
                  <div className="sd-theme-grid">
                    <button
                      type="button"
                      role="menuitemradio"
                      aria-checked={theme === 'light'}
                      className={`sd-choice ${theme === 'light' ? 'active' : ''}`}
                      onClick={() => applyTheme('light')}
                    >
                      <Sun size={13} />
                      <span>{t('nav.light')}</span>
                    </button>
                    <button
                      type="button"
                      role="menuitemradio"
                      aria-checked={theme === 'dark'}
                      className={`sd-choice ${theme === 'dark' ? 'active' : ''}`}
                      onClick={() => applyTheme('dark')}
                    >
                      <Moon size={13} />
                      <span>{t('nav.dark')}</span>
                    </button>
                    <button
                      type="button"
                      role="menuitemradio"
                      aria-checked={theme === 'system'}
                      className={`sd-choice ${theme === 'system' ? 'active' : ''}`}
                      onClick={() => applyTheme('system')}
                    >
                      <Monitor size={13} />
                      <span>{t('nav.system')}</span>
                    </button>
                  </div>
                </div>

                <div className="sd-section">
                  <div className="sd-label-row">
                    <span className="sd-label">{t('nav.backendApi')}</span>
                    <button
                      type="button"
                      className="sd-status-btn"
                      onClick={checkStatus}
                      disabled={checkingApi}
                      title={t('nav.recheckConn')}
                    >
                      <span className={`status-dot ${online === null ? 'pending' : online ? 'up' : 'down'}`} />
                      <span>{online === null ? t('nav.checking') : online ? t('nav.online') : t('nav.offline')}</span>
                      <RefreshCw size={11} className={checkingApi ? 'spinner' : ''} />
                    </button>
                  </div>
                  <div className="sd-api-row">
                    <Server size={13} className="sd-api-icon" />
                    <input
                      className="sd-input"
                      placeholder={t('nav.defaultProxy')}
                      value={customUrl}
                      onChange={(e) => setCustomUrl(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter') saveUrl()
                      }}
                    />
                    <button type="button" className="sd-save-btn" onClick={saveUrl}>
                      {urlSaved ? <Check size={13} /> : t('nav.save')}
                    </button>
                  </div>
                </div>

                {onLogout && (
                  <div className="sd-section sd-footer">
                    <button
                      type="button"
                      role="menuitem"
                      className="sd-item sd-item-danger"
                      onClick={() => {
                        setMenuOpen(false)
                        onLogout()
                      }}
                    >
                      <LogOut size={14} />
                      <span>{t('nav.signOut')}</span>
                    </button>
                  </div>
                )}
              </div>
            )}
          </div>
        </div>
      </div>
    </header>
  )
}
