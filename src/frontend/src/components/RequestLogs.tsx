import React, { useState } from 'react'
import { ChevronDown, ChevronUp, Copy, Terminal, Trash2 } from 'lucide-react'
import { LogEntry } from '../types'

interface RequestLogsProps {
  logs: LogEntry[]
  onClear: () => void
  isDrawer?: boolean
}

export const RequestLogs: React.FC<RequestLogsProps> = ({ logs, onClear, isDrawer = false }) => {
  const [collapsed, setCollapsed] = useState(false)
  const [expandedId, setExpandedId] = useState<string | null>(null)
  const [copiedId, setCopiedId] = useState<string | null>(null)

  const copyPayload = (id: string, data: unknown) => {
    navigator.clipboard.writeText(JSON.stringify(data, null, 2))
    setCopiedId(id)
    setTimeout(() => setCopiedId(null), 1500)
  }

  if (isDrawer) {
    return (
      <aside className={`log-drawer ${collapsed ? 'collapsed' : ''}`}>
        <div className="log-header" onClick={() => setCollapsed(!collapsed)}>
          <div className="flex-gap">
            <Terminal size={16} color="#60a5fa" />
            <span style={{ fontWeight: 600, fontSize: '0.85rem' }}>API Request Inspector ({logs.length})</span>
          </div>
          <div className="flex-gap" onClick={(e) => e.stopPropagation()}>
            <button className="btn btn-secondary btn-sm" onClick={onClear} title="Clear logs">
              <Trash2 size={12} /> Clear
            </button>
            <button className="btn btn-secondary btn-sm" onClick={() => setCollapsed(!collapsed)}>
              {collapsed ? <ChevronUp size={14} /> : <ChevronDown size={14} />}
            </button>
          </div>
        </div>

        {!collapsed && (
          <div className="log-list">
            {logs.length === 0 ? (
              <div style={{ color: 'var(--text-dim)', padding: '1rem 0' }}>No HTTP requests logged yet.</div>
            ) : (
              logs.slice().reverse().map((log) => renderLogItem(log, expandedId, setExpandedId, copyPayload, copiedId))
            )}
          </div>
        )}
      </aside>
    )
  }

  return (
    <div className="card">
      <div className="card-header flex-between">
        <div className="card-title">
          <Terminal size={18} color="#60a5fa" />
          <span>HTTP Request & Response Log</span>
          <span className="badge badge-blue">{logs.length} calls</span>
        </div>
        <button className="btn btn-secondary btn-sm" onClick={onClear}>
          <Trash2 size={14} /> Clear Logs
        </button>
      </div>
      <div className="card-body" style={{ padding: '0.5rem 1rem' }}>
        {logs.length === 0 ? (
          <div style={{ color: 'var(--text-dim)', padding: '2rem', textAlign: 'center' }}>
            No HTTP requests logged yet. Trigger documents, review or map endpoints to see real payloads.
          </div>
        ) : (
          logs.slice().reverse().map((log) => renderLogItem(log, expandedId, setExpandedId, copyPayload, copiedId))
        )}
      </div>
    </div>
  )
}

function renderLogItem(
  log: LogEntry,
  expandedId: string | null,
  setExpandedId: (id: string | null) => void,
  copyPayload: (id: string, data: unknown) => void,
  copiedId: string | null
) {
  const isExpanded = expandedId === log.id
  const isSuccess = log.status && log.status >= 200 && log.status < 300
  const isClientError = log.status && log.status >= 400 && log.status < 500
  const isServerError = log.status && log.status >= 500

  return (
    <div key={log.id} style={{ borderBottom: '1px solid rgba(255, 255, 255, 0.05)', padding: '0.5rem 0' }}>
      <div
        style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', cursor: 'pointer' }}
        onClick={() => setExpandedId(isExpanded ? null : log.id)}
      >
        <div style={{ display: 'flex', alignItems: 'center', gap: '0.75rem', fontFamily: 'var(--font-mono)', fontSize: '0.8rem' }}>
          <span style={{ color: 'var(--text-dim)' }}>{log.timestamp}</span>
          <span className={`log-method ${log.method}`}>{log.method}</span>
          <span style={{ color: 'var(--text-main)' }}>{log.url}</span>
          {log.status ? (
            <span
              className={`badge ${
                isSuccess ? 'badge-green' : isClientError ? 'badge-yellow' : isServerError ? 'badge-red' : 'badge-blue'
              }`}
            >
              {log.status}
            </span>
          ) : (
            <span className="badge badge-red">ERR</span>
          )}
          {log.durationMs !== undefined && (
            <span style={{ color: 'var(--text-dim)', fontSize: '0.75rem' }}>{log.durationMs}ms</span>
          )}
        </div>
        <button
          className="btn btn-secondary btn-sm"
          style={{ padding: '0.15rem 0.4rem', fontSize: '0.7rem' }}
          onClick={(e) => {
            e.stopPropagation()
            setExpandedId(isExpanded ? null : log.id)
          }}
        >
          {isExpanded ? 'Collapse' : 'Inspect'}
        </button>
      </div>

      {isExpanded && (
        <div style={{ background: '#080d1a', border: '1px solid var(--border)', borderRadius: 6, margin: '0.5rem 0', padding: '0.75rem' }}>
          {log.requestBody !== undefined && (
            <div style={{ marginBottom: '0.75rem' }}>
              <div className="flex-between" style={{ marginBottom: '0.25rem' }}>
                <span style={{ fontSize: '0.75rem', color: 'var(--text-muted)', fontWeight: 600 }}>REQUEST BODY</span>
                <button
                  className="btn btn-secondary btn-sm"
                  style={{ padding: '0.1rem 0.4rem', fontSize: '0.7rem' }}
                  onClick={() => copyPayload(`${log.id}-req`, log.requestBody)}
                >
                  <Copy size={10} /> {copiedId === `${log.id}-req` ? 'Copied!' : 'Copy'}
                </button>
              </div>
              <pre style={{ margin: 0, padding: '0.5rem', background: '#050811', borderRadius: 4, overflowX: 'auto', fontSize: '0.75rem' }}>
                {typeof log.requestBody === 'string' ? log.requestBody : JSON.stringify(log.requestBody, null, 2)}
              </pre>
            </div>
          )}

          <div>
            <div className="flex-between" style={{ marginBottom: '0.25rem' }}>
              <span style={{ fontSize: '0.75rem', color: 'var(--text-muted)', fontWeight: 600 }}>RESPONSE BODY</span>
              {log.responseBody !== undefined && (
                <button
                  className="btn btn-secondary btn-sm"
                  style={{ padding: '0.1rem 0.4rem', fontSize: '0.7rem' }}
                  onClick={() => copyPayload(`${log.id}-res`, log.responseBody)}
                >
                  <Copy size={10} /> {copiedId === `${log.id}-res` ? 'Copied!' : 'Copy'}
                </button>
              )}
            </div>
            <pre style={{ margin: 0, padding: '0.5rem', background: '#050811', borderRadius: 4, overflowX: 'auto', fontSize: '0.75rem' }}>
              {log.error ? (
                <span style={{ color: 'var(--danger)' }}>{log.error}</span>
              ) : log.responseBody !== undefined ? (
                JSON.stringify(log.responseBody, null, 2)
              ) : (
                <span style={{ color: 'var(--text-dim)' }}>Empty response (204 No Content)</span>
              )}
            </pre>
          </div>
        </div>
      )}
    </div>
  )
}
