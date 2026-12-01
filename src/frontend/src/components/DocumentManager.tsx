import React, { useEffect, useRef, useState } from 'react'
import { Check, Copy, FileText, FileUp, RefreshCw, Trash2, Upload } from 'lucide-react'
import { deleteDocument, getDocuments, uploadDocuments, uploadNewVersion } from '../api'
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

// The stage percentages are fixed milestones, not time estimates; only the draft count measures real work.
function progressOf(doc: DocumentRecord): { percent: number; text: string } {
  if (doc.state === 'Built') return { percent: 100, text: 'Done' }
  if (doc.state === 'Uploaded') return { percent: 5, text: 'Parsing' }
  if (doc.state === 'Parsed') return { percent: 10, text: 'Waiting to build' }
  const total = doc.drafts_total ?? 0
  if (!total) return { percent: 15, text: 'Drafting' }
  const done = doc.drafts_done ?? 0
  const held = doc.drafts_held_out ?? 0
  return {
    percent: 20 + Math.floor((80 * done) / total),
    text: `${done} of ${total} drafts finished${held ? `, ${held} waiting for review` : ''}`,
  }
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

  const upload = async (list?: FileList | null) => {
    const files = Array.from(list ?? [])
    if (!files.length) return
    setUploading(true)
    try {
      const results = await uploadDocuments(files)
      const added = results.flatMap((r) =>
        r.error === undefined ? [{ id: r.id, filename: r.filename, state: r.state, version: 1 }] : []
      )
      const failed = results.flatMap((r) => (r.error === undefined ? [] : [`${r.filename}: ${r.error}`]))
      setDocuments((prev) => [...[...added].reverse(), ...prev])
      const done = added.length === 1 ? `${added[0].filename} uploaded` : `${added.length} documents uploaded`
      if (!failed.length) showToast(`${done}. Building the knowledge graph…`, 'success')
      else showToast(`${added.length ? `${done}. ` : ''}Not uploaded: ${failed.join('; ')}`, 'error')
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
          if (!uploading) upload(e.dataTransfer.files)
        }}
      >
        <span className="dropzone-icon">{uploading ? <RefreshCw size={18} className="spinner" /> : <Upload size={18} />}</span>
        <div>
          <div className="dropzone-title">{uploading ? 'Uploading…' : 'Drop documents here, or click to choose'}</div>
          <div className="dropzone-sub">PDF, Markdown or plain text</div>
        </div>
        <input ref={uploadInput} type="file" accept={ACCEPT} multiple hidden onChange={(e) => upload(e.target.files)} />
      </div>

      <input ref={versionInput} type="file" accept={ACCEPT} hidden onChange={(e) => uploadVersion(e.target.files?.[0])} />

      {visible.length === 0 ? (
        <p className="docs-empty">No documents yet.</p>
      ) : (
        <div className="doc-list">
          {visible.map((doc) => {
            const state = STATE_LABEL[doc.state] ?? { label: doc.state, tone: 'badge-blue' }
            const deleted = doc.state === 'Deleted'
            const progress = progressOf(doc)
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
                  {!deleted && (
                    <div className="doc-progress">
                      <progress
                        className={doc.state === 'Built' ? 'complete' : ''}
                        max={100}
                        value={progress.percent}
                        aria-label={`Build progress of ${doc.filename}`}
                        aria-valuetext={`${progress.percent}%, ${progress.text}`}
                      />
                      <span>{progress.percent}% · {progress.text}</span>
                    </div>
                  )}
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
