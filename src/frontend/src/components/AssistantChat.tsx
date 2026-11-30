import React, { useEffect, useRef, useState } from 'react'
import { ArrowUp, Bot, ChevronDown, ChevronRight, Paperclip, RefreshCw, Sparkles, Wrench, X } from 'lucide-react'
import { sendChat } from '../api'
import { ChatAction, ChatTurn } from '../types'

interface AssistantChatProps {
  showToast: (msg: string, type?: 'success' | 'error' | 'info') => void
}

const SUGGESTIONS = [
  'Điều kiện để sinh viên được xét cấp học bổng học tập là gì?',
  'Những tài liệu nào đã được tải lên?',
  'Sinh viên phải tích lũy tối thiểu bao nhiêu tín chỉ trong học kỳ?',
]

// One line per tool call: what the assistant asked a process for, and the gist of the answer
const summary = (a: ChatAction): string => {
  if (a.error) return `failed: ${a.error}`
  const r = a.result as any
  if (a.tool === 'ask_graph') {
    if (r?.error) return r.error
    const best = r?.candidates?.[0]
    return `${r?.state}${best ? ` · best: ${best.name} (${Math.round((best.score ?? 0) * 100)}%)` : ' · no candidates'}`
  }
  if (a.tool === 'verify') {
    if (!Array.isArray(r)) return r?.error ?? 'done'
    return r.map((v: any) => v.error ? `${v.target_id?.slice(0, 8)}: failed` : v.result).join(' · ')
  }
  if (a.tool === 'upload_document') return r?.error ?? `uploaded ${r?.filename} · ${r?.state}`
  if (a.tool === 'list_documents') return `${Array.isArray(r) ? r.length : 0} document(s)`
  if (a.tool === 'document_status') return r?.error ?? `${r?.state} · drafts ${JSON.stringify(r?.node_drafts ?? {})}`
  if (a.tool === 'read_file') return 'read a skill'
  return typeof r === 'string' ? r.slice(0, 80) : 'done'
}

const argText = (a: ChatAction) =>
  Object.values(a.args ?? {}).filter((v) => typeof v === 'string' && v.length < 120).join(', ')

// **bold** inside one line, rendered as elements (never as HTML)
const inline = (line: string) =>
  line.split(/(\*\*[^*]+\*\*)/g).map((part, i) =>
    part.startsWith('**') && part.endsWith('**') ? <strong key={i}>{part.slice(2, -2)}</strong> : part
  )

// The small markdown the model writes: paragraphs, "- " / "1. " lists, **bold**
const Reply: React.FC<{ text: string }> = ({ text }) => {
  const blocks: React.ReactNode[] = []
  let items: { ordered: boolean; text: string }[] = []
  const flush = () => {
    if (!items.length) return
    const Tag = items[0].ordered ? 'ol' : 'ul'
    blocks.push(<Tag key={blocks.length}>{items.map((it, i) => <li key={i}>{inline(it.text)}</li>)}</Tag>)
    items = []
  }
  for (const raw of text.split('\n')) {
    const line = raw.trim()
    const bullet = line.match(/^[-*•]\s+(.*)/)
    const numbered = line.match(/^\d+[.)]\s+(.*)/)
    if (bullet || numbered) {
      const ordered = !!numbered
      if (items.length && items[0].ordered !== ordered) flush()
      items.push({ ordered, text: (bullet ?? numbered)![1] })
    } else {
      flush()
      if (line) blocks.push(<p key={blocks.length}>{inline(line)}</p>)
    }
  }
  flush()
  return <div className="reply">{blocks}</div>
}

const Actions: React.FC<{ actions: ChatAction[] }> = ({ actions }) => {
  const [show, setShow] = useState(false)
  const [open, setOpen] = useState<number | null>(null)
  if (actions.length === 0) return null
  const steps = [...actions].sort((a, b) => a.step - b.step)
  return (
    <div className="agent-steps">
      <button className="link-btn" onClick={() => setShow(!show)} aria-expanded={show}>
        {show ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
        {steps.length} step{steps.length > 1 ? 's' : ''}
      </button>
      {show && <Steps actions={steps} open={open} setOpen={setOpen} />}
    </div>
  )
}

const Steps: React.FC<{ actions: ChatAction[]; open: number | null; setOpen: (s: number | null) => void }> = ({
  actions,
  open,
  setOpen,
}) => {
  return (
    <ol className="agent-log" aria-label="Assistant actions">
      {actions.map((a) => (
        <li key={a.step} className={a.error ? 'agent-step agent-step-error' : 'agent-step'}>
          <button className="agent-step-head" onClick={() => setOpen(open === a.step ? null : a.step)}
                  aria-expanded={open === a.step}>
            {open === a.step ? <ChevronDown size={13} /> : <ChevronRight size={13} />}
            <Wrench size={12} />
            <code>{a.tool}</code>
            {argText(a) && <span className="agent-step-args">“{argText(a)}”</span>}
            <span className="agent-step-sum">{summary(a)}</span>
            <span className="agent-step-ms">{a.ms} ms</span>
          </button>
          {open === a.step && <pre className="agent-step-body">{JSON.stringify(a.error ?? a.result, null, 2)}</pre>}
        </li>
      ))}
    </ol>
  )
}

export const AssistantChat: React.FC<AssistantChatProps> = ({ showToast }) => {
  const [turns, setTurns] = useState<ChatTurn[]>([])
  const [input, setInput] = useState('')
  const [file, setFile] = useState<File | null>(null)
  const [sending, setSending] = useState(false)
  const bottom = useRef<HTMLDivElement>(null)
  const picker = useRef<HTMLInputElement>(null)

  useEffect(() => {
    bottom.current?.scrollIntoView({ behavior: 'smooth' }) // returns a Promise in recent Chromium: never return it
  }, [turns])

  const send = async (text: string) => {
    const message = text.trim()
    if (!message || sending) return
    const history = turns.filter((t) => !t.pending).map((t) => ({ role: t.role, text: t.text }))
    const id = Math.random().toString(36).slice(2, 9)
    setTurns((prev) => [
      ...prev,
      { id: `${id}-u`, role: 'user', text: message, file: file?.name },
      { id, role: 'assistant', text: '', pending: true },
    ])
    setInput('')
    setSending(true)
    const attached = file
    setFile(null)
    try {
      const res = await sendChat(message, history, attached)
      setTurns((prev) => prev.map((t) => (t.id === id
        ? { ...t, text: res.reply, actions: res.actions, status: res.status, sources: res.sources, pending: false }
        : t)))
    } catch (err: any) {
      setTurns((prev) => prev.filter((t) => t.id !== id))
      showToast(err.message || 'The assistant could not answer', 'error')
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
        {turns.length === 0 ? (
          <div className="chat-empty">
            <div className="chat-empty-icon"><Sparkles size={22} /></div>
            <h2>Ask the assistant</h2>
            <p>It searches the knowledge graph through Agent 3, uploads documents for node generation, and shows each step it takes.</p>
            <div className="suggestions">
              {SUGGESTIONS.map((s) => (
                <button key={s} className="suggestion" onClick={() => send(s)}>{s}</button>
              ))}
            </div>
          </div>
        ) : (
          <div className="chat-thread">
            {turns.map((t) =>
              t.role === 'user' ? (
                <div key={t.id} className="msg msg-user">
                  <div className="bubble">
                    {t.text}
                    {t.file && <div className="attachment-chip"><Paperclip size={12} /> {t.file}</div>}
                  </div>
                </div>
              ) : (
                <div key={t.id} className="msg msg-bot">
                  <div className="avatar"><Bot size={16} /></div>
                  <div className="bubble">
                    {t.pending ? (
                      <div className="typing"><span /><span /><span /><em>The assistant is working…</em></div>
                    ) : (
                      <>
                        <Reply text={t.text} />
                        <Actions actions={t.actions ?? []} />
                      </>
                    )}
                  </div>
                </div>
              )
            )}
            <div ref={bottom} />
          </div>
        )}
      </div>

      <form className="composer" onSubmit={(e) => { e.preventDefault(); send(input) }}>
        <input ref={picker} type="file" hidden accept=".txt,.md,.pdf"
               onChange={(e) => { setFile(e.target.files?.[0] ?? null); e.target.value = '' }} />
        <button type="button" className="icon-btn" onClick={() => picker.current?.click()} aria-label="Attach a document"
                title="Attach a document">
          <Paperclip size={16} />
        </button>
        {file && (
          <span className="attachment-chip">
            {file.name}
            <button type="button" className="icon-btn" onClick={() => setFile(null)} aria-label="Remove attachment"><X size={12} /></button>
          </span>
        )}
        <textarea rows={1} value={input} onChange={(e) => setInput(e.target.value)} onKeyDown={onKeyDown}
                  placeholder={file ? 'Say what to do with the file…' : 'Ask a question, or attach a document to add it…'}
                  aria-label="Message" />
        <button type="submit" className="send" disabled={!input.trim() || sending} aria-label="Send">
          {sending ? <RefreshCw size={16} className="spinner" /> : <ArrowUp size={16} />}
        </button>
      </form>
      <p className="composer-hint">Enter to send · Shift + Enter for a new line</p>
    </div>
  )
}
