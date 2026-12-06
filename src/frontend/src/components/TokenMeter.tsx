import React, { useCallback, useEffect, useRef, useState } from 'react'
import { Coins } from 'lucide-react'
import { getUsage } from '../api'
import { MessageKey, useI18n } from '../i18n'
import { UsageSummary, UsageTotals } from '../types'

const WINDOWS: { hours: number; key: MessageKey }[] = [
  { hours: 1, key: 'usage.h1' },
  { hours: 24, key: 'usage.h24' },
  { hours: 24 * 7, key: 'usage.d7' },
  { hours: 24 * 30, key: 'usage.d30' },
]
const WINDOW_KEY = 'kg_usage_window'
const BUDGET_KEY = 'kg_usage_budget'
const DEFAULT_BUDGET = 2_000_000
const REFRESH_MS = 15_000

function readNumber(key: string, fallback: number): number {
  try {
    const v = Number(localStorage.getItem(key))
    return Number.isFinite(v) && v > 0 ? v : fallback
  } catch {
    return fallback
  }
}

function writeNumber(key: string, value: number) {
  try {
    localStorage.setItem(key, String(value))
  } catch {
    // per-viewer convenience only
  }
}

const tokensOf = (u: UsageTotals) => u.input_tokens + u.output_tokens + u.cache_read + u.cache_write

export function formatTokens(n: number): string {
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(n >= 10_000_000 ? 0 : 1)}M`
  if (n >= 1_000) return `${(n / 1_000).toFixed(n >= 10_000 ? 0 : 1)}k`
  return String(n)
}

const formatCost = (usd: number) => (usd >= 100 ? usd.toFixed(0) : usd >= 1 ? usd.toFixed(2) : usd.toFixed(3))

export const TokenMeter: React.FC = () => {
  const { t } = useI18n()
  const [hours, setHours] = useState(() => readNumber(WINDOW_KEY, 24))
  const [budget, setBudget] = useState(() => readNumber(BUDGET_KEY, DEFAULT_BUDGET))
  const [budgetDraft, setBudgetDraft] = useState(String(budget))
  const [data, setData] = useState<UsageSummary | null>(null)
  const [error, setError] = useState(false)
  const [open, setOpen] = useState(false)
  const wrapRef = useRef<HTMLDivElement>(null)

  const load = useCallback(async () => {
    try {
      const next = await getUsage(hours)
      // a misrouted request gets the app's HTML instead of JSON: count it as an error, never render it
      if (!next || typeof next !== 'object' || !next.total || !Array.isArray(next.by_agent)) {
        throw new Error('bad usage reply')
      }
      setData(next)
      setError(false)
    } catch {
      setError(true)
    }
  }, [hours])

  useEffect(() => {
    load()
    const id = setInterval(load, REFRESH_MS)
    return () => clearInterval(id)
  }, [load])

  useEffect(() => {
    if (!open) return
    const onDown = (e: MouseEvent) => {
      if (wrapRef.current && !wrapRef.current.contains(e.target as Node)) setOpen(false)
    }
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && setOpen(false)
    document.addEventListener('mousedown', onDown)
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('mousedown', onDown)
      document.removeEventListener('keydown', onKey)
    }
  }, [open])

  const pickWindow = (h: number) => {
    setHours(h)
    writeNumber(WINDOW_KEY, h)
  }

  const saveBudget = () => {
    const v = Math.round(Number(budgetDraft.replace(/[^\d]/g, '')))
    if (v > 0) {
      setBudget(v)
      writeNumber(BUDGET_KEY, v)
      setBudgetDraft(String(v))
    } else {
      setBudgetDraft(String(budget))
    }
  }

  const used = data ? tokensOf(data.total) : 0
  const pct = Math.min(100, (used / budget) * 100)
  const level = pct >= 90 ? 'danger' : pct >= 70 ? 'warn' : 'ok'
  const windowLabel = t(WINDOWS.find((w) => w.hours === hours)?.key ?? 'usage.h24')
  const maxAgent = data?.by_agent.length ? tokensOf(data.by_agent[0]) : 0

  return (
    <div className="token-meter-wrap" ref={wrapRef}>
      <button
        type="button"
        className={`token-meter level-${level} ${open ? 'open' : ''}`}
        onClick={() => setOpen((o) => !o)}
        aria-haspopup="dialog"
        aria-expanded={open}
        title={t('usage.title')}
      >
        <Coins size={14} />
        <span className="tm-text">{error && !data ? '—' : formatTokens(used)}</span>
        <span
          className="tm-bar"
          role="meter"
          aria-label={t('usage.title')}
          aria-valuemin={0}
          aria-valuemax={budget}
          aria-valuenow={used}
        >
          <span className="tm-fill" style={{ width: `${pct}%` }} />
        </span>
        <span className="tm-window">{windowLabel}</span>
      </button>

      {open && (
        <div className="token-meter-panel" role="dialog" aria-label={t('usage.title')}>
          <div className="sd-section">
            <div className="sd-label">{t('usage.window')}</div>
            <div className="tm-windows" role="group">
              {WINDOWS.map((w) => (
                <button
                  key={w.hours}
                  type="button"
                  className={`sd-choice ${hours === w.hours ? 'active' : ''}`}
                  aria-pressed={hours === w.hours}
                  onClick={() => pickWindow(w.hours)}
                >
                  {t(w.key)}
                </button>
              ))}
            </div>
          </div>

          <div className="sd-section">
            <div className="tm-headline">
              <span className="tm-big">{formatTokens(used)}</span>
              <span className="tm-pct">{pct.toFixed(0)}%</span>
            </div>
            <div className={`tm-bar tm-bar-lg level-${level}`}>
              <span className="tm-fill" style={{ width: `${pct}%` }} />
            </div>
            <div className="tm-sub">
              {t('usage.used', { used: used.toLocaleString(), budget: budget.toLocaleString() })}
            </div>
            {data && (
              <div className="tm-cost" title={t('usage.costNote')}>
                {t('usage.cost', { cost: formatCost(data.total.cost_usd) })}
                {' · '}
                {t('usage.calls', { count: data.total.calls.toLocaleString() })}
              </div>
            )}
            {data && data.total.unpriced_tokens > 0 && (
              <div className="tm-note">{t('usage.unpriced', { count: formatTokens(data.total.unpriced_tokens) })}</div>
            )}
            {error && <div className="tm-note tm-error">{t('usage.error')}</div>}
          </div>

          {data && used > 0 && (
            <div className="sd-section">
              <dl className="tm-split">
                <dt>{t('usage.input')}</dt>
                <dd>{formatTokens(data.total.input_tokens)}</dd>
                <dt>{t('usage.output')}</dt>
                <dd>{formatTokens(data.total.output_tokens)}</dd>
                <dt>{t('usage.cacheRead')}</dt>
                <dd>{formatTokens(data.total.cache_read)}</dd>
                <dt>{t('usage.cacheWrite')}</dt>
                <dd>{formatTokens(data.total.cache_write)}</dd>
              </dl>
            </div>
          )}

          <div className="sd-section">
            <div className="sd-label">{t('usage.byAgent')}</div>
            {!data || data.by_agent.length === 0 ? (
              <div className="tm-note">{t('usage.none')}</div>
            ) : (
              <ul className="tm-agents">
                {data.by_agent.map((a) => {
                  const n = tokensOf(a)
                  return (
                    <li key={a.agent} title={a.models.join(', ')}>
                      <div className="tm-agent-row">
                        <span className="tm-agent-name">{a.agent}</span>
                        <span className="tm-agent-num">
                          {formatTokens(n)} · ${formatCost(a.cost_usd)}
                        </span>
                      </div>
                      <div className="tm-bar tm-bar-thin">
                        <span className="tm-fill" style={{ width: `${maxAgent ? (n / maxAgent) * 100 : 0}%` }} />
                      </div>
                    </li>
                  )
                })}
              </ul>
            )}
          </div>

          <div className="sd-section">
            <div className="sd-label">{t('usage.budget')}</div>
            <div className="sd-api-row">
              <input
                className="sd-input"
                inputMode="numeric"
                value={budgetDraft}
                onChange={(e) => setBudgetDraft(e.target.value)}
                onBlur={saveBudget}
                onKeyDown={(e) => e.key === 'Enter' && saveBudget()}
              />
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
