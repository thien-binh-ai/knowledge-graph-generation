import React, { useEffect, useState } from 'react'
import {
  AlertTriangle,
  CheckCircle2,
  ChevronRight,
  Edit3,
  Info,
  RefreshCw,
  ShieldAlert,
  Sparkles,
  UserCheck,
  XCircle,
} from 'lucide-react'
import { approveHeldOut, autoApproveAll, discardHeldOut, getHeldOut } from '../api'
import { HeldOutItem } from '../types'

interface ReviewQueueProps {
  showToast: (msg: string, type?: 'success' | 'error' | 'info') => void
  onQueueUpdate?: (count: number) => void
}

export const ReviewQueue: React.FC<ReviewQueueProps> = ({ showToast, onQueueUpdate }) => {
  const [items, setItems] = useState<HeldOutItem[]>([])
  const [nextCursor, setNextCursor] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)
  const [reviewerName, setReviewerName] = useState('curator-alice')

  // Selected item for inspection / editing
  const [selectedItem, setSelectedItem] = useState<HeldOutItem | null>(null)
  const [isEditing, setIsEditing] = useState(false)
  const [editForm, setEditForm] = useState<{
    name: string
    type: string
    keywords: string
    invariants: string
    facts: string
  }>({
    name: '',
    type: '',
    keywords: '',
    invariants: '',
    facts: '',
  })

  const [actionInProgress, setActionInProgress] = useState<string | null>(null)
  const [autoApproving, setAutoApproving] = useState(false)

  const handleAutoApproveAll = async () => {
    setAutoApproving(true)
    try {
      const res = await autoApproveAll()
      showToast(`Auto-approved ${res.approved_count} draft(s) successfully`, 'success')
      fetchHeldOut()
    } catch (err: any) {
      showToast(err.message || 'Auto-approval failed', 'error')
    } finally {
      setAutoApproving(false)
    }
  }

  const fetchHeldOut = async (after?: string) => {
    setLoading(true)
    try {
      const res = await getHeldOut(after, 25)
      setItems(res.items || [])
      setNextCursor(res.next || null)
      if (onQueueUpdate) onQueueUpdate(res.items?.length || 0)

      if (res.items && res.items.length > 0) {
        if (!selectedItem || !res.items.some((i) => i.draft_id === selectedItem.draft_id)) {
          selectDraft(res.items[0])
        }
      } else {
        setSelectedItem(null)
      }
    } catch (err: any) {
      showToast(err.message || 'Failed to load held-out queue', 'error')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    fetchHeldOut()
  }, [])

  const selectDraft = (item: HeldOutItem) => {
    setSelectedItem(item)
    setIsEditing(false)
    const c = item.candidate
    const factTexts = (c.facts || []).map((f) => (typeof f === 'string' ? f : f.text)).join('\n')
    setEditForm({
      name: c.name || '',
      type: c.type || '',
      keywords: (c.keywords || []).join(', '),
      invariants: (c.invariants || []).join('\n'),
      facts: factTexts,
    })
  }

  const handleApprove = async () => {
    if (!selectedItem) return
    if (!reviewerName.trim()) {
      showToast('Please specify Reviewer Name', 'error')
      return
    }

    setActionInProgress(selectedItem.draft_id)
    try {
      let editsPayload: any = null

      if (isEditing) {
        editsPayload = {
          name: editForm.name.trim(),
          type: editForm.type.trim(),
          keywords: editForm.keywords
            .split(',')
            .map((k) => k.trim())
            .filter(Boolean),
          invariants: editForm.invariants
            .split('\n')
            .map((i) => i.trim())
            .filter(Boolean),
          facts: editForm.facts
            .split('\n')
            .map((f) => f.trim())
            .filter(Boolean)
            .map((txt) => ({ text: txt, provenance: [] })),
        }
      }

      await approveHeldOut(selectedItem.draft_id, {
        reviewer: reviewerName.trim(),
        edits: editsPayload,
      })

      showToast(`Draft ${selectedItem.draft_id.slice(0, 8)} Approved (HumanApproved)`, 'success')
      fetchHeldOut()
    } catch (err: any) {
      showToast(err.message || 'Approval failed', 'error')
    } finally {
      setActionInProgress(null)
    }
  }

  const handleDiscard = async () => {
    if (!selectedItem) return
    if (!reviewerName.trim()) {
      showToast('Please specify Reviewer Name', 'error')
      return
    }

    setActionInProgress(selectedItem.draft_id)
    try {
      await discardHeldOut(selectedItem.draft_id, reviewerName.trim())
      showToast(`Draft ${selectedItem.draft_id.slice(0, 8)} Discarded`, 'success')
      fetchHeldOut()
    } catch (err: any) {
      showToast(err.message || 'Discard failed', 'error')
    } finally {
      setActionInProgress(null)
    }
  }

  return (
    <div>
      {/* Top action toolbar */}
      <div className="card" style={{ marginBottom: '1.5rem' }}>
        <div className="card-body" style={{ padding: '0.875rem 1.5rem' }}>
          <div className="flex-between">
            <div className="flex-gap">
              <ShieldAlert size={20} style={{ color: 'var(--purple-text)' }} />
              <div>
                <strong style={{ fontSize: '0.95rem' }}>Curator Review Queue (Agent 2 Held-Out)</strong>
                <div style={{ fontSize: '0.8rem', color: 'var(--text-muted)' }}>
                  Drafts that failed automated verification ({items.length} waiting for curator decision)
                </div>
              </div>
            </div>

            <div className="flex-gap">
              <div style={{ display: 'flex', alignItems: 'center', gap: '0.4rem' }}>
                <span style={{ fontSize: '0.8rem', color: 'var(--text-muted)' }}>Reviewer:</span>
                <input
                  type="text"
                  className="input font-mono"
                  style={{ width: '150px', padding: '0.3rem 0.6rem', fontSize: '0.8rem' }}
                  value={reviewerName}
                  onChange={(e) => setReviewerName(e.target.value)}
                  placeholder="curator-id"
                />
              </div>

              <button
                className="btn btn-primary btn-sm"
                onClick={handleAutoApproveAll}
                disabled={items.length === 0 || autoApproving}
                title="Tự động approve tất cả các draft mà không cần duyệt thủ công"
              >
                <Sparkles size={14} className={autoApproving ? 'spinner' : ''} />
                {autoApproving ? 'Đang duyệt...' : 'Tự động duyệt tất cả (Auto-Approve)'}
              </button>

              <button
                className="btn btn-secondary btn-sm"
                onClick={() => fetchHeldOut()}
                disabled={loading}
              >
                <RefreshCw size={14} className={loading ? 'spinner' : ''} />
                Refresh
              </button>
            </div>
          </div>
        </div>
      </div>

      <div className="grid-2">
        {/* Left Column: Held-Out Draft List */}
        <div className="card">
          <div className="card-header flex-between">
            <div className="card-title">
              <span>Held-Out Candidates</span>
              <span className="badge badge-purple">{items.length} items</span>
            </div>
          </div>

          <div className="card-body" style={{ padding: 0, maxHeight: '600px', overflowY: 'auto' }}>
            {items.length === 0 ? (
              <div style={{ padding: '3rem 1.5rem', textAlign: 'center', color: 'var(--text-dim)' }}>
                {loading ? 'Checking queue...' : 'Queue is empty! No held-out drafts pending human review.'}
              </div>
            ) : (
              items.map((item) => {
                const isSelected = selectedItem?.draft_id === item.draft_id
                return (
                  <div
                    key={item.draft_id}
                    onClick={() => selectDraft(item)}
                    style={{
                      padding: '1rem 1.25rem',
                      borderBottom: '1px solid var(--border)',
                      cursor: 'pointer',
                      background: isSelected ? 'var(--bg-card-hover)' : 'transparent',
                      borderLeft: isSelected ? '3px solid var(--purple)' : '3px solid transparent',
                      transition: 'all 0.15s ease',
                    }}
                  >
                    <div className="flex-between" style={{ marginBottom: '0.25rem' }}>
                      <strong style={{ color: isSelected ? 'var(--purple-text)' : 'var(--text-main)', fontSize: '0.95rem' }}>
                        {item.candidate?.name || 'Unnamed Candidate'}
                      </strong>
                      <span className="badge badge-purple">{item.candidate?.type || 'Entity'}</span>
                    </div>

                    <div style={{ fontSize: '0.75rem', fontFamily: 'var(--font-mono)', color: 'var(--text-dim)', marginBottom: '0.5rem' }}>
                      Draft: {item.draft_id.slice(0, 16)}...
                    </div>

                    <div style={{ display: 'flex', gap: '0.5rem', flexWrap: 'wrap' }}>
                      <span className="tag-pill">
                        {item.critiques?.length || 0} critique{(item.critiques?.length || 0) === 1 ? '' : 's'}
                      </span>
                      <span className="tag-pill">
                        {(item.candidate?.facts || []).length} facts
                      </span>
                      <span className="tag-pill">
                        {(item.candidate?.keywords || []).length} keywords
                      </span>
                    </div>
                  </div>
                )
              })
            )}

            {nextCursor && (
              <div style={{ padding: '0.75rem', textAlign: 'center' }}>
                <button
                  className="btn btn-secondary btn-sm"
                  onClick={() => fetchHeldOut(nextCursor)}
                  disabled={loading}
                >
                  Load Next Batch <ChevronRight size={14} />
                </button>
              </div>
            )}
          </div>
        </div>

        {/* Right Column: Selected Draft Inspection & Actions */}
        {selectedItem ? (
          <div className="card">
            <div className="card-header flex-between">
              <div className="card-title">
                <UserCheck size={18} style={{ color: 'var(--success-text)' }} />
                <span>Decision & Inspector</span>
              </div>
              <button
                className={`btn btn-sm ${isEditing ? 'btn-primary' : 'btn-secondary'}`}
                onClick={() => setIsEditing(!isEditing)}
              >
                <Edit3 size={14} /> {isEditing ? 'Editing Mode' : 'Edit Before Approve'}
              </button>
            </div>

            <div className="card-body" style={{ maxHeight: '600px', overflowY: 'auto' }}>
              {/* Identifiers */}
              <div style={{ background: 'var(--bg-input)', padding: '0.75rem', borderRadius: 6, marginBottom: '1rem', fontSize: '0.75rem', fontFamily: 'var(--font-mono)' }}>
                <div style={{ color: 'var(--text-muted)' }}>Draft ID: <span style={{ color: 'var(--primary-text)' }}>{selectedItem.draft_id}</span></div>
                <div style={{ color: 'var(--text-muted)' }}>Batch ID: <span style={{ color: 'var(--text-main)' }}>{selectedItem.batch_id}</span></div>
                <div style={{ color: 'var(--text-muted)' }}>Doc ID: <span style={{ color: 'var(--text-main)' }}>{selectedItem.document_id}</span></div>
              </div>

              {/* Critiques from Verifier */}
              <div style={{ marginBottom: '1.25rem' }}>
                <label className="form-label" style={{ display: 'flex', alignItems: 'center', gap: '0.4rem', color: 'var(--warning-text)' }}>
                  <AlertTriangle size={14} /> Verifier Critiques ({selectedItem.critiques?.length || 0})
                </label>
                <div style={{ background: 'var(--warning-bg)', border: '1px solid var(--warning-border)', borderRadius: 6, padding: '0.75rem' }}>
                  {(selectedItem.critiques || []).length === 0 ? (
                    <span style={{ fontSize: '0.8rem', color: 'var(--text-dim)' }}>No written critiques.</span>
                  ) : (
                    selectedItem.critiques.map((c, i) => (
                      <div key={i} style={{ fontSize: '0.8rem', color: 'var(--warning-text)', marginBottom: i < selectedItem.critiques.length - 1 ? '0.5rem' : 0 }}>
                        • Attempt {i + 1}: {c ? `${c.kind}: ${c.detail}` : 'passed'}
                      </div>
                    ))
                  )}
                </div>
              </div>

              {/* Form / View */}
              {isEditing ? (
                <div>
                  <div className="form-group">
                    <label className="form-label">Node Name</label>
                    <input
                      className="input"
                      value={editForm.name}
                      onChange={(e) => setEditForm({ ...editForm, name: e.target.value })}
                    />
                  </div>

                  <div className="form-group">
                    <label className="form-label">Node Type</label>
                    <input
                      className="input"
                      value={editForm.type}
                      onChange={(e) => setEditForm({ ...editForm, type: e.target.value })}
                    />
                  </div>

                  <div className="form-group">
                    <label className="form-label">Keywords (comma-separated)</label>
                    <input
                      className="input"
                      value={editForm.keywords}
                      onChange={(e) => setEditForm({ ...editForm, keywords: e.target.value })}
                    />
                  </div>

                  <div className="form-group">
                    <label className="form-label">Invariants (one per line)</label>
                    <textarea
                      className="textarea"
                      rows={3}
                      value={editForm.invariants}
                      onChange={(e) => setEditForm({ ...editForm, invariants: e.target.value })}
                    />
                  </div>

                  <div className="form-group">
                    <label className="form-label">Facts (one per line)</label>
                    <textarea
                      className="textarea"
                      rows={4}
                      value={editForm.facts}
                      onChange={(e) => setEditForm({ ...editForm, facts: e.target.value })}
                    />
                  </div>
                </div>
              ) : (
                <div>
                  <div style={{ marginBottom: '1rem' }}>
                    <div style={{ fontSize: '1.1rem', fontWeight: 700 }}>{selectedItem.candidate?.name}</div>
                    <span className="badge badge-purple" style={{ marginTop: '0.25rem' }}>
                      {selectedItem.candidate?.type}
                    </span>
                  </div>

                  <div style={{ marginBottom: '1rem' }}>
                    <label className="form-label">Keywords</label>
                    <div>
                      {(selectedItem.candidate?.keywords || []).map((k, i) => (
                        <span key={i} className="tag-pill">
                          {k}
                        </span>
                      ))}
                    </div>
                  </div>

                  <div style={{ marginBottom: '1rem' }}>
                    <label className="form-label">Invariants (Variables & Requirements)</label>
                    {(selectedItem.candidate?.invariants || []).length === 0 ? (
                      <span style={{ fontSize: '0.8rem', color: 'var(--text-dim)' }}>None</span>
                    ) : (
                      (selectedItem.candidate?.invariants || []).map((inv, i) => (
                        <div key={i} style={{ fontSize: '0.8rem', padding: '0.25rem 0' }}>
                          • {inv}
                        </div>
                      ))
                    )}
                  </div>

                  <div style={{ marginBottom: '1rem' }}>
                    <label className="form-label">Candidate Facts</label>
                    {(selectedItem.candidate?.facts || []).map((f, i) => (
                      <div
                        key={i}
                        style={{
                          background: 'var(--bg-input)',
                          padding: '0.5rem 0.75rem',
                          borderRadius: 6,
                          marginBottom: '0.4rem',
                          fontSize: '0.8rem',
                          border: '1px solid var(--border)',
                        }}
                      >
                        {typeof f === 'string' ? f : f.text}
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {/* Action Buttons */}
              <div style={{ display: 'flex', gap: '0.75rem', marginTop: '1.5rem', borderTop: '1px solid var(--border)', paddingTop: '1rem' }}>
                <button
                  className="btn btn-success"
                  style={{ flex: 1 }}
                  disabled={actionInProgress !== null}
                  onClick={handleApprove}
                >
                  <CheckCircle2 size={16} />
                  {isEditing ? 'Approve with Edits (C9)' : 'Approve Draft (C9)'}
                </button>

                <button
                  className="btn btn-danger"
                  style={{ flex: 1 }}
                  disabled={actionInProgress !== null}
                  onClick={handleDiscard}
                >
                  <XCircle size={16} />
                  Discard Draft (C10)
                </button>
              </div>
            </div>
          </div>
        ) : (
          <div className="card">
            <div className="card-body" style={{ textAlign: 'center', padding: '4rem 2rem', color: 'var(--text-dim)' }}>
              <Info size={32} style={{ marginBottom: '1rem', opacity: 0.5 }} />
              <div>Select a held-out draft from the queue to inspect verifier critiques and make a review decision.</div>
            </div>
          </div>
        )}
      </div>
    </div>
  )
}
