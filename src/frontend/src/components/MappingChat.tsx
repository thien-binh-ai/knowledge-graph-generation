import React, { useEffect, useRef, useState } from 'react'
import { ArrowUp, Bot, ChevronDown, ChevronRight, Network, RefreshCw, Sparkles } from 'lucide-react'
import { getMapStatus, submitMap } from '../api'
import { MapCandidate, MapRequest } from '../types'
import { MappingVisualGraph } from './MappingVisualGraph'

interface MappingChatProps {
  showToast: (msg: string, type?: 'success' | 'error' | 'info') => void
}

const SUGGESTIONS = [
  'Điều kiện để sinh viên được xét cấp học bổng học tập là gì?',
  'Quỹ học bổng khuyến khích học tập được trích lập bao nhiêu % học phí?',
  'Điểm chữ B+ tương ứng thang điểm 100 là bao nhiêu?',
  'Sinh viên phải tích lũy tối thiểu bao nhiêu tín chỉ trong học kỳ?',
]

const DONE = new Set(['Mapped', 'NoMatch', 'Resolved', 'Failed'])
const SIGNALS: Array<[keyof NonNullable<MapCandidate['scores']>, string]> = [
  ['semantics', 'Semantics'],
  ['facts', 'Facts'],
  ['keywords', 'Keywords'],
  ['invariants', 'Invariants'],
]

const pct = (v?: number) => `${Math.round((v ?? 0) * 100)}%`

const ScoreBar: React.FC<{ value: number }> = ({ value }) => (
  <div className="score-bar" title={pct(value)}>
    <div className={`score-fill ${value >= 0.75 ? 'good' : 'weak'}`} style={{ width: pct(value) }} />
  </div>
)

const Answer: React.FC<{ request: MapRequest }> = ({ request }) => {
  const [showGraph, setShowGraph] = useState(false)
  const [showOthers, setShowOthers] = useState(false)

  if (!DONE.has(request.state)) {
    return (
      <div className="typing">
        <span /><span /><span />
        <em>Agent 3 is matching your question to the graph…</em>
      </div>
    )
  }
  if (request.state === 'Failed') return <p className="muted">The worker could not resolve this request.</p>

  const candidates = request.candidates ?? []
  const [best, ...others] = candidates
  if (!best) return <p>The graph has no nodes yet. Upload a document first.</p>

  const mapped = request.state === 'Mapped' || request.state === 'Resolved'
  return (
    <div className="answer">
      <p className="answer-lead">
        {mapped ? 'Best match:' : 'No node is close enough (score below 75%). The nearest one:'}
      </p>

      <div className={`match ${mapped ? '' : 'match-weak'}`}>
        <div className="match-head">
          <div>
            <span className="match-name">{best.name}</span>
            {best.type && <span className="chip">{best.type}</span>}
          </div>
          <span className={`score ${(best.score ?? 0) >= 0.75 ? 'good' : 'weak'}`}>{pct(best.score)}</span>
        </div>
        {best.facts && best.facts.length > 0 && (
          <ul className="facts">
            {best.facts.map((f, i) => <li key={i}>{f}</li>)}
          </ul>
        )}
        {best.scores && (
          <div className="signals">
            {SIGNALS.filter(([k]) => best.scores?.[k] !== undefined).map(([k, label]) => (
              <div key={k} className="signal">
                <span>{label}</span>
                <ScoreBar value={best.scores?.[k] ?? 0} />
              </div>
            ))}
          </div>
        )}
      </div>

      <div className="answer-actions">
        {others.length > 0 && (
          <button className="link-btn" onClick={() => setShowOthers(!showOthers)}>
            {showOthers ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
            {others.length} other candidate{others.length > 1 ? 's' : ''}
          </button>
        )}
        <button className="link-btn" onClick={() => setShowGraph(!showGraph)}>
          <Network size={14} /> {showGraph ? 'Hide' : 'Show'} trace graph
        </button>
      </div>

      {showOthers && (
        <div className="others">
          {others.map((c, i) => (
            <div key={c.node_id ?? i} className="other">
              <span className="other-name">{c.name}</span>
              <ScoreBar value={c.score ?? 0} />
              <span className="other-score">{pct(c.score)}</span>
            </div>
          ))}
        </div>
      )}

      {showGraph && (
        <div className="trace">
          <MappingVisualGraph request={request} />
        </div>
      )}
    </div>
  )
}

export const MappingChat: React.FC<MappingChatProps> = ({ showToast }) => {
  const [messages, setMessages] = useState<MapRequest[]>([])
  const [input, setInput] = useState('')
  const [sending, setSending] = useState(false)
  const timers = useRef<Record<string, number>>({})
  const bottom = useRef<HTMLDivElement>(null)

  useEffect(() => () => Object.values(timers.current).forEach(clearInterval), [])
  useEffect(() => {
    bottom.current?.scrollIntoView({ behavior: 'smooth' }) // returns a Promise in recent Chromium: never return it
  }, [messages])

  const update = (r: MapRequest) => setMessages((prev) => prev.map((m) => (m.id === r.id ? r : m)))

  const poll = (id: string) => {
    timers.current[id] = window.setInterval(async () => {
      try {
        const r = await getMapStatus(id)
        update(r)
        if (DONE.has(r.state)) {
          clearInterval(timers.current[id])
          delete timers.current[id]
        }
      } catch (err: any) {
        clearInterval(timers.current[id])
        delete timers.current[id]
        showToast(err.message || 'Could not read the answer', 'error')
      }
    }, 600)
  }

  const send = async (text: string) => {
    const question = text.trim()
    if (!question || sending) return
    setSending(true)
    try {
      const res = await submitMap(question)
      setMessages((prev) => [...prev, { id: res.id, state: res.state, input: question, candidates: null }])
      setInput('')
      poll(res.id)
    } catch (err: any) {
      showToast(err.message || 'Could not send the question', 'error')
    } finally {
      setSending(false)
    }
  }

  const onKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault()
      send(input)
    }
  }

  return (
    <div className="chat">
      <div className="chat-scroll">
        {messages.length === 0 ? (
          <div className="chat-empty">
            <div className="chat-empty-icon"><Sparkles size={22} /></div>
            <h2>Ask the knowledge graph</h2>
            <p>Agent 3 maps your question to the closest verified nodes, using facts, keywords, meaning and invariants.</p>
            <div className="suggestions">
              {SUGGESTIONS.map((s) => (
                <button key={s} className="suggestion" onClick={() => send(s)}>{s}</button>
              ))}
            </div>
          </div>
        ) : (
          <div className="chat-thread">
            {messages.map((m) => (
              <React.Fragment key={m.id}>
                <div className="msg msg-user"><div className="bubble">{m.input}</div></div>
                <div className="msg msg-bot">
                  <div className="avatar"><Bot size={16} /></div>
                  <div className="bubble"><Answer request={m} /></div>
                </div>
              </React.Fragment>
            ))}
            <div ref={bottom} />
          </div>
        )}
      </div>

      <form
        className="composer"
        onSubmit={(e) => {
          e.preventDefault()
          send(input)
        }}
      >
        <textarea
          rows={1}
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={onKeyDown}
          placeholder="Ask about a regulation, a rule or a requirement…"
          aria-label="Question"
        />
        <button type="submit" className="send" disabled={!input.trim() || sending} aria-label="Send">
          {sending ? <RefreshCw size={16} className="spinner" /> : <ArrowUp size={16} />}
        </button>
      </form>
      <p className="composer-hint">Enter to send · Shift + Enter for a new line</p>
    </div>
  )
}
