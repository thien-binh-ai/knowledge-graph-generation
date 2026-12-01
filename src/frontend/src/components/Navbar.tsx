import React, { useEffect, useState } from 'react'
import { Bot, FileText, Layers, Moon, Network, Settings, Sun } from 'lucide-react'
import { NavLink } from 'react-router'
import { getApiBaseUrl, pingBackend, setApiBaseUrl } from '../api'

interface NavbarProps {
  heldOutCount?: number
}

const TABS: Array<{ id: 'documents' | 'assistant' | 'graph'; label: string; icon: React.ReactNode }> = [
  { id: 'documents', label: 'Documents', icon: <FileText size={15} /> },
  { id: 'assistant', label: 'Assistant', icon: <Bot size={15} /> },
  { id: 'graph', label: 'Graph', icon: <Network size={15} /> },
]

export const Navbar: React.FC<NavbarProps> = ({ heldOutCount = 0 }) => {
  const [online, setOnline] = useState<boolean | null>(null)
  const [showConfig, setShowConfig] = useState(false)
  const [customUrl, setCustomUrl] = useState(getApiBaseUrl())
  const [theme, setTheme] = useState(document.documentElement.dataset.theme ?? 'light')

  const toggleTheme = () => {
    const next = theme === 'dark' ? 'light' : 'dark'
    document.documentElement.dataset.theme = next
    localStorage.setItem('kg_theme', next)
    setTheme(next)
  }

  const checkStatus = async () => setOnline(await pingBackend())

  useEffect(() => {
    checkStatus()
    const interval = setInterval(checkStatus, 10000)
    return () => clearInterval(interval)
  }, [])

  return (
    <header className="header">
      <div className="header-content">
        <div className="brand">
          <span className="brand-mark"><Layers size={16} /></span>
          <span>KG Workbench</span>
        </div>

        <nav className="nav-tabs" aria-label="Sections">
          {TABS.map((t) => (
            <NavLink key={t.id} to={`/${t.id}`} className={({ isActive }) => `nav-tab ${isActive ? 'active' : ''}`}>
              {t.icon}
              <span>{t.label}</span>
              {t.id === 'documents' && heldOutCount > 0 && (
                <span className="nav-count" title={`${heldOutCount} draft(s) waiting for review`}>{heldOutCount}</span>
              )}
            </NavLink>
          ))}
        </nav>

        <div className="header-right">
          <button className="status" onClick={checkStatus} title="Click to recheck the API">
            <span className={`status-dot ${online === null ? 'pending' : online ? 'up' : 'down'}`} />
            <span>{online === null ? 'Connecting' : online ? 'Online' : 'Offline'}</span>
          </button>
          <button
            className="icon-btn"
            onClick={toggleTheme}
            title={theme === 'dark' ? 'Switch to light mode' : 'Switch to dark mode'}
            aria-label={theme === 'dark' ? 'Switch to light mode' : 'Switch to dark mode'}
          >
            {theme === 'dark' ? <Sun size={16} /> : <Moon size={16} />}
          </button>
          <button className="icon-btn" onClick={() => setShowConfig(!showConfig)} title="API settings" aria-label="API settings">
            <Settings size={16} />
          </button>
        </div>
      </div>

      {showConfig && (
        <div className="config-bar">
          <span>Backend URL</span>
          <input
            className="input"
            placeholder="Empty = Vite proxy, or http://localhost:8000"
            value={customUrl}
            onChange={(e) => setCustomUrl(e.target.value)}
          />
          <button
            className="btn btn-primary btn-sm"
            onClick={() => {
              setApiBaseUrl(customUrl)
              setShowConfig(false)
              checkStatus()
            }}
          >
            Save
          </button>
          <button className="btn btn-secondary btn-sm" onClick={() => setShowConfig(false)}>Close</button>
        </div>
      )}
    </header>
  )
}
