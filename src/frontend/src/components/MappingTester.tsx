import React, { useEffect, useRef, useState } from 'react'
import {
  Compass,
  FileSearch,
  History,
  Play,
  RefreshCw,
  Search,
  Sparkles,
} from 'lucide-react'
import { getMapStatus, submitMap } from '../api'
import { MapCandidate, MapRequest } from '../types'
import { MappingVisualGraph } from './MappingVisualGraph'

interface MappingTesterProps {
  showToast: (msg: string, type?: 'success' | 'error' | 'info') => void
}

const PRESET_QUERIES = [
  'Điều kiện để sinh viên được xét cấp học bổng học tập là gì?',
  'Quỹ học bổng khuyến khích học tập được trích lập bao nhiêu % học phí?',
  'Mức học bổng Loại I và Loại II được tính bao nhiêu % so với Loại III?',
  'Sinh viên phải tích lũy tối thiểu bao nhiêu tín chỉ trong học kỳ?',
]

export const MappingTester: React.FC<MappingTesterProps> = ({ showToast }) => {
  const [inputText, setInputText] = useState(PRESET_QUERIES[0])
  const [submitting, setSubmitting] = useState(false)
  const [currentRequest, setCurrentRequest] = useState<MapRequest | null>(null)
  const [history, setHistory] = useState<MapRequest[]>([])
  const [pollingActive, setPollingActive] = useState(false)
  const [resultViewMode, setResultViewMode] = useState<'graph' | 'cards'>('graph')

  const pollingRef = useRef<number | null>(null)

  // Poll until Resolved or Failed
  const startPolling = (requestId: string) => {
    if (pollingRef.current) clearInterval(pollingRef.current)
    setPollingActive(true)

    const check = async () => {
      try {
        const status = await getMapStatus(requestId)
        setCurrentRequest(status)
        setHistory((prev) => {
          const idx = prev.findIndex((p) => p.id === status.id)
          if (idx >= 0) {
            const copy = [...prev]
            copy[idx] = status
            return copy
          }
          return [status, ...prev]
        })

        const isDone =
          status.state === 'Mapped' ||
          status.state === 'NoMatch' ||
          status.state === 'Resolved' ||
          status.state === 'Failed'

        if (isDone) {
          if (pollingRef.current) clearInterval(pollingRef.current)
          pollingRef.current = null
          setPollingActive(false)
          showToast(
            `Mapping completed: ${status.state}`,
            status.state === 'Mapped' ? 'success' : 'info'
          )
        }
      } catch (err: any) {
        if (pollingRef.current) clearInterval(pollingRef.current)
        pollingRef.current = null
        setPollingActive(false)
        showToast(err.message || 'Polling error', 'error')
      }
    }

    check()
    pollingRef.current = window.setInterval(check, 400)
  }

  useEffect(() => {
    return () => {
      if (pollingRef.current) clearInterval(pollingRef.current)
    }
  }, [])

  const handleSubmit = async (e?: React.FormEvent) => {
    if (e) e.preventDefault()
    if (!inputText.trim()) {
      showToast('Please enter an input query', 'error')
      return
    }

    setSubmitting(true)
    try {
      const res = await submitMap(inputText.trim())
      const initialReq: MapRequest = {
        id: res.id,
        state: res.state,
        input: inputText.trim(),
        candidates: null,
      }
      setCurrentRequest(initialReq)
      setHistory((prev) => [initialReq, ...prev.filter((p) => p.id !== res.id)])
      showToast(`Mapping request submitted (${res.id.slice(0, 8)}...)`, 'info')
      startPolling(res.id)
    } catch (err: any) {
      showToast(err.message || 'Mapping submission failed', 'error')
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <div>
      <div className="grid-2">
        {/* Left Column: Query Submission */}
        <div className="card">
          <div className="card-header flex-between">
            <div className="card-title">
              <Compass size={18} color="#06b6d4" />
              <span>C19: Semantic Map Request (Agent 3)</span>
            </div>
            <span className="badge badge-blue">Asynchronous (Worker)</span>
          </div>

          <div className="card-body">
            <div style={{ marginBottom: '1rem' }}>
              <label className="form-label">Presets / Quick Prompts</label>
              <div style={{ display: 'flex', flexDirection: 'column', gap: '0.4rem' }}>
                {PRESET_QUERIES.map((q, idx) => (
                  <button
                    key={idx}
                    type="button"
                    className="btn btn-secondary btn-sm"
                    style={{ textAlign: 'left', justifyContent: 'flex-start', fontSize: '0.8rem' }}
                    onClick={() => setInputText(q)}
                  >
                    <Search size={12} /> {q}
                  </button>
                ))}
              </div>
            </div>

            <form onSubmit={handleSubmit}>
              <div className="form-group">
                <label className="form-label">Input Requirement / Natural Language Query</label>
                <textarea
                  className="textarea"
                  rows={5}
                  value={inputText}
                  onChange={(e) => setInputText(e.target.value)}
                  placeholder="Enter sentence or requirement to map to knowledge graph nodes..."
                  required
                />
              </div>

              <div style={{ display: 'flex', gap: '0.75rem', marginTop: '0.5rem' }}>
                <button
                  type="submit"
                  disabled={submitting || pollingActive}
                  className="btn btn-primary"
                  style={{ flex: 1 }}
                >
                  {submitting ? (
                    <>
                      <RefreshCw size={16} className="spinner" /> Submitting (POST /map)...
                    </>
                  ) : (
                    <>
                      <Play size={16} /> Submit Mapping Request
                    </>
                  )}
                </button>
                {(pollingActive || currentRequest) && (
                  <button
                    type="button"
                    className="btn btn-danger btn-sm"
                    onClick={() => {
                      if (pollingRef.current) clearInterval(pollingRef.current)
                      pollingRef.current = null
                      setPollingActive(false)
                      setCurrentRequest(null)
                      showToast('Cancelled current mapping request poll', 'info')
                    }}
                  >
                    Cancel / Reset
                  </button>
                )}
              </div>
            </form>

            {/* Previous Requests */}
            {history.length > 0 && (
              <div style={{ marginTop: '1.5rem', borderTop: '1px solid var(--border)', paddingTop: '1rem' }}>
                <div className="flex-between" style={{ marginBottom: '0.5rem' }}>
                  <label className="form-label" style={{ margin: 0, display: 'flex', alignItems: 'center', gap: '0.4rem' }}>
                    <History size={14} /> Request History ({history.length})
                  </label>
                </div>
                <div style={{ display: 'flex', flexDirection: 'column', gap: '0.4rem', maxHeight: '180px', overflowY: 'auto' }}>
                  {history.map((req) => (
                    <div
                      key={req.id}
                      onClick={() => {
                        setCurrentRequest(req)
                        if (req.state === 'Received' || req.state === 'InProgress') {
                          startPolling(req.id)
                        }
                      }}
                      style={{
                        padding: '0.5rem 0.75rem',
                        background: currentRequest?.id === req.id ? 'var(--bg-card-hover)' : 'var(--bg-input)',
                        border: '1px solid var(--border)',
                        borderRadius: 6,
                        cursor: 'pointer',
                        display: 'flex',
                        justifyContent: 'space-between',
                        alignItems: 'center',
                        fontSize: '0.8rem',
                      }}
                    >
                      <span style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', maxWidth: '240px' }}>
                        {req.input}
                      </span>
                      <span
                        className={`badge ${
                          req.state === 'Resolved'
                            ? 'badge-green'
                            : req.state === 'Failed'
                            ? 'badge-red'
                            : req.state === 'InProgress'
                            ? 'badge-yellow'
                            : 'badge-blue'
                        }`}
                      >
                        {req.state}
                      </span>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </div>
        </div>

        {/* Right Column: Mapping Result Inspection */}
        <div className="card">
          <div className="card-header flex-between">
            <div className="flex-gap">
              <FileSearch size={18} color="#10b981" />
              <div className="card-title">Resolved Candidate Nodes</div>
            </div>
            {currentRequest && (
              <div className="flex-gap">
                {(currentRequest.state === 'Mapped' || currentRequest.state === 'NoMatch' || currentRequest.state === 'Resolved') && (
                  <div className="flex-gap" style={{ marginRight: '0.5rem' }}>
                    <button
                      className={`btn btn-sm ${resultViewMode === 'graph' ? 'btn-primary' : 'btn-secondary'}`}
                      style={{ padding: '0.2rem 0.5rem', fontSize: '0.75rem' }}
                      onClick={() => setResultViewMode('graph')}
                    >
                      <Compass size={12} /> Tracing Graph
                    </button>
                    <button
                      className={`btn btn-sm ${resultViewMode === 'cards' ? 'btn-primary' : 'btn-secondary'}`}
                      style={{ padding: '0.2rem 0.5rem', fontSize: '0.75rem' }}
                      onClick={() => setResultViewMode('cards')}
                    >
                      Cards
                    </button>
                  </div>
                )}
                <span
                  className={`badge ${
                    currentRequest.state === 'Resolved'
                      ? 'badge-green'
                      : currentRequest.state === 'Failed'
                      ? 'badge-red'
                      : currentRequest.state === 'InProgress'
                      ? 'badge-yellow'
                      : 'badge-blue'
                  }`}
                >
                  {pollingActive && <RefreshCw size={10} className="spinner" />}
                  {currentRequest.state}
                </span>

                <button
                  className="btn btn-secondary btn-sm"
                  onClick={() => startPolling(currentRequest.id)}
                  title="Poll again"
                >
                  <RefreshCw size={12} />
                </button>
              </div>
            )}
          </div>

          <div className="card-body" style={{ maxHeight: '600px', overflowY: 'auto' }}>
            {!currentRequest ? (
              <div style={{ textAlign: 'center', padding: '3.5rem 1rem', color: 'var(--text-dim)' }}>
                <Sparkles size={32} style={{ marginBottom: '1rem', opacity: 0.5 }} />
                <div>Submit a mapping request on the left to see matched nodes and scores.</div>
              </div>
            ) : (
              <div>
                <div style={{ background: '#0a0f1d', padding: '0.75rem', borderRadius: 6, marginBottom: '1rem', fontSize: '0.8rem' }}>
                  <div style={{ color: 'var(--text-muted)', marginBottom: '0.25rem' }}>
                    Request UUID: <span className="font-mono" style={{ color: '#93c5fd' }}>{currentRequest.id}</span>
                  </div>
                  <div style={{ color: 'var(--text-main)', fontStyle: 'italic' }}>
                    "{currentRequest.input}"
                  </div>
                </div>

                {pollingActive && (
                  <div style={{ textAlign: 'center', padding: '1.5rem', color: '#fbbf24' }}>
                    <RefreshCw size={24} className="spinner" style={{ marginBottom: '0.5rem' }} />
                    <div style={{ fontSize: '0.85rem' }}>
                      Worker is processing (Agent 3 scoring candidates)...
                    </div>
                  </div>
                )}

                {(currentRequest.state === 'Mapped' || currentRequest.state === 'NoMatch' || currentRequest.state === 'Resolved') && (
                  <div>
                    {resultViewMode === 'graph' ? (
                      <MappingVisualGraph request={currentRequest} />
                    ) : !currentRequest.candidates || currentRequest.candidates.length === 0 ? (
                      <div style={{ padding: '2rem 1rem', textAlign: 'center', color: 'var(--text-dim)' }}>
                        No matching nodes met the threshold (MAP_MIN_SCORE = 0.75).
                      </div>
                    ) : (
                      <div style={{ display: 'flex', flexDirection: 'column', gap: '1rem' }}>
                        {currentRequest.candidates.map((cand: MapCandidate, i: number) => (
                          <div
                            key={cand.node_id || cand.id || i}
                            style={{
                              background: 'var(--bg-input)',
                              border: '1px solid var(--border)',
                              borderRadius: 8,
                              padding: '1rem',
                            }}
                          >
                            <div className="flex-between" style={{ marginBottom: '0.5rem' }}>
                              <div>
                                <span style={{ fontWeight: 700, fontSize: '1rem', color: '#60a5fa' }}>
                                  {cand.name}
                                </span>
                                {cand.type && (
                                  <span className="badge badge-purple" style={{ marginLeft: '0.5rem' }}>
                                    {cand.type}
                                  </span>
                                )}
                              </div>
                              {cand.score !== undefined && (
                                <span className={`badge ${cand.score >= 0.75 ? 'badge-green' : 'badge-yellow'}`}>
                                  Score: {(cand.score * 100).toFixed(1)}%
                                </span>
                              )}
                            </div>

                            <div style={{ fontSize: '0.75rem', fontFamily: 'var(--font-mono)', color: 'var(--text-dim)', marginBottom: '0.5rem' }}>
                              Node ID: {cand.node_id || cand.id}
                            </div>

                            {/* 4-Signal Matching Breakdown */}
                            {cand.scores && (
                              <div
                                style={{
                                  display: 'grid',
                                  gridTemplateColumns: 'repeat(4, 1fr)',
                                  gap: '0.4rem',
                                  background: 'rgba(255, 255, 255, 0.03)',
                                  padding: '0.5rem',
                                  borderRadius: 6,
                                  fontSize: '0.75rem',
                                  marginBottom: '0.5rem',
                                  textAlign: 'center',
                                }}
                              >
                                <div>
                                  <div style={{ color: 'var(--text-dim)' }}>Semantics</div>
                                  <div style={{ fontWeight: 600, color: '#60a5fa' }}>{((cand.scores.semantics || 0) * 100).toFixed(0)}%</div>
                                </div>
                                <div>
                                  <div style={{ color: 'var(--text-dim)' }}>Facts</div>
                                  <div style={{ fontWeight: 600, color: '#34d399' }}>{((cand.scores.facts || 0) * 100).toFixed(0)}%</div>
                                </div>
                                <div>
                                  <div style={{ color: 'var(--text-dim)' }}>Keywords</div>
                                  <div style={{ fontWeight: 600, color: '#fbbf24' }}>{((cand.scores.keywords || 0) * 100).toFixed(0)}%</div>
                                </div>
                                <div>
                                  <div style={{ color: 'var(--text-dim)' }}>Invariants</div>
                                  <div style={{ fontWeight: 600, color: '#c084fc' }}>{((cand.scores.invariants || 0) * 100).toFixed(0)}%</div>
                                </div>
                              </div>
                            )}

                            {cand.keywords && cand.keywords.length > 0 && (
                              <div style={{ marginBottom: '0.5rem' }}>
                                {cand.keywords.map((k, ki) => (
                                  <span key={ki} className="tag-pill">
                                    {k}
                                  </span>
                                ))}
                              </div>
                            )}

                            {cand.invariants && cand.invariants.length > 0 && (
                              <div style={{ marginBottom: '0.5rem' }}>
                                <span style={{ fontSize: '0.75rem', color: 'var(--text-muted)', fontWeight: 600 }}>
                                  Invariants:
                                </span>
                                {cand.invariants.map((inv, ii) => (
                                  <div key={ii} style={{ fontSize: '0.8rem', color: 'var(--text-main)', paddingLeft: '0.5rem' }}>
                                    • {inv}
                                  </div>
                                ))}
                              </div>
                            )}

                            {cand.facts && cand.facts.length > 0 && (
                              <div>
                                <span style={{ fontSize: '0.75rem', color: 'var(--text-muted)', fontWeight: 600 }}>
                                  Facts:
                                </span>
                                {cand.facts.map((fact, fi) => (
                                  <div
                                    key={fi}
                                    style={{
                                      fontSize: '0.8rem',
                                      background: 'rgba(255, 255, 255, 0.03)',
                                      padding: '0.35rem 0.6rem',
                                      borderRadius: 4,
                                      marginTop: '0.25rem',
                                    }}
                                  >
                                    {fact}
                                  </div>
                                ))}
                              </div>
                            )}
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                )}
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  )
}
