import React, { useCallback, useEffect, useState } from 'react'
import { Check, ChevronLeft, ChevronRight, Copy, Download, RefreshCw, Search, X } from 'lucide-react'
import { downloadPromptsExcel, listPrompts } from '../api'
import { useI18n } from '../i18n'
import { PromptFilter, PromptPage } from '../types'

const PAGE_SIZE = 50

const STATUS_BADGE: Record<string, string> = {
  answered: 'badge-green',
  not_found: 'badge-yellow',
  needs_info: 'badge-purple',
  action: 'badge-blue',
  error: 'badge-red',
}

interface PromptTrackingProps {
  showToast: (msg: string, type?: 'success' | 'error' | 'info') => void
}

export const PromptTracking: React.FC<PromptTrackingProps> = ({ showToast }) => {
  const { lang, t } = useI18n()
  const [search, setSearch] = useState('')
  const [filter, setFilter] = useState<PromptFilter>({})
  const [page, setPage] = useState(0)
  const [data, setData] = useState<PromptPage | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [exporting, setExporting] = useState(false)
  const [expanded, setExpanded] = useState<string | null>(null)
  const [copied, setCopied] = useState<string | null>(null)

  // Debounce the free-text search into the filter
  useEffect(() => {
    const id = setTimeout(() => {
      setFilter((f) => (f.q === search ? f : { ...f, q: search }))
      setPage(0)
    }, 300)
    return () => clearTimeout(id)
  }, [search])

  const load = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      setData(await listPrompts(filter, PAGE_SIZE, page * PAGE_SIZE))
    } catch (e: any) {
      setError(e.message || String(e))
    } finally {
      setLoading(false)
    }
  }, [filter, page])

  useEffect(() => {
    load()
  }, [load])

  const updateFilter = (patch: Partial<PromptFilter>) => {
    setFilter((f) => ({ ...f, ...patch }))
    setPage(0)
  }

  const clearFilters = () => {
    setSearch('')
    setFilter({})
    setPage(0)
  }

  const handleExport = async () => {
    setExporting(true)
    try {
      await downloadPromptsExcel(filter)
      showToast(t('prompts.exported'), 'success')
    } catch (e: any) {
      showToast(t('prompts.exportFailed', { error: e.message || String(e) }), 'error')
    } finally {
      setExporting(false)
    }
  }

  const copy = async (id: string, value: string) => {
    try {
      await navigator.clipboard.writeText(value)
      setCopied(id)
      setTimeout(() => setCopied((c) => (c === id ? null : c)), 1200)
    } catch {
      // clipboard unavailable (insecure context)
    }
  }

  const fmtTime = (iso: string) =>
    new Date(iso).toLocaleString(lang === 'vi' ? 'vi-VN' : 'en-GB', {
      year: 'numeric',
      month: '2-digit',
      day: '2-digit',
      hour: '2-digit',
      minute: '2-digit',
    })

  const total = data?.total ?? 0
  const pages = Math.max(1, Math.ceil(total / PAGE_SIZE))
  const allPrompts = data?.users.reduce((sum, u) => sum + u.prompts, 0) ?? 0
  const hasFilter = Boolean(filter.q || filter.userId || filter.dateFrom || filter.dateTo)

  return (
    <div className="prompts-page">
      <div className="prompts-head">
        <div>
          <h1 className="prompts-title">{t('prompts.title')}</h1>
          <p className="muted">{t('prompts.subtitle')}</p>
        </div>
        <div className="prompts-head-actions">
          <button className="btn btn-secondary" onClick={load} disabled={loading}>
            <RefreshCw size={15} className={loading ? 'spinner' : undefined} />
            <span>{t('prompts.refresh')}</span>
          </button>
          <button className="btn btn-primary" onClick={handleExport} disabled={exporting || total === 0}>
            <Download size={15} />
            <span>{exporting ? t('prompts.exporting') : t('prompts.exportExcel')}</span>
          </button>
        </div>
      </div>

      <div className="prompts-stats">
        <div className="prompts-stat">
          <span className="prompts-stat-label">{t('prompts.statTotal')}</span>
          <span className="prompts-stat-value">{allPrompts}</span>
        </div>
        <div className="prompts-stat">
          <span className="prompts-stat-label">{t('prompts.statUsers')}</span>
          <span className="prompts-stat-value">{data?.users.length ?? 0}</span>
        </div>
        <div className="prompts-stat">
          <span className="prompts-stat-label">{t('prompts.statMatching')}</span>
          <span className="prompts-stat-value">{total}</span>
        </div>
      </div>

      <div className="prompts-filters">
        <label className="prompts-search">
          <Search size={15} />
          <input
            className="input"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder={t('prompts.search')}
          />
        </label>
        <select
          className="input prompts-select"
          value={filter.userId ?? ''}
          onChange={(e) => updateFilter({ userId: e.target.value || undefined })}
        >
          <option value="">{t('prompts.allUsers')}</option>
          {data?.users.map((u) => (
            <option key={u.user_id} value={u.user_id}>
              {(u.username ?? u.user_id) + ` (${u.prompts})`}
            </option>
          ))}
        </select>
        <label className="prompts-date">
          <span>{t('prompts.from')}</span>
          <input
            type="date"
            className="input"
            value={filter.dateFrom ?? ''}
            max={filter.dateTo}
            onChange={(e) => updateFilter({ dateFrom: e.target.value || undefined })}
          />
        </label>
        <label className="prompts-date">
          <span>{t('prompts.to')}</span>
          <input
            type="date"
            className="input"
            value={filter.dateTo ?? ''}
            min={filter.dateFrom}
            onChange={(e) => updateFilter({ dateTo: e.target.value || undefined })}
          />
        </label>
        {hasFilter && (
          <button className="btn btn-secondary prompts-clear" onClick={clearFilters}>
            <X size={14} />
            <span>{t('prompts.clear')}</span>
          </button>
        )}
      </div>

      {error && <div className="prompts-error">{t('prompts.loadFailed', { error })}</div>}

      <div className="card prompts-table-wrap">
        <table className="prompts-table">
          <thead>
            <tr>
              <th className="col-idx">#</th>
              <th className="col-time">{t('prompts.time')}</th>
              <th className="col-user">{t('prompts.user')}</th>
              <th>{t('prompts.prompt')}</th>
              <th>{t('prompts.reply')}</th>
              <th className="col-conv">{t('prompts.conversation')}</th>
            </tr>
          </thead>
          <tbody>
            {data?.prompts.map((p, i) => {
              const open = expanded === p.id
              return (
                <tr key={p.id} className={open ? 'is-open' : undefined} onClick={() => setExpanded(open ? null : p.id)}>
                  <td className="col-idx">{page * PAGE_SIZE + i + 1}</td>
                  <td className="col-time">{fmtTime(p.created_at)}</td>
                  <td className="col-user">
                    {p.username ?? <span className="muted" title={p.user_id}>{t('prompts.anonymous')}</span>}
                  </td>
                  <td>
                    <div className="prompts-text-row">
                      <div className={`prompts-text${open ? '' : ' clamp'}`}>{p.text}</div>
                      <button
                        className="prompts-copy"
                        title={copied === p.id ? t('prompts.copied') : t('prompts.copy')}
                        onClick={(e) => {
                          e.stopPropagation()
                          copy(p.id, p.text)
                        }}
                      >
                        {copied === p.id ? <Check size={13} /> : <Copy size={13} />}
                      </button>
                    </div>
                  </td>
                  <td>
                    {p.reply_status ? (
                      <span className={`badge ${STATUS_BADGE[p.reply_status] ?? 'badge-blue'}`}>{p.reply_status}</span>
                    ) : (
                      <span className="muted">{t('prompts.noReply')}</span>
                    )}
                    {p.reply_text && (
                      <div className={`prompts-reply${open ? '' : ' clamp'}`}>{p.reply_text}</div>
                    )}
                  </td>
                  <td className="col-conv" title={p.conversation_id}>
                    <div className="prompts-text clamp">{p.conversation_title}</div>
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
        {data && data.prompts.length === 0 && (
          <div className="docs-empty-flat">{hasFilter ? t('prompts.noMatch') : t('prompts.empty')}</div>
        )}
      </div>

      {total > PAGE_SIZE && (
        <div className="prompts-pager">
          <button className="btn btn-secondary" disabled={page === 0 || loading} onClick={() => setPage(page - 1)}>
            <ChevronLeft size={15} />
            <span>{t('prompts.prev')}</span>
          </button>
          <span className="muted">{t('prompts.page', { page: page + 1, pages })}</span>
          <button
            className="btn btn-secondary"
            disabled={page + 1 >= pages || loading}
            onClick={() => setPage(page + 1)}
          >
            <span>{t('prompts.next')}</span>
            <ChevronRight size={15} />
          </button>
        </div>
      )}
    </div>
  )
}
