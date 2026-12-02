import React, { useEffect, useRef, useState } from 'react'
import { Download, ExternalLink, FileText, RefreshCw, ScrollText, X } from 'lucide-react'
import { getDocumentFile, getDocumentPassages } from '../api'
import { useI18n } from '../i18n'
import { DocumentRecord } from '../types'

type Tab = 'original' | 'text'

// PDF and text files open in the browser; any other type (Word) is offered as a download plus its extracted text
const kindOf = (filename: string): 'pdf' | 'text' | 'other' => {
  const lower = filename.toLowerCase()
  if (lower.endsWith('.pdf')) return 'pdf'
  if (lower.endsWith('.txt') || lower.endsWith('.md')) return 'text'
  return 'other'
}

interface DocumentViewerProps {
  doc: DocumentRecord
  onClose: () => void
}

export const DocumentViewer: React.FC<DocumentViewerProps> = ({ doc, onClose }) => {
  const { t } = useI18n()
  const kind = kindOf(doc.filename)
  const [tab, setTab] = useState<Tab>(kind === 'other' ? 'text' : 'original')

  const [fileUrl, setFileUrl] = useState<string | null>(null)
  const [fileText, setFileText] = useState<string | null>(null)
  const [fileError, setFileError] = useState(false)
  const [passages, setPassages] = useState<{ passages: string[]; version: number } | null>(null)
  const [textError, setTextError] = useState(false)
  const closeRef = useRef<HTMLButtonElement>(null)

  // The original file: fetched once with the auth header, shown through an object URL that is revoked on close
  useEffect(() => {
    let url: string | null = null
    let cancelled = false
    getDocumentFile(doc.id)
      .then(async (blob) => {
        if (cancelled) return
        if (kind === 'text') setFileText(await blob.text())
        url = URL.createObjectURL(blob)
        setFileUrl(url)
      })
      .catch(() => !cancelled && setFileError(true))
    return () => {
      cancelled = true
      if (url) URL.revokeObjectURL(url)
    }
  }, [doc.id, kind])

  useEffect(() => {
    if (tab !== 'text' || passages || textError) return
    let cancelled = false
    getDocumentPassages(doc.id)
      .then((r) => !cancelled && setPassages(r))
      .catch(() => !cancelled && setTextError(true))
    return () => {
      cancelled = true
    }
  }, [tab, doc.id, passages, textError])

  // Escape closes; focus starts on the close button so keyboard users land inside the dialog
  useEffect(() => {
    closeRef.current?.focus()
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && onClose()
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onClose])

  const loading = <div className="viewer-state"><RefreshCw size={18} className="spinner" /><span>{t('docs.viewLoading')}</span></div>
  const failed = <div className="viewer-state viewer-state-error">{t('docs.viewError')}</div>

  const original = () => {
    if (fileError) return failed
    if (!fileUrl) return loading
    if (kind === 'pdf') return <iframe className="viewer-frame" src={fileUrl} title={doc.filename} />
    if (kind === 'text') return <pre className="viewer-plain">{fileText}</pre>
    return <div className="viewer-state">{t('docs.viewNoPreview')}</div>
  }

  const extracted = () => {
    if (textError) return failed
    if (!passages) return loading
    if (passages.passages.length === 0) return <div className="viewer-state">{t('docs.viewNoText')}</div>
    return (
      <div className="viewer-passages">
        {passages.passages.map((p, i) => (
          <p key={i}>
            <span className="viewer-passage-num">{i + 1}</span>
            {p}
          </p>
        ))}
      </div>
    )
  }

  return (
    <div className="modal-backdrop" role="dialog" aria-modal="true" aria-labelledby="viewer-title" onClick={onClose}>
      <div className="viewer-panel" onClick={(e) => e.stopPropagation()}>
        <header className="viewer-head">
          <div className="viewer-title-wrap">
            <FileText size={17} className="viewer-title-icon" />
            <h3 id="viewer-title" title={doc.filename}>{doc.filename}</h3>
          </div>
          <div className="viewer-head-actions">
            {fileUrl && (
              <>
                {kind !== 'other' && (
                  <a className="icon-btn" href={fileUrl} target="_blank" rel="noreferrer" title={t('docs.viewNewTab')}
                     aria-label={t('docs.viewNewTab')}>
                    <ExternalLink size={16} />
                  </a>
                )}
                <a className="icon-btn" href={fileUrl} download={doc.filename} title={t('docs.viewDownload')}
                   aria-label={t('docs.viewDownload')}>
                  <Download size={16} />
                </a>
              </>
            )}
            <button ref={closeRef} className="icon-btn" onClick={onClose} title={t('docs.viewClose')}
                    aria-label={t('docs.viewClose')}>
              <X size={17} />
            </button>
          </div>
        </header>

        <div className="viewer-tabs" role="tablist">
          <button role="tab" aria-selected={tab === 'original'} className={`viewer-tab ${tab === 'original' ? 'active' : ''}`}
                  onClick={() => setTab('original')}>
            <FileText size={14} />
            <span>{t('docs.viewOriginal')}</span>
          </button>
          <button role="tab" aria-selected={tab === 'text'} className={`viewer-tab ${tab === 'text' ? 'active' : ''}`}
                  onClick={() => setTab('text')}>
            <ScrollText size={14} />
            <span>{t('docs.viewText')}</span>
          </button>
          {tab === 'text' && passages && passages.passages.length > 0 && (
            <span className="viewer-meta">
              {t('docs.viewPassages', { count: passages.passages.length, version: passages.version })}
            </span>
          )}
        </div>

        <div className="viewer-body">{tab === 'original' ? original() : extracted()}</div>
      </div>
    </div>
  )
}
