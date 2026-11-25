import React, { useEffect, useRef, useState } from 'react'
import { Check, Copy, FileText, FileUp, RefreshCw, Trash2, Upload } from 'lucide-react'
import { deleteDocument, getDocuments, uploadDocument, uploadNewVersion } from '../api'
import { DocumentRecord } from '../types'

interface DocumentManagerProps {
  documents: DocumentRecord[]
  setDocuments: React.Dispatch<React.SetStateAction<DocumentRecord[]>>
  showToast: (msg: string, type?: 'success' | 'error' | 'info') => void
}

const ACCEPT = '.pdf,.md,.txt'

const STATE_LABEL: Record<string, { label: string; tone: string }> = {
  Uploaded: { label: 'Parsing', tone: 'badge-blue' },
  Parsed: { label: 'Queued', tone: 'badge-blue' },
  Building: { label: 'Building', tone: 'badge-yellow' },
  Built: { label: 'Built', tone: 'badge-green' },
  Deleted: { label: 'Deleted', tone: 'badge-red' },
}

export const DocumentManager: React.FC<DocumentManagerProps> = ({ documents, setDocuments, showToast }) => {
  const [uploading, setUploading] = useState(false)
  const [dragging, setDragging] = useState(false)
  const [busyId, setBusyId] = useState<string | null>(null)
  const [copiedId, setCopiedId] = useState<string | null>(null)
  const [showDeleted, setShowDeleted] = useState(false)
  const uploadInput = useRef<HTMLInputElement>(null)
  const versionInput = useRef<HTMLInputElement>(null)
  const versionTarget = useRef<string | null>(null)

  const fetchDocs = async () => {
    try {
      setDocuments(await getDocuments())
    } catch {
      // the status dot in the header already shows when the API is down
    }
  }

  useEffect(() => {
    fetchDocs()
    const timer = setInterval(fetchDocs, 4000)
    return () => clearInterval(timer)
  }, [])

  const upload = async (file?: File | null) => {
    if (!file) return
    setUploading(true)
    try {
      const res = await uploadDocument(file)
      setDocuments((prev) => [{ id: res.id, filename: file.name, state: res.state, version: 1 }, ...prev])
      showToast(`${file.name} uploaded. Building its knowledge graph…`, 'success')
    } catch (err: any) {
      showToast(err.message || 'Upload failed', 'error')
    } finally {
      setUploading(false)
      if (uploadInput.current) uploadInput.current.value = ''
    }
  }

  const uploadVersion = async (file?: File | null) => {
    const id = versionTarget.current
    if (!file || !id) return
    setBusyId(id)
    try {
      const res = await uploadNewVersion(id, file)
      setDocuments((prev) => prev.map((d) => (d.id === id ? { ...d, state: res.state, queued: res.queued } : d)))
      showToast(res.queued ? 'New version queued until the current build finishes' : 'New version uploaded', 'success')
    } catch (err: any) {
      showToast(err.message || 'Could not upload the new version', 'error')
    } finally {
      setBusyId(null)
      versionTarget.current = null
      if (versionInput.current) versionInput.current.value = ''
    }
  }

  const remove = async (doc: DocumentRecord) => {
    if (!confirm(`Delete "${doc.filename}"? Facts that only this document supports will be retired from the graph.`)) return
    setBusyId(doc.id)
    try {
      await deleteDocument(doc.id)
      setDocuments((prev) => prev.map((d) => (d.id === doc.id ? { ...d, state: 'Deleted' } : d)))
      showToast(`Deleted ${doc.filename}`, 'success')
    } catch (err: any) {
      showToast(err.message || 'Delete failed', 'error')
    } finally {
      setBusyId(null)
    }
  }

  const copyId = (id: string) => {
    navigator.clipboard.writeText(id)
    setCopiedId(id)
    setTimeout(() => setCopiedId(null), 1500)
  }

  const deletedCount = documents.filter((d) => d.state === 'Deleted').length
  const visible = documents.filter((d) => showDeleted || d.state !== 'Deleted')

  return (
    <div className="docs">
      <div className="page-head">
        <div>
          <h1 className="page-title">Documents</h1>
          <p className="page-sub">Each upload is parsed, drafted by Agent 1 and verified by Agent 2 before it reaches the graph.</p>
        </div>
      </div>

      <div
        className={`dropzone ${dragging ? 'dragging' : ''} ${uploading ? 'busy' : ''}`}
        role="button"
        tabIndex={0}
        onClick={() => !uploading && uploadInput.current?.click()}
        onKeyDown={(e) => (e.key === 'Enter' || e.key === ' ') && !uploading && uploadInput.current?.click()}
        onDragOver={(e) => {
          e.preventDefault()
          setDragging(true)
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={(e) => {
          e.preventDefault()
          setDragging(false)
          if (!uploading) upload(e.dataTransfer.files?.[0])
        }}
      >
        <span className="dropzone-icon">{uploading ? <RefreshCw size={18} className="spinner" /> : <Upload size={18} />}</span>
        <div>
          <div className="dropzone-title">{uploading ? 'Uploading…' : 'Drop a document here, or click to choose'}</div>
          <div className="dropzone-sub">PDF, Markdown or plain text</div>
        </div>
        <input ref={uploadInput} type="file" accept={ACCEPT} hidden onChange={(e) => upload(e.target.files?.[0])} />
      </div>

      <input ref={versionInput} type="file" accept={ACCEPT} hidden onChange={(e) => uploadVersion(e.target.files?.[0])} />

      {visible.length === 0 ? (
        <p className="docs-empty">No documents yet.</p>
      ) : (
        <div className="doc-list">
          {visible.map((doc) => {
            const state = STATE_LABEL[doc.state] ?? { label: doc.state, tone: 'badge-blue' }
            const deleted = doc.state === 'Deleted'
            return (
              <div key={doc.id} className={`doc-row ${deleted ? 'deleted' : ''}`}>
                <FileText size={18} className="doc-icon" />
                <div className="doc-main">
                  <div className="doc-name" title={doc.filename}>{doc.filename}</div>
                  <div className="doc-meta">
                    <button className="doc-id" onClick={() => copyId(doc.id)} title="Copy document id">
                      {doc.id.slice(0, 8)} {copiedId === doc.id ? <Check size={11} /> : <Copy size={11} />}
                    </button>
                    {doc.version && doc.version > 1 && <span>v{doc.version}</span>}
                    {doc.passage_count !== undefined && <span>{doc.passage_count} passages</span>}
                  </div>
                </div>
                <span className={`badge ${state.tone}`}>
                  {doc.state === 'Building' && <RefreshCw size={10} className="spinner" />}
                  {state.label}
                  {doc.queued ? ' · new version queued' : ''}
                </span>
                {!deleted && (
                  <div className="doc-actions">
                    <button
                      className="icon-btn"
                      title="Upload a new version"
                      aria-label={`Upload a new version of ${doc.filename}`}
                      disabled={busyId === doc.id}
                      onClick={() => {
                        versionTarget.current = doc.id
                        versionInput.current?.click()
                      }}
                    >
                      <FileUp size={15} />
                    </button>
                    <button
                      className="icon-btn icon-btn-danger"
                      title="Delete"
                      aria-label={`Delete ${doc.filename}`}
                      disabled={busyId === doc.id}
                      onClick={() => remove(doc)}
                    >
                      <Trash2 size={15} />
                    </button>
                  </div>
                )}
              </div>
            )
          })}
        </div>
      )}

      {deletedCount > 0 && (
        <button className="link-btn docs-toggle" onClick={() => setShowDeleted(!showDeleted)}>
          {showDeleted ? 'Hide' : 'Show'} {deletedCount} deleted
        </button>
      )}
    </div>
  )
}
