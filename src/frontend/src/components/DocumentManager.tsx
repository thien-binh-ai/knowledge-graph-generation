import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import {
  ArrowUpRight,
  BookOpen,
  Check,
  ChevronRight,
  CloudUpload,
  FileUp,
  FolderOpen,
  Lightbulb,
  MessageSquare,
  Network,
  RefreshCw,
  Search,
  Sparkles,
  Eye,
  Trash2,
  X,
} from 'lucide-react'
import { Link, useNavigate } from 'react-router'
import { deleteDocument, getDocuments, uploadDocuments, uploadNewVersion } from '../api'
import { DocumentViewer } from './DocumentViewer'
import { MessageKey, useI18n } from '../i18n'
import { DocumentRecord } from '../types'

interface DocumentManagerProps {
  documents: DocumentRecord[]
  setDocuments: React.Dispatch<React.SetStateAction<DocumentRecord[]>>
  showToast: (msg: string, type?: 'success' | 'error' | 'info') => void
  userName?: string
}

const TIP_KEYS: MessageKey[] = ['docs.tip1', 'docs.tip2', 'docs.tip3', 'docs.tip4', 'docs.tip5']

// Rough, friendly estimate for non-technical readers: a section is ~150 words, a printed page ~400 words.
const WORDS_PER_SECTION = 150
const WORDS_PER_PAGE = 400

const CONFETTI_COLORS = ['#0064e0', '#31a24c', '#f2a918', '#e41e3f', '#a121ce', '#0091ff']

function greetingKey(hour: number): MessageKey {
  if (hour < 5) return 'docs.greetNight'
  if (hour < 12) return 'docs.greetMorning'
  if (hour < 18) return 'docs.greetAfternoon'
  if (hour < 23) return 'docs.greetEvening'
  return 'docs.greetNight'
}

const Confetti = React.memo(() => (
  <div className="confetti-layer" aria-hidden="true">
    {Array.from({ length: 28 }, (_, i) => (
      <span
        key={i}
        style={
          {
            '--x': `${Math.round((Math.random() - 0.5) * 520)}px`,
            '--y': `${Math.round(-140 - Math.random() * 260)}px`,
            '--r': `${Math.round(Math.random() * 720 - 360)}deg`,
            '--d': `${(Math.random() * 0.25).toFixed(2)}s`,
            background: CONFETTI_COLORS[i % CONFETTI_COLORS.length],
          } as React.CSSProperties
        }
      />
    ))}
  </div>
))

const ACCEPT = '.pdf,.doc,.docx,.md,.txt'

type FilterState = 'all' | 'active' | 'built' | 'deleted'

const STATE_META: Record<string, { key: MessageKey; dot: string }> = {
  Uploaded: { key: 'docs.stateQueued', dot: 'dot-blue' },
  Parsed: { key: 'docs.stateQueued', dot: 'dot-blue' },
  Building: { key: 'docs.stateProcessing', dot: 'dot-yellow' },
  Built: { key: 'docs.stateReady', dot: 'dot-green' },
  Deleted: { key: 'docs.stateRemoved', dot: 'dot-red' },
}

function fileExt(filename: string): { label: string; cls: string } {
  const lower = filename.toLowerCase()
  if (lower.endsWith('.pdf')) return { label: 'PDF', cls: 'ext-pdf' }
  if (lower.endsWith('.docx')) return { label: 'DOCX', cls: 'ext-docx' }
  if (lower.endsWith('.doc') || lower.endsWith('.docs')) return { label: 'DOC', cls: 'ext-docx' }
  if (lower.endsWith('.md')) return { label: 'MD', cls: 'ext-md' }
  return { label: 'TXT', cls: 'ext-txt' }
}

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
}

export const DocumentManager: React.FC<DocumentManagerProps> = ({ documents, setDocuments, showToast, userName }) => {
  const navigate = useNavigate()
  const { t } = useI18n()
  const [tipIdx, setTipIdx] = useState(() => Math.floor(Math.random() * TIP_KEYS.length))
  const [celebrating, setCelebrating] = useState<Set<string>>(new Set())
  const prevStates = useRef<Map<string, string> | null>(null)
  const [uploading, setUploading] = useState(false)
  const [uploadQueue, setUploadQueue] = useState<Array<{ name: string; size: number }>>([])
  const [justUploadedCount, setJustUploadedCount] = useState<number>(0)
  const [dragging, setDragging] = useState(false)
  const [busyId, setBusyId] = useState<string | null>(null)
  const [bulkDeleting, setBulkDeleting] = useState(false)
  const [selectedIds, setSelectedIds] = useState<Set<string>>(() => new Set())
  const [confirmDocs, setConfirmDocs] = useState<DocumentRecord[] | null>(null)
  const [viewDoc, setViewDoc] = useState<DocumentRecord | null>(null)
  const closeViewer = useCallback(() => setViewDoc(null), [])
  const [filter, setFilter] = useState<FilterState>('all')
  const [query, setQuery] = useState('')
  const uploadInput = useRef<HTMLInputElement>(null)
  const versionInput = useRef<HTMLInputElement>(null)
  const selectAllRef = useRef<HTMLInputElement>(null)
  const lastCheckedIdx = useRef<number | null>(null)
  const versionTarget = useRef<string | null>(null)
  const uploadZoneRef = useRef<HTMLDivElement>(null)
  const dragDepth = useRef(0)

  const progressOf = (doc: DocumentRecord): { percent: number; text: string } => {
    if (doc.state === 'Built') return { percent: 100, text: t('docs.progressReady') }
    if (doc.state === 'Uploaded') return { percent: 8, text: t('docs.progressPreparing') }
    if (doc.state === 'Parsed') return { percent: 15, text: t('docs.progressInQueue') }
    const total = doc.drafts_total ?? 0
    if (!total) return { percent: 22, text: t('docs.progressExtracting') }
    const done = doc.drafts_done ?? 0
    const held = doc.drafts_held_out ?? 0
    return {
      percent: 24 + Math.floor((76 * done) / total),
      text: `${t('docs.progressItems', { done, total })}${held ? t('docs.progressReview', { held }) : ''}`,
    }
  }

  const handleZoneMouseMove = (e: React.MouseEvent<HTMLDivElement>) => {
    const el = uploadZoneRef.current
    if (!el) return
    const rect = el.getBoundingClientRect()
    el.style.setProperty('--mx', `${e.clientX - rect.left}px`)
    el.style.setProperty('--my', `${e.clientY - rect.top}px`)
  }

  const fetchDocs = async () => {
    try {
      setDocuments(await getDocuments())
    } catch {
      // status dot in settings menu shows offline state
    }
  }

  useEffect(() => {
    fetchDocs()
    // a hidden tab does not poll; it catches up as soon as it is shown again
    const timer = setInterval(() => !document.hidden && fetchDocs(), 4000)
    const onShow = () => !document.hidden && fetchDocs()
    document.addEventListener('visibilitychange', onShow)
    return () => {
      clearInterval(timer)
      document.removeEventListener('visibilitychange', onShow)
    }
  }, [])

  // Rotate the tip every 12 seconds
  useEffect(() => {
    const timer = setInterval(() => setTipIdx((i) => (i + 1) % TIP_KEYS.length), 12000)
    return () => clearInterval(timer)
  }, [])

  // Celebrate documents that just finished processing
  useEffect(() => {
    const prev = prevStates.current
    const next = new Map(documents.map((d) => [d.id, d.state]))
    prevStates.current = next
    if (!prev) return
    const finished = documents.filter((d) => d.state === 'Built' && prev.has(d.id) && prev.get(d.id) !== 'Built')
    if (!finished.length) return
    const name = finished[0].filename.replace(/\.[^.]+$/, '')
    showToast(t('docs.toastBuilt', { name }), 'success')
    setCelebrating(new Set(finished.map((d) => d.id)))
  }, [documents])

  useEffect(() => {
    if (!celebrating.size) return
    const timer = setTimeout(() => setCelebrating(new Set()), 2600)
    return () => clearTimeout(timer)
  }, [celebrating])

  const upload = async (list?: FileList | null) => {
    const files = Array.from(list ?? [])
    if (!files.length) return
    setUploading(true)
    setUploadQueue(files.map((f) => ({ name: f.name, size: f.size })))
    try {
      const results = await uploadDocuments(files)
      const added = results.flatMap((r) =>
        r.error === undefined ? [{ id: r.id, filename: r.filename, state: r.state, version: 1 }] : []
      )
      const failed = results.flatMap((r) => (r.error === undefined ? [] : [`${r.filename}: ${r.error}`]))
      setDocuments((prev) => [...[...added].reverse(), ...prev])
      if (added.length > 0) {
        setJustUploadedCount(added.length)
        setTimeout(() => setJustUploadedCount(0), 2400)
      }
      if (!failed.length) {
        showToast(
          added.length === 1
            ? t('docs.toastUploadedOne', { name: added[0].filename })
            : t('docs.toastUploadedMany', { count: added.length }),
          'success'
        )
      } else {
        const prefix =
          added.length === 0
            ? ''
            : added.length === 1
              ? t('docs.toastUploadedShortOne', { name: added[0].filename })
              : t('docs.toastUploadedShortMany', { count: added.length })
        showToast(`${prefix}${t('docs.toastFailed', { errors: failed.join('; ') })}`, 'error')
      }
    } catch (err: any) {
      showToast(err.message || t('docs.toastUploadErr'), 'error')
    } finally {
      setUploading(false)
      setUploadQueue([])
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
      showToast(res.queued ? t('docs.toastVersionQueued') : t('docs.toastVersionOk'), 'success')
    } catch (err: any) {
      showToast(err.message || t('docs.toastVersionErr'), 'error')
    } finally {
      setBusyId(null)
      versionTarget.current = null
      if (versionInput.current) versionInput.current.value = ''
    }
  }

  const confirmDelete = async () => {
    if (!confirmDocs || confirmDocs.length === 0) return
    const targets = confirmDocs
    setConfirmDocs(null)

    if (targets.length === 1) {
      const target = targets[0]
      setBusyId(target.id)
      try {
        await deleteDocument(target.id)
        setDocuments((prev) => prev.map((d) => (d.id === target.id ? { ...d, state: 'Deleted' } : d)))
        setSelectedIds((prev) => {
          if (!prev.has(target.id)) return prev
          const next = new Set(prev)
          next.delete(target.id)
          return next
        })
        showToast(t('docs.toastRemoved', { name: target.filename }), 'success')
      } catch (err: any) {
        showToast(err.message || t('docs.toastRemoveErr'), 'error')
      } finally {
        setBusyId(null)
      }
      return
    }

    setBulkDeleting(true)
    try {
      const settled = await Promise.allSettled(targets.map((d) => deleteDocument(d.id)))
      const deletedIds = new Set<string>()
      let failed = 0
      settled.forEach((res, idx) => {
        if (res.status === 'fulfilled') deletedIds.add(targets[idx].id)
        else failed++
      })
      if (deletedIds.size > 0) {
        setDocuments((prev) => prev.map((d) => (deletedIds.has(d.id) ? { ...d, state: 'Deleted' } : d)))
        setSelectedIds((prev) => {
          const next = new Set(prev)
          deletedIds.forEach((id) => next.delete(id))
          return next
        })
      }
      if (failed === 0) {
        showToast(t('docs.toastRemovedMany', { count: deletedIds.size }), 'success')
      } else if (deletedIds.size > 0) {
        showToast(t('docs.toastRemovedPartial', { ok: deletedIds.size, failed }), 'error')
      } else {
        showToast(t('docs.toastRemoveErr'), 'error')
      }
    } finally {
      setBulkDeleting(false)
    }
  }

  const askAboutDoc = (doc: DocumentRecord) => {
    const cleanName = doc.filename.replace(/\.[^.]+$/, '')
    const prompt = t('docs.askPrompt', { name: cleanName })
    navigate(`/user?ask=${encodeURIComponent(prompt)}`)
  }

  const counts = useMemo(() => {
    let built = 0
    let inProgress = 0
    let deleted = 0
    let passages = 0
    for (const d of documents) {
      if (d.state === 'Deleted') {
        deleted++
      } else {
        passages += d.passage_count ?? 0
        if (d.state === 'Built') built++
        else inProgress++
      }
    }
    const total = documents.length - deleted
    const readyPct = total > 0 ? Math.round((built / total) * 100) : 0
    return { total, built, inProgress, deleted, passages, readyPct }
  }, [documents])

  const pagesEstimate = useMemo(() => {
    const words = counts.passages * WORDS_PER_SECTION
    return Math.max(0, Math.round(words / WORDS_PER_PAGE))
  }, [counts.passages])

  const greeting = t(greetingKey(new Date().getHours()))
  const mood =
    counts.total === 0
      ? t('docs.moodEmpty')
      : counts.inProgress > 0
        ? t('docs.moodBusy', { count: counts.inProgress })
        : t('docs.moodReady', { count: counts.built })

  const visible = useMemo(() => {
    const q = query.trim().toLowerCase()
    return documents.filter((d) => {
      if (filter === 'all' && d.state === 'Deleted') return false
      if (filter === 'active' && (d.state === 'Built' || d.state === 'Deleted')) return false
      if (filter === 'built' && d.state !== 'Built') return false
      if (filter === 'deleted' && d.state !== 'Deleted') return false
      if (q && !d.filename.toLowerCase().includes(q) && !d.id.toLowerCase().includes(q)) return false
      return true
    })
  }, [documents, filter, query])

  const selectableVisible = useMemo(() => visible.filter((d) => d.state !== 'Deleted'), [visible])

  // Drop deleted or missing ids from selection when document list refreshes
  useEffect(() => {
    const liveIds = new Set(documents.filter((d) => d.state !== 'Deleted').map((d) => d.id))
    setSelectedIds((prev) => {
      let changed = false
      const next = new Set<string>()
      prev.forEach((id) => {
        if (liveIds.has(id)) next.add(id)
        else changed = true
      })
      return changed ? next : prev
    })
  }, [documents])

  const visibleSelectedCount = useMemo(
    () => selectableVisible.filter((d) => selectedIds.has(d.id)).length,
    [selectableVisible, selectedIds]
  )
  const allVisibleSelected = selectableVisible.length > 0 && visibleSelectedCount === selectableVisible.length
  const someVisibleSelected = visibleSelectedCount > 0 && !allVisibleSelected

  useEffect(() => {
    if (selectAllRef.current) {
      selectAllRef.current.indeterminate = someVisibleSelected
    }
  }, [someVisibleSelected])

  const toggleSelectAll = () => {
    setSelectedIds((prev) => {
      const next = new Set(prev)
      if (allVisibleSelected) {
        selectableVisible.forEach((d) => next.delete(d.id))
      } else {
        selectableVisible.forEach((d) => next.add(d.id))
      }
      return next
    })
    lastCheckedIdx.current = null
  }

  const toggleSelectRow = (doc: DocumentRecord, idx: number, shiftKey: boolean) => {
    if (doc.state === 'Deleted') return
    setSelectedIds((prev) => {
      const next = new Set(prev)
      const willSelect = !next.has(doc.id)
      if (shiftKey && lastCheckedIdx.current !== null) {
        const start = Math.min(lastCheckedIdx.current, idx)
        const end = Math.max(lastCheckedIdx.current, idx)
        for (let i = start; i <= end; i++) {
          const item = visible[i]
          if (item && item.state !== 'Deleted') {
            if (willSelect) next.add(item.id)
            else next.delete(item.id)
          }
        }
      } else {
        if (willSelect) next.add(doc.id)
        else next.delete(doc.id)
      }
      return next
    })
    lastCheckedIdx.current = idx
  }

  const selectedDocs = useMemo(
    () => documents.filter((d) => d.state !== 'Deleted' && selectedIds.has(d.id)),
    [documents, selectedIds]
  )

  const onDragEnter = (e: React.DragEvent) => {
    e.preventDefault()
    dragDepth.current++
    setDragging(true)
  }
  const onDragLeave = (e: React.DragEvent) => {
    e.preventDefault()
    dragDepth.current--
    if (dragDepth.current <= 0) {
      dragDepth.current = 0
      setDragging(false)
    }
  }
  const onDrop = (e: React.DragEvent) => {
    e.preventDefault()
    dragDepth.current = 0
    setDragging(false)
    if (!uploading) upload(e.dataTransfer.files)
  }

  return (
    <div
      className={`docs-studio ${dragging ? 'is-dragging' : ''}`}
      onDragEnter={onDragEnter}
      onDragOver={(e) => e.preventDefault()}
      onDragLeave={onDragLeave}
      onDrop={onDrop}
    >
      {/* Hidden file inputs */}
      <input ref={uploadInput} type="file" accept={ACCEPT} multiple hidden onChange={(e) => upload(e.target.files)} />
      <input ref={versionInput} type="file" accept={ACCEPT} hidden onChange={(e) => uploadVersion(e.target.files?.[0])} />

      {/* Full-Screen Glass Drop Portal Overlay */}
      {dragging && (
        <div className="drop-portal-overlay" aria-hidden="true">
          <div className="drop-portal-core">
            <div className="drop-portal-orb">
              <CloudUpload size={32} />
            </div>
            <h2>{t('docs.dropToUpload')}</h2>
            <p>{t('docs.dropPortalSub')}</p>
          </div>
        </div>
      )}

      {/* LEFT STICKY STUDIO RAIL */}
      <aside className="studio-rail" aria-label={t('docs.title')}>
        <div className="studio-intro">
          <div className="docs-greeting">
            {greeting}
            {userName ? `, ${userName}` : ''} <span className="wave-hand" aria-hidden="true">👋</span>
          </div>
          <h1 className="studio-title">{t('docs.title')}</h1>
          <p className="studio-sub">{mood}</p>
        </div>

        {/* Vertical Studio Drop Canvas */}
        <div
          ref={uploadZoneRef}
          className={`upload-zone studio-drop ${dragging ? 'is-dragging' : ''} ${uploading ? 'is-uploading' : ''} ${justUploadedCount > 0 ? 'is-success' : ''}`}
          role="button"
          tabIndex={0}
          onMouseMove={handleZoneMouseMove}
          onClick={() => !uploading && uploadInput.current?.click()}
          onKeyDown={(e) => (e.key === 'Enter' || e.key === ' ') && !uploading && uploadInput.current?.click()}
        >
          <div className="upload-spotlight" aria-hidden="true" />
          {justUploadedCount > 0 && (
            <div className="upload-spark-burst studio-burst" aria-hidden="true">
              <span /><span /><span /><span /><span /><span />
            </div>
          )}

          <div className="studio-drop-body">
            <div className="upload-icon-stage" aria-hidden="true">
              <span className="upload-sheet upload-sheet-left" />
              <span className="upload-sheet upload-sheet-right" />
              <span className="upload-radar-ring" />
              <div className="upload-zone-icon">
                {uploading ? (
                  <RefreshCw size={20} className="spinner" />
                ) : justUploadedCount > 0 ? (
                  <Check size={20} className="upload-check-pop" />
                ) : (
                  <CloudUpload size={20} />
                )}
              </div>
            </div>

            <div className="studio-drop-title">
              {uploading
                ? t('docs.uploadingN', { count: uploadQueue.length })
                : justUploadedCount > 0
                  ? t('docs.uploadedN', { count: justUploadedCount })
                  : t('docs.dropToUpload')}
            </div>
            <div className="studio-drop-hint">
              <span>{t('docs.multipleSupported')}</span>
              <span className="upload-formats">
                <span className="doc-ext ext-pdf">PDF</span>
                <span className="doc-ext ext-docx">DOC</span>
                <span className="doc-ext ext-docx">DOCX</span>
                <span className="doc-ext ext-md">MD</span>
                <span className="doc-ext ext-txt">TXT</span>
              </span>
            </div>

            <button
              type="button"
              className="upload-browse-btn studio-browse-full"
              disabled={uploading}
              onClick={(e) => {
                e.stopPropagation()
                uploadInput.current?.click()
              }}
            >
              <FolderOpen size={14} />
              <span>{t('docs.selectFiles')}</span>
            </button>
          </div>

          {uploading && uploadQueue.length > 0 && (
            <div className="upload-queue" onClick={(e) => e.stopPropagation()}>
              {uploadQueue.map((item, idx) => (
                <div key={`${item.name}-${idx}`} className="upload-queue-item">
                  <RefreshCw size={12} className="spinner" />
                  <span className="upload-queue-name">{item.name}</span>
                  <span className="upload-queue-size">{formatBytes(item.size)}</span>
                </div>
              ))}
            </div>
          )}

          {uploading && <div className="upload-shimmer" aria-hidden="true" />}
        </div>

        {/* Soft, Non-Technical Library Summary */}
        {counts.total > 0 && (
          <div className="library-card">
            <div className="library-card-head">
              <span className="library-card-title">{t('docs.glanceTitle')}</span>
              <span className={`library-status-chip ${counts.inProgress > 0 ? 'is-busy' : 'is-ready'}`}>
                <span className="library-status-dot" />
                {t('docs.readyRatio', { built: counts.built, total: counts.total })}
              </span>
            </div>

            <div className="library-bar-track" aria-hidden="true">
              <div
                className={`library-bar-fill ${counts.inProgress > 0 ? 'is-busy' : ''}`}
                style={{ width: `${counts.readyPct}%` }}
              />
            </div>

            {counts.passages > 0 && (
              <div className="library-metric library-metric-single">
                <span className="library-metric-icon metric-blue">
                  <BookOpen size={14} />
                </span>
                <div className="library-metric-inline">
                  <strong>~{pagesEstimate.toLocaleString()}</strong>
                  <span>{t('docs.pagesShort')}</span>
                </div>
              </div>
            )}
          </div>
        )}

        {/* Whisper-quiet Rotating Hint */}
        <button
          type="button"
          className="studio-hint-card"
          onClick={() => setTipIdx((i) => (i + 1) % TIP_KEYS.length)}
          title={t('docs.tipNext')}
        >
          <span className="studio-hint-icon" aria-hidden="true">
            <Lightbulb size={14} />
          </span>
          <span className="studio-hint-text" key={tipIdx}>
            {t(TIP_KEYS[tipIdx])}
          </span>
          <ChevronRight size={13} className="studio-hint-next" aria-hidden="true" />
        </button>

        {/* Inviting Quick Actions */}
        <div className="studio-action-stack">
          <Link to="/user" className="studio-action-primary">
            <MessageSquare size={15} />
            <span>{t('docs.openAssistant')}</span>
            <ArrowUpRight size={14} className="studio-action-arrow" />
          </Link>
          <Link to="/admin/graph" className="studio-action-soft">
            <Network size={15} />
            <span>{t('docs.exploreGraph')}</span>
            <ArrowUpRight size={14} className="studio-action-arrow" />
          </Link>
        </div>
      </aside>

      {/* RIGHT WIDE DOCUMENT LEDGER */}
      <section className="studio-main" aria-label={t('docs.title')}>
        <div className="docs-toolbar studio-toolbar">
          <div className="docs-filters" role="tablist" aria-label={t('docs.title')}>
            <button
              role="tab"
              aria-selected={filter === 'all'}
              className={`docs-filter ${filter === 'all' ? 'active' : ''}`}
              onClick={() => setFilter('all')}
            >
              {t('docs.filterAll')} <span className="filter-num">{counts.total}</span>
            </button>
            <button
              role="tab"
              aria-selected={filter === 'built'}
              className={`docs-filter ${filter === 'built' ? 'active' : ''}`}
              onClick={() => setFilter('built')}
            >
              {t('docs.filterReady')} <span className="filter-num">{counts.built}</span>
            </button>
            {counts.inProgress > 0 && (
              <button
                role="tab"
                aria-selected={filter === 'active'}
                className={`docs-filter ${filter === 'active' ? 'active' : ''}`}
                onClick={() => setFilter('active')}
              >
                {t('docs.filterProcessing')} <span className="filter-num">{counts.inProgress}</span>
              </button>
            )}
            {counts.deleted > 0 && (
              <button
                role="tab"
                aria-selected={filter === 'deleted'}
                className={`docs-filter ${filter === 'deleted' ? 'active' : ''}`}
                onClick={() => setFilter('deleted')}
              >
                {t('docs.filterRemoved')} <span className="filter-num">{counts.deleted}</span>
              </button>
            )}
          </div>

          <div className="docs-search studio-search">
            <Search size={14} className="docs-search-icon" />
            <input
              type="text"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder={t('docs.searchPlaceholder')}
              aria-label={t('docs.searchPlaceholder')}
            />
            {query && (
              <button className="docs-search-clear" onClick={() => setQuery('')} aria-label={t('docs.clearSearch')}>
                <X size={13} />
              </button>
            )}
          </div>
        </div>

        {selectedDocs.length > 0 && (
          <div className="bulk-action-bar" role="region" aria-label={t('docs.selectedCount', { count: selectedDocs.length })}>
            <span className="bulk-action-count">
              {t('docs.selectedCount', { count: selectedDocs.length })}
            </span>
            <div className="bulk-action-btns">
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                disabled={bulkDeleting}
                onClick={() => {
                  setSelectedIds(new Set())
                  lastCheckedIdx.current = null
                }}
              >
                {t('docs.clearSelection')}
              </button>
              <button
                type="button"
                className="btn btn-danger-solid btn-sm"
                disabled={bulkDeleting}
                onClick={() => setConfirmDocs(selectedDocs)}
              >
                {bulkDeleting ? <RefreshCw size={13} className="spinner" /> : <Trash2 size={13} />}
                <span>
                  {bulkDeleting ? t('docs.removing') : `${t('docs.removeSelected')} (${selectedDocs.length})`}
                </span>
              </button>
            </div>
          </div>
        )}

        {visible.length === 0 ? (
          <div className="docs-empty-flat">
            <div className="empty-book-icon"><BookOpen size={22} /></div>
            {query || counts.total > 0 ? (
              <p>{query ? t('docs.noMatch', { query }) : t('docs.emptyState')}</p>
            ) : (
              <>
                <h3 className="empty-friendly-title">{t('docs.emptyTitle')} 📚</h3>
                <p>{t('docs.emptyHint')}</p>
              </>
            )}
          </div>
        ) : (
          <div className="doc-table" role="table" aria-label={t('docs.title')}>
            <div className="doc-thead" role="row">
              <div role="columnheader" className="doc-head-name">
                {selectableVisible.length > 0 && (
                  <input
                    ref={selectAllRef}
                    type="checkbox"
                    className="doc-checkbox"
                    checked={allVisibleSelected}
                    onChange={toggleSelectAll}
                    aria-label={t('docs.selectAll')}
                    title={t('docs.selectAll')}
                  />
                )}
                <span>{t('docs.colDocument')}</span>
              </div>
              <div role="columnheader" className="col-num">{t('docs.colSections')}</div>
              <div role="columnheader">{t('docs.colProgress')}</div>
              <div role="columnheader">{t('docs.colStatus')}</div>
              <div role="columnheader" className="col-actions">{t('docs.colActions')}</div>
            </div>

            {visible.map((doc, idx) => {
              const stateInfo = STATE_META[doc.state]
              const stateLabel = stateInfo ? t(stateInfo.key) : doc.state
              const stateDot = stateInfo ? stateInfo.dot : 'dot-blue'
              const deleted = doc.state === 'Deleted'
              const isSelected = !deleted && selectedIds.has(doc.id)
              const progress = progressOf(doc)
              const ext = fileExt(doc.filename)

              return (
                <div
                  key={doc.id}
                  className={`doc-tr ${deleted ? 'is-deleted' : ''} ${celebrating.has(doc.id) ? 'is-celebrating' : ''} ${isSelected ? 'is-selected' : ''}`}
                  style={{ '--row-idx': Math.min(idx, 12) } as React.CSSProperties}
                  role="row"
                >
                  <div className="doc-cell-name" role="cell">
                    {selectableVisible.length > 0 && (
                      deleted ? (
                        <span className="doc-checkbox-spacer" aria-hidden="true" />
                      ) : (
                        <input
                          type="checkbox"
                          className="doc-checkbox"
                          checked={isSelected}
                          onChange={() => {}}
                          onClick={(e) => {
                            e.stopPropagation()
                            toggleSelectRow(doc, idx, e.shiftKey)
                          }}
                          aria-label={t('docs.selectDoc', { name: doc.filename })}
                        />
                      )
                    )}
                    <span className={`doc-ext ${ext.cls}`}>{ext.label}</span>
                    <div className="doc-name-wrap">
                      <div className="doc-title-line">
                        <span className="doc-name" title={doc.filename}>{doc.filename}</span>
                        {doc.version && doc.version > 1 && <span className="doc-ver">v{doc.version}</span>}
                        {celebrating.has(doc.id) && <span className="doc-new-ready">🎉</span>}
                      </div>
                    </div>
                  </div>

                  <div className="doc-cell-num" role="cell">
                    {doc.passage_count !== undefined ? doc.passage_count.toLocaleString() : '—'}
                  </div>

                  <div className="doc-cell-progress" role="cell">
                    {deleted ? (
                      <span className="muted">{t('docs.retired')}</span>
                    ) : (
                      <>
                        <div className="doc-bar-track" aria-label={`${t('docs.colProgress')} ${doc.filename}`}>
                          <div
                            className={`doc-bar-fill ${doc.state === 'Built' ? 'is-done' : ''}`}
                            style={{ width: `${progress.percent}%` }}
                          />
                        </div>
                        <span className="doc-bar-caption">
                          <strong>{progress.percent}%</strong> · {progress.text}
                        </span>
                      </>
                    )}
                  </div>

                  <div className="doc-cell-status" role="cell">
                    <span className="doc-status-inline">
                      {doc.state === 'Building' ? (
                        <RefreshCw size={12} className="spinner dot-spin" />
                      ) : (
                        <span className={`doc-status-dot ${stateDot}`} />
                      )}
                      <span>{stateLabel}</span>
                      {doc.queued && <span className="doc-queued-note">{t('docs.queuedNote')}</span>}
                    </span>
                  </div>

                  <div className="doc-cell-actions" role="cell">
                    {!deleted && (
                      <>
                        <button
                          className="icon-btn"
                          title={t('docs.viewDoc')}
                          aria-label={`${t('docs.viewDoc')} ${doc.filename}`}
                          onClick={() => setViewDoc(doc)}
                        >
                          <Eye size={15} />
                        </button>
                        {doc.state === 'Built' && (
                          <button
                            className="icon-btn icon-btn-ask"
                            title={t('docs.askAboutDoc')}
                            aria-label={`${t('docs.askAboutDoc')} ${doc.filename}`}
                            onClick={() => askAboutDoc(doc)}
                          >
                            <Sparkles size={15} />
                          </button>
                        )}
                        <button
                          className="icon-btn"
                          title={t('docs.uploadNewVersion')}
                          aria-label={`${t('docs.uploadNewVersion')} ${doc.filename}`}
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
                          title={t('docs.removeDoc')}
                          aria-label={`${t('docs.removeDoc')} ${doc.filename}`}
                          disabled={busyId === doc.id || bulkDeleting}
                          onClick={() => setConfirmDocs([doc])}
                        >
                          <Trash2 size={15} />
                        </button>
                      </>
                    )}
                  </div>
                </div>
              )
            })}
          </div>
        )}
      </section>

      {celebrating.size > 0 && <Confetti />}

      {viewDoc && <DocumentViewer doc={viewDoc} onClose={closeViewer} />}

      {/* Glass Confirmation Modal */}
      {confirmDocs && confirmDocs.length > 0 && (
        <div
          className="modal-backdrop"
          role="dialog"
          aria-modal="true"
          aria-labelledby="delete-doc-title"
          onClick={() => setConfirmDocs(null)}
        >
          <div className="modal-panel" onClick={(e) => e.stopPropagation()}>
            <div className="modal-icon-danger">
              <Trash2 size={20} />
            </div>
            <h3 id="delete-doc-title">
              {confirmDocs.length === 1
                ? t('docs.modalTitle')
                : t('docs.modalBulkTitle', { count: confirmDocs.length })}
            </h3>
            {confirmDocs.length === 1 ? (
              <p>
                {t('docs.modalBodyBefore')} <strong>“{confirmDocs[0].filename}”</strong> {t('docs.modalBodyAfter')}
              </p>
            ) : (
              <>
                <p>{t('docs.modalBulkBody', { count: confirmDocs.length })}</p>
                <ul className="modal-file-list">
                  {confirmDocs.slice(0, 5).map((d) => (
                    <li key={d.id} title={d.filename}>{d.filename}</li>
                  ))}
                  {confirmDocs.length > 5 && (
                    <li className="modal-file-more">{t('docs.andMore', { count: confirmDocs.length - 5 })}</li>
                  )}
                </ul>
              </>
            )}
            <div className="modal-actions">
              <button type="button" className="btn btn-secondary" onClick={() => setConfirmDocs(null)}>
                {t('docs.cancel')}
              </button>
              <button type="button" className="btn btn-danger-solid" onClick={confirmDelete}>
                {t('docs.remove')}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
