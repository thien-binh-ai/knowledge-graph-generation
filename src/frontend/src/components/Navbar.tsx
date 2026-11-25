import React, { useEffect, useState } from 'react'
import { Activity, Database, FileText, Layers, Network, Settings, ShieldCheck } from 'lucide-react'
import { getApiBaseUrl, pingBackend, setApiBaseUrl } from '../api'

interface NavbarProps {
  activeTab: 'documents' | 'review' | 'mapping' | 'graph'
  setActiveTab: (tab: 'documents' | 'review' | 'mapping' | 'graph') => void
  heldOutCount?: number
}

export const Navbar: React.FC<NavbarProps> = ({ activeTab, setActiveTab, heldOutCount }) => {
  const [online, setOnline] = useState<boolean | null>(null)
  const [checking, setChecking] = useState(false)
  const [showConfig, setShowConfig] = useState(false)
  const [customUrl, setCustomUrl] = useState(getApiBaseUrl())

  const checkStatus = async () => {
    setChecking(true)
    const isUp = await pingBackend()
    setOnline(isUp)
    setChecking(false)
  }

  useEffect(() => {
    checkStatus()
    const interval = setInterval(checkStatus, 10000)
    return () => clearInterval(interval)
  }, [])

  const handleSaveUrl = () => {
    setApiBaseUrl(customUrl)
    setShowConfig(false)
    checkStatus()
  }

  return (
    <header className="header">
      <div className="header-content">
        <div className="flex-gap">
          <div className="brand">
            <Layers className="text-primary" size={24} color="#3b82f6" />
            <span>KG Workbench</span>
            <span className="brand-badge">Adversarial KG</span>
          </div>

          <div
            style={{ cursor: 'pointer' }}
            onClick={checkStatus}
            title="Click to recheck backend connectivity"
            className={`badge ${
              online === null
                ? 'badge-yellow'
                : online
                ? 'badge-green'
                : 'badge-red'
            }`}
          >
            <Activity size={12} className={checking ? 'spinner' : ''} />
            <span>{online ? 'API Online' : online === false ? 'API Offline' : 'Connecting...'}</span>
          </div>
        </div>

        <nav className="nav-tabs">
          <button
            className={`nav-tab ${activeTab === 'documents' ? 'active' : ''}`}
            onClick={() => setActiveTab('documents')}
          >
            <FileText size={16} />
            <span>Documents (Intake)</span>
          </button>

          <button
            className={`nav-tab ${activeTab === 'review' ? 'active' : ''}`}
            onClick={() => setActiveTab('review')}
          >
            <ShieldCheck size={16} />
            <span>Review Queue</span>
            {heldOutCount !== undefined && heldOutCount > 0 && (
              <span className="badge badge-purple" style={{ padding: '0 0.4rem', fontSize: '0.7rem' }}>
                {heldOutCount}
              </span>
            )}
          </button>

          <button
            className={`nav-tab ${activeTab === 'mapping' ? 'active' : ''}`}
            onClick={() => setActiveTab('mapping')}
          >
            <Database size={16} />
            <span>Semantic Mapping</span>
          </button>

          <button
            className={`nav-tab ${activeTab === 'graph' ? 'active' : ''}`}
            onClick={() => setActiveTab('graph')}
          >
            <Network size={16} />
            <span>Knowledge Graph</span>
          </button>

          <button
            className="nav-tab"
            style={{ padding: '0.5rem' }}
            onClick={() => setShowConfig(!showConfig)}
            title="API Settings"
          >
            <Settings size={16} />
          </button>
        </nav>
      </div>

      {showConfig && (
        <div style={{ background: '#0e1726', borderBottom: '1px solid var(--border)', padding: '0.75rem 1.5rem' }}>
          <div style={{ maxWidth: 800, margin: '0 auto', display: 'flex', gap: '0.75rem', alignItems: 'center' }}>
            <span style={{ fontSize: '0.85rem', color: 'var(--text-muted)', whiteSpace: 'nowrap' }}>
              Backend URL:
            </span>
            <input
              className="input"
              style={{ flex: 1, padding: '0.4rem 0.75rem', fontSize: '0.85rem' }}
              placeholder="Leave empty for Vite proxy (/api) or http://localhost:8000"
              value={customUrl}
              onChange={(e) => setCustomUrl(e.target.value)}
            />
            <button className="btn btn-primary btn-sm" onClick={handleSaveUrl}>
              Save
            </button>
            <button className="btn btn-secondary btn-sm" onClick={() => setShowConfig(false)}>
              Close
            </button>
          </div>
        </div>
      )}
    </header>
  )
}
