import React, { useEffect, useState } from 'react'
import { DocumentManager } from './components/DocumentManager'
import { GraphExplorer } from './components/GraphExplorer'
import { MappingTester } from './components/MappingTester'
import { Navbar } from './components/Navbar'
import { ReviewQueue } from './components/ReviewQueue'
import { DocumentRecord } from './types'

interface Toast {
  id: string
  message: string
  type: 'success' | 'error' | 'info'
}

export const App: React.FC = () => {
  const [activeTab, setActiveTab] = useState<'documents' | 'review' | 'mapping' | 'graph'>('documents')
  const [toasts, setToasts] = useState<Toast[]>([])
  const [heldOutCount, setHeldOutCount] = useState<number>(0)

  // Persist tracked documents in localStorage for convenience during testing
  const [documents, setDocuments] = useState<DocumentRecord[]>(() => {
    try {
      const saved = localStorage.getItem('kg_docs')
      return saved ? JSON.parse(saved) : []
    } catch {
      return []
    }
  })

  useEffect(() => {
    try {
      localStorage.setItem('kg_docs', JSON.stringify(documents))
    } catch (e) {
      console.error(e)
    }
  }, [documents])

  const showToast = (message: string, type: 'success' | 'error' | 'info' = 'info') => {
    const id = Math.random().toString(36).substring(2, 9)
    setToasts((prev) => [...prev, { id, message, type }])
    setTimeout(() => {
      setToasts((prev) => prev.filter((t) => t.id !== id))
    }, 3500)
  }

  return (
    <div style={{ minHeight: '100vh', paddingBottom: '2rem' }}>
      <Navbar
        activeTab={activeTab}
        setActiveTab={setActiveTab}
        heldOutCount={heldOutCount}
      />

      <main className="container">
        {activeTab === 'documents' && (
          <DocumentManager
            documents={documents}
            setDocuments={setDocuments}
            showToast={showToast}
          />
        )}

        {activeTab === 'review' && (
          <ReviewQueue
            showToast={showToast}
            onQueueUpdate={(count) => setHeldOutCount(count)}
          />
        )}

        {activeTab === 'mapping' && (
          <MappingTester showToast={showToast} />
        )}

        {activeTab === 'graph' && (
          <GraphExplorer showToast={showToast} />
        )}
      </main>

      {/* Floating Toast Alerts */}
      <div
        style={{
          position: 'fixed',
          top: '4.5rem',
          right: '1.5rem',
          display: 'flex',
          flexDirection: 'column',
          gap: '0.5rem',
          zIndex: 100,
        }}
      >
        {toasts.map((t) => (
          <div
            key={t.id}
            className={`badge ${
              t.type === 'success' ? 'badge-green' : t.type === 'error' ? 'badge-red' : 'badge-blue'
            }`}
            style={{
              padding: '0.6rem 1rem',
              fontSize: '0.85rem',
              boxShadow: '0 8px 24px rgba(0, 0, 0, 0.4)',
              backdropFilter: 'blur(8px)',
            }}
          >
            {t.message}
          </div>
        ))}
      </div>
    </div>
  )
}
export default App
