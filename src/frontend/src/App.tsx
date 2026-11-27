import React, { useEffect, useState } from 'react'
import { AssistantChat } from './components/AssistantChat'
import { DocumentManager } from './components/DocumentManager'
import { GraphExplorer } from './components/GraphExplorer'
import { MappingChat } from './components/MappingChat'
import { Navbar, Tab } from './components/Navbar'
import { ReviewQueue } from './components/ReviewQueue'
import { DocumentRecord } from './types'

interface Toast {
  id: string
  message: string
  type: 'success' | 'error' | 'info'
}

export const App: React.FC = () => {
  const [activeTab, setActiveTab] = useState<Tab>('documents')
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
    <div className="app">
      <Navbar activeTab={activeTab} setActiveTab={setActiveTab} heldOutCount={heldOutCount} />

      <main className={activeTab === 'mapping' || activeTab === 'assistant' ? 'container container-chat' : 'container'}>
        {activeTab === 'documents' && (
          <>
            <DocumentManager documents={documents} setDocuments={setDocuments} showToast={showToast} />
            {/* Held-out drafts live with their documents; the section shows only when something waits for review */}
            <section className="review-section" hidden={heldOutCount === 0}>
              <h2 className="section-title">Needs review <span className="nav-count">{heldOutCount}</span></h2>
              <ReviewQueue showToast={showToast} onQueueUpdate={setHeldOutCount} />
            </section>
          </>
        )}

        {activeTab === 'assistant' && <AssistantChat showToast={showToast} />}
        {activeTab === 'mapping' && <MappingChat showToast={showToast} />}

        {activeTab === 'graph' && (
          <GraphExplorer showToast={showToast} />
        )}
      </main>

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
