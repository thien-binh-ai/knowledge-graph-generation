import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import {
  ArrowUp,
  Bot,
  Check,
  ChevronDown,
  ChevronRight,
  LogIn,
  LogOut,
  MessageSquare,
  Monitor,
  Moon,
  PanelLeftClose,
  PanelLeftOpen,
  Pencil,
  Plus,
  RefreshCw,
  Search,
  Shield,
  Sparkles,
  Sun,
  Trash2,
  User,
  Wrench,
  X,
} from 'lucide-react'
import { Link, useSearchParams } from 'react-router'
import {
  clearAuthSession,
  deleteConversation as apiDeleteConversation,
  getAuthToken,
  getConversation as apiGetConversation,
  getMe,
  getStoredUser,
  listConversations as apiListConversations,
  logout,
  renameConversation as apiRenameConversation,
  sendChat,
} from '../api'
import { AuthUser, ChatAction, ChatTurn, ConversationSummary } from '../types'
import { useI18n } from '../i18n'
import { applyThemePreference, getThemePreference, ThemePreference } from '../theme'

interface UserChatPageProps {
  showToast: (msg: string, type?: 'success' | 'error' | 'info') => void
}

const USER_ID_KEY = 'kg_user_id'

const makeTempId = () =>
  typeof crypto !== 'undefined' && 'randomUUID' in crypto
    ? crypto.randomUUID()
    : `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 9)}`

function resolveInitialUserId(params: URLSearchParams): string {
  const fromQuery = (params.get('userId') || params.get('user_id') || '').trim()
  if (fromQuery) {
    try {
      localStorage.setItem(USER_ID_KEY, fromQuery)
    } catch {
      // ignore
    }
    return fromQuery
  }
  try {
    const saved = localStorage.getItem(USER_ID_KEY)?.trim()
    if (saved) return saved
    const generated = `user-${makeTempId().slice(0, 8)}`
    localStorage.setItem(USER_ID_KEY, generated)
    return generated
  } catch {
    return `user-${makeTempId().slice(0, 8)}`
  }
}

function groupByDate(
  convs: ConversationSummary[],
  labels: { today: string; yesterday: string; week: string; older: string }
): Array<{ key: string; label: string; items: ConversationSummary[] }> {
  const now = new Date()
  const startOfToday = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime()
  const dayMs = 86_400_000
  const groups: Array<{ key: string; label: string; items: ConversationSummary[] }> = [
    { key: 'today', label: labels.today, items: [] },
    { key: 'yesterday', label: labels.yesterday, items: [] },
    { key: 'week', label: labels.week, items: [] },
    { key: 'older', label: labels.older, items: [] },
  ]
  for (const c of convs) {
    const ts = Date.parse(c.updated_at || c.created_at) || 0
    if (ts >= startOfToday) groups[0].items.push(c)
    else if (ts >= startOfToday - dayMs) groups[1].items.push(c)
    else if (ts >= startOfToday - 7 * dayMs) groups[2].items.push(c)
    else groups[3].items.push(c)
  }
  return groups.filter((g) => g.items.length > 0)
}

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
    return r.map((v: any) => (v.error ? `${v.target_id?.slice(0, 8)}: failed` : v.result)).join(' · ')
  }
  if (a.tool === 'list_documents') return `${Array.isArray(r) ? r.length : 0} document(s)`
  if (a.tool === 'document_status') return r?.error ?? `${r?.state} · drafts ${JSON.stringify(r?.node_drafts ?? {})}`
  if (a.tool === 'read_file') return 'read a skill'
  return typeof r === 'string' ? r.slice(0, 80) : 'done'
}

const argText = (a: ChatAction) =>
  Object.values(a.args ?? {})
    .filter((v) => typeof v === 'string' && v.length < 120)
    .join(', ')

const inline = (line: string) =>
  line.split(/(\*\*[^*]+\*\*)/g).map((part, i) =>
    part.startsWith('**') && part.endsWith('**') ? <strong key={i}>{part.slice(2, -2)}</strong> : part
  )

const Reply: React.FC<{ text: string }> = ({ text }) => {
  const blocks: React.ReactNode[] = []
  let items: { ordered: boolean; text: string }[] = []
  const flush = () => {
    if (!items.length) return
    const Tag = items[0].ordered ? 'ol' : 'ul'
    blocks.push(
      <Tag key={blocks.length}>
        {items.map((it, i) => (
          <li key={i}>{inline(it.text)}</li>
        ))}
      </Tag>
    )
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
  const { t } = useI18n()
  const [show, setShow] = useState(false)
  const [open, setOpen] = useState<number | null>(null)
  if (actions.length === 0) return null
  const steps = [...actions].sort((a, b) => a.step - b.step)
  return (
    <div className="agent-steps">
      <button className="link-btn" onClick={() => setShow(!show)} aria-expanded={show}>
        {show ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
        {t('chat.steps', { count: steps.length })}
      </button>
      {show && (
        <ol className="agent-log" aria-label="Assistant actions">
          {steps.map((a) => (
            <li key={a.step} className={a.error ? 'agent-step agent-step-error' : 'agent-step'}>
              <button
                className="agent-step-head"
                onClick={() => setOpen(open === a.step ? null : a.step)}
                aria-expanded={open === a.step}
              >
                {open === a.step ? <ChevronDown size={13} /> : <ChevronRight size={13} />}
                <Wrench size={12} />
                <code>{a.tool}</code>
                {argText(a) && <span className="agent-step-args">“{argText(a)}”</span>}
                <span className="agent-step-sum">{summary(a)}</span>
                <span className="agent-step-ms">{a.ms} ms</span>
              </button>
              {open === a.step && (
                <pre className="agent-step-body">{JSON.stringify(a.error ?? a.result, null, 2)}</pre>
              )}
            </li>
          ))}
        </ol>
      )}
    </div>
  )
}

export const UserChatPage: React.FC<UserChatPageProps> = ({ showToast }) => {
  const [searchParams, setSearchParams] = useSearchParams()
  const { lang, setLang, t } = useI18n()
  const [authUser, setAuthUser] = useState<AuthUser | null>(() => (getAuthToken() ? getStoredUser() : null))
  const [guestUserId, setGuestUserId] = useState<string>(() => resolveInitialUserId(searchParams))
  const userId = authUser ? authUser.id : guestUserId
  const [editingUser, setEditingUser] = useState(false)
  const [userDraft, setUserDraft] = useState(guestUserId)

  useEffect(() => {
    if (!getAuthToken()) return
    let cancelled = false
    getMe()
      .then((me) => {
        if (!cancelled) setAuthUser(me)
      })
      .catch(() => {
        if (!cancelled) {
          clearAuthSession()
          setAuthUser(null)
        }
      })
    return () => {
      cancelled = true
    }
  }, [])

  const [conversations, setConversations] = useState<ConversationSummary[]>([])
  const [turnsByConv, setTurnsByConv] = useState<Record<string, ChatTurn[]>>({})
  const [draftTurns, setDraftTurns] = useState<ChatTurn[]>([]) // optimistic turns before a brand-new conv gets its DB id
  const [activeId, setActiveId] = useState<string | null>(null)
  const [loadingList, setLoadingList] = useState(false)
  const [loadingConv, setLoadingConv] = useState(false)
  const [sendingKey, setSendingKey] = useState<string | null>(null) // convId or '__new__'

  const [sidebarOpen, setSidebarOpen] = useState<boolean>(() =>
    typeof window !== 'undefined' ? window.innerWidth > 860 : true
  )
  const [search, setSearch] = useState('')
  const [editingId, setEditingId] = useState<string | null>(null)
  const [editTitle, setEditTitle] = useState('')
  const [input, setInput] = useState('')
  const [theme, setTheme] = useState<ThemePreference>(getThemePreference)
  const bottomRef = useRef<HTMLDivElement>(null)
  const inputRef = useRef<HTMLTextAreaElement>(null)
  const activeIdRef = useRef<string | null>(activeId)
  activeIdRef.current = activeId

  const activeConversation = useMemo(
    () => conversations.find((c) => c.id === activeId) ?? null,
    [conversations, activeId]
  )
  const turns: ChatTurn[] = activeId ? turnsByConv[activeId] ?? [] : draftTurns
  const isSending = sendingKey !== null && (activeId ? sendingKey === activeId : sendingKey === '__new__')

  // Opening the assistant starts a new conversation; earlier ones stay in the sidebar to pick from
  const loadList = useCallback(
    async (uid: string) => {
      setLoadingList(true)
      try {
        const list = await apiListConversations(uid)
        setConversations(list)
      } catch (err: any) {
        showToast(err.message || t('chat.errLoadHistory'), 'error')
      } finally {
        setLoadingList(false)
      }
    },
    [showToast]
  )

  // Reload history whenever userId changes
  useEffect(() => {
    setActiveId(null)
    setTurnsByConv({})
    setDraftTurns([])
    loadList(userId)
  }, [userId, loadList])

  // Load selected conversation's messages from DB
  useEffect(() => {
    if (!activeId) return
    if (turnsByConv[activeId]) return
    let cancelled = false
    setLoadingConv(true)
    apiGetConversation(activeId, userId)
      .then((conv) => {
        if (cancelled) return
        setTurnsByConv((prev) => ({ ...prev, [activeId]: conv.turns }))
      })
      .catch((err: any) => {
        if (!cancelled) showToast(err.message || t('chat.errLoadConv'), 'error')
      })
      .finally(() => {
        if (!cancelled) setLoadingConv(false)
      })
    return () => {
      cancelled = true
    }
  }, [activeId, userId, turnsByConv, showToast])

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [activeId, turns.length])

  const toggleTheme = () => {
    const order: ThemePreference[] = ['light', 'dark', 'system']
    const next = order[(order.indexOf(theme) + 1) % order.length]
    applyThemePreference(next)
    setTheme(next)
  }

  const themeLabel =
    theme === 'light' ? t('nav.light') : theme === 'dark' ? t('nav.dark') : t('nav.system')

  const commitUserId = () => {
    const trimmed = userDraft.trim()
    setEditingUser(false)
    if (!trimmed || trimmed === guestUserId) {
      setUserDraft(guestUserId)
      return
    }
    try {
      localStorage.setItem(USER_ID_KEY, trimmed)
    } catch {
      // ignore
    }
    setGuestUserId(trimmed)
    setSearchParams({ userId: trimmed }, { replace: true })
  }

  const handleLogout = async () => {
    await logout()
    setAuthUser(null)
    showToast(t('admin.signedOut'), 'info')
  }

  const startNewChat = () => {
    setActiveId(null)
    setDraftTurns([])
    setEditingId(null)
    setInput('')
    if (window.innerWidth <= 860) setSidebarOpen(false)
    setTimeout(() => inputRef.current?.focus(), 0)
  }

  const selectConversation = (id: string) => {
    setActiveId(id)
    setEditingId(null)
    if (window.innerWidth <= 860) setSidebarOpen(false)
  }

  const beginRename = (c: ConversationSummary, e: React.MouseEvent) => {
    e.stopPropagation()
    setEditingId(c.id)
    setEditTitle(c.title)
  }

  const commitRename = async (id: string) => {
    const trimmed = editTitle.trim()
    setEditingId(null)
    if (!trimmed) return
    try {
      const updated = await apiRenameConversation(id, userId, trimmed)
      setConversations((prev) => prev.map((c) => (c.id === id ? updated : c)))
    } catch (err: any) {
      showToast(err.message || t('chat.errRename'), 'error')
    }
  }

  const deleteConversation = async (id: string, e: React.MouseEvent) => {
    e.stopPropagation()
    try {
      await apiDeleteConversation(id, userId)
      setConversations((prev) => {
        const next = prev.filter((c) => c.id !== id)
        if (activeId === id) setActiveId(next[0]?.id ?? null)
        return next
      })
      setTurnsByConv((prev) => {
        const next = { ...prev }
        delete next[id]
        return next
      })
      if (editingId === id) setEditingId(null)
    } catch (err: any) {
      showToast(err.message || t('chat.errDelete'), 'error')
    }
  }

  const send = async (text: string) => {
    const message = text.trim()
    if (!message || sendingKey !== null) return

    const currentConvId = activeId
    const key = currentConvId ?? '__new__'
    const history = (currentConvId ? turnsByConv[currentConvId] ?? [] : [])
      .filter((t) => !t.pending)
      .map((t) => ({ role: t.role, text: t.text }))

    const turnId = makeTempId()
    const userTurn: ChatTurn = { id: `${turnId}-u`, role: 'user', text: message }
    const pendingTurn: ChatTurn = { id: turnId, role: 'assistant', text: '', pending: true }

    if (currentConvId) {
      setTurnsByConv((prev) => ({
        ...prev,
        [currentConvId]: [...(prev[currentConvId] ?? []), userTurn, pendingTurn],
      }))
    } else {
      setDraftTurns([userTurn, pendingTurn])
    }

    setInput('')
    setSendingKey(key)

    try {
      const res = await sendChat(message, history, null, {
        userId,
        conversationId: currentConvId,
      })
      const convId = res.conversation_id ?? currentConvId
      const savedUserTurn: ChatTurn = { ...userTurn, id: res.user_message_id ?? userTurn.id }
      const botTurn: ChatTurn = {
        id: res.assistant_message_id ?? turnId,
        role: 'assistant',
        text: res.reply,
        actions: res.actions,
        status: res.status,
        sources: res.sources,
        pending: false,
      }
      const nowIso = new Date().toISOString()

      if (currentConvId) {
        setTurnsByConv((prev) => ({
          ...prev,
          [currentConvId]: (prev[currentConvId] ?? []).map((t) =>
            t.id === userTurn.id ? savedUserTurn : t.id === turnId ? botTurn : t
          ),
        }))
        setConversations((prev) => {
          const updated = prev.map((c) =>
            c.id === currentConvId
              ? { ...c, title: res.title ?? c.title, updated_at: nowIso }
              : c
          )
          return updated.sort((a, b) => Date.parse(b.updated_at) - Date.parse(a.updated_at))
        })
      } else if (convId) {
        const newSummary: ConversationSummary = {
          id: convId,
          user_id: userId,
          title: res.title || message.slice(0, 52),
          created_at: nowIso,
          updated_at: nowIso,
        }
        setTurnsByConv((prev) => ({ ...prev, [convId]: [savedUserTurn, botTurn] }))
        setDraftTurns([])
        setConversations((prev) => [newSummary, ...prev.filter((c) => c.id !== convId)])
        if (activeIdRef.current === null) {
          setActiveId(convId)
        }
      }
    } catch (err: any) {
      if (currentConvId) {
        setTurnsByConv((prev) => ({
          ...prev,
          [currentConvId]: (prev[currentConvId] ?? []).filter((t) => t.id !== turnId),
        }))
      } else {
        setDraftTurns([])
      }
      loadList(userId)
      showToast(err.message || t('chat.errAnswer'), 'error')
    } finally {
      setSendingKey(null)
    }
  }

  const onKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault()
      send(input)
    }
  }

  const suggestions = useMemo(
    () => [t('chat.sug1'), t('chat.sug2'), t('chat.sug3'), t('chat.sug4')],
    [lang]
  )

  const filteredConversations = useMemo(() => {
    const q = search.trim().toLowerCase()
    if (!q) return conversations
    return conversations.filter((c) => c.title.toLowerCase().includes(q))
  }, [conversations, search])

  const grouped = useMemo(
    () =>
      groupByDate(filteredConversations, {
        today: t('chat.groupToday'),
        yesterday: t('chat.groupYesterday'),
        week: t('chat.groupWeek'),
        older: t('chat.groupOlder'),
      }),
    [filteredConversations, lang]
  )

  return (
    <div className={`user-shell ${sidebarOpen ? 'sidebar-open' : 'sidebar-collapsed'}`}>
      {sidebarOpen && (
        <div
          className="sidebar-backdrop"
          onClick={() => setSidebarOpen(false)}
          aria-hidden="true"
        />
      )}

      {/* History Sidebar */}
      <aside className="chat-sidebar" aria-label={t('chat.openSidebar')}>
        <div className="sidebar-brand">
          <button type="button" className="sidebar-brand-link" onClick={startNewChat} title={t('chat.startNew')}>
            <img className="brand-logo" src="/certabot-mark.png" alt="" width={30} height={30} />
            <span className="sidebar-brand-name">{t('nav.brand')}</span>
          </button>
          <button
            className="icon-btn"
            onClick={() => setSidebarOpen(false)}
            title={t('chat.collapseSidebar')}
            aria-label={t('chat.collapseSidebar')}
          >
            <PanelLeftClose size={17} />
          </button>
        </div>
        <div className="sidebar-top">
          <button className="btn-new-chat" onClick={startNewChat} title={t('chat.startNew')}>
            <Plus size={16} />
            <span>{t('chat.newChat')}</span>
          </button>
        </div>

        {conversations.length > 3 && (
          <div className="sidebar-search">
            <Search size={14} className="sidebar-search-icon" />
            <input
              type="text"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder={t('chat.searchPlaceholder')}
              aria-label={t('chat.searchPlaceholder')}
            />
            {search && (
              <button
                className="sidebar-search-clear"
                onClick={() => setSearch('')}
                aria-label={t('chat.clearSearch')}
              >
                <X size={13} />
              </button>
            )}
          </div>
        )}

        <div className="sidebar-list">
          {loadingList && conversations.length === 0 ? (
            <div className="sidebar-empty">{t('chat.loadingHistory')}</div>
          ) : grouped.length === 0 ? (
            <div className="sidebar-empty">
              {search ? t('chat.noMatching') : t('chat.noHistory')}
            </div>
          ) : (
            grouped.map((group) => (
              <div key={group.key} className="sidebar-group">
                <div className="sidebar-group-label">{group.label}</div>
                {group.items.map((c) => {
                  const isActive = c.id === activeId
                  const isEditing = editingId === c.id
                  const isConvSending = sendingKey === c.id
                  return (
                    <div
                      key={c.id}
                      className={`conv-item ${isActive ? 'active' : ''}`}
                      onClick={() => !isEditing && selectConversation(c.id)}
                      role="button"
                      tabIndex={0}
                      onKeyDown={(e) => {
                        if (!isEditing && (e.key === 'Enter' || e.key === ' ')) {
                          e.preventDefault()
                          selectConversation(c.id)
                        }
                      }}
                    >
                      <MessageSquare size={14} className="conv-icon" />
                      {isEditing ? (
                        <input
                          className="conv-rename-input"
                          value={editTitle}
                          autoFocus
                          onClick={(e) => e.stopPropagation()}
                          onChange={(e) => setEditTitle(e.target.value)}
                          onBlur={() => commitRename(c.id)}
                          onKeyDown={(e) => {
                            if (e.key === 'Enter') commitRename(c.id)
                            if (e.key === 'Escape') setEditingId(null)
                          }}
                        />
                      ) : (
                        <span className="conv-title" title={c.title}>
                          {c.title}
                        </span>
                      )}

                      {isConvSending ? (
                        <RefreshCw size={12} className="spinner conv-spinner" />
                      ) : isEditing ? (
                        <button
                          className="conv-action-btn"
                          onMouseDown={(e) => e.preventDefault()}
                          onClick={(e) => {
                            e.stopPropagation()
                            commitRename(c.id)
                          }}
                          title={t('chat.saveTitle')}
                          aria-label={t('chat.saveTitle')}
                        >
                          <Check size={13} />
                        </button>
                      ) : (
                        <div className="conv-actions">
                          <button
                            className="conv-action-btn"
                            onClick={(e) => beginRename(c, e)}
                            title={t('chat.rename')}
                            aria-label={`${t('chat.rename')} ${c.title}`}
                          >
                            <Pencil size={13} />
                          </button>
                          <button
                            className="conv-action-btn conv-action-danger"
                            onClick={(e) => deleteConversation(c.id, e)}
                            title={t('chat.delete')}
                            aria-label={`${t('chat.delete')} ${c.title}`}
                          >
                            <Trash2 size={13} />
                          </button>
                        </div>
                      )}
                    </div>
                  )
                })}
              </div>
            ))
          )}
        </div>

        <div className="sidebar-footer">
          <div className="sidebar-user">
            <User size={14} className="sidebar-user-icon" />
            {authUser ? (
              <span className="sidebar-auth-label" title={`${authUser.username} (${authUser.role})`}>
                {authUser.username}
                <span className="role-chip">
                  {authUser.role === 'ADMIN' ? t('role.ADMIN') : t('role.USER')}
                </span>
              </span>
            ) : editingUser ? (
              <input
                className="sidebar-user-input"
                value={userDraft}
                autoFocus
                onChange={(e) => setUserDraft(e.target.value)}
                onBlur={commitUserId}
                onKeyDown={(e) => {
                  if (e.key === 'Enter') commitUserId()
                  if (e.key === 'Escape') {
                    setUserDraft(guestUserId)
                    setEditingUser(false)
                  }
                }}
                aria-label="User ID"
              />
            ) : (
              <button
                className="sidebar-user-btn"
                onClick={() => {
                  setUserDraft(guestUserId)
                  setEditingUser(true)
                }}
                title={t('chat.switchGuest')}
              >
                <span>{guestUserId}</span>
              </button>
            )}
          </div>
          <div className="sidebar-footer-actions">
            {(!authUser || authUser.role === 'ADMIN') && (
              <Link to="/admin" className="icon-btn" title={t('chat.openAdmin')} aria-label={t('chat.openAdmin')}>
                <Shield size={15} />
              </Link>
            )}
            {authUser ? (
              <button
                className="icon-btn icon-btn-danger"
                onClick={handleLogout}
                title={t('nav.signOut')}
                aria-label={t('nav.signOut')}
              >
                <LogOut size={15} />
              </button>
            ) : (
              <Link to="/login" className="icon-btn" title={t('chat.signIn')} aria-label={t('chat.signIn')}>
                <LogIn size={15} />
              </Link>
            )}
            <button
              className="icon-btn"
              onClick={toggleTheme}
              title={t('chat.themeCycle', { mode: themeLabel })}
              aria-label={t('chat.themeCycle', { mode: themeLabel })}
            >
              {theme === 'dark' ? <Moon size={15} /> : theme === 'light' ? <Sun size={15} /> : <Monitor size={15} />}
            </button>
          </div>
        </div>
      </aside>

      {/* Main Chat Frame */}
      <section className="chat-main" aria-label={t('chat.assistant')}>
        <div className="chat-topbar">
          <div className="chat-topbar-left">
            {!sidebarOpen && (
              <>
                <button
                  className="icon-btn"
                  onClick={() => setSidebarOpen(true)}
                  title={t('chat.openSidebar')}
                  aria-label={t('chat.openSidebar')}
                >
                  <PanelLeftOpen size={18} />
                </button>
                <button
                  className="icon-btn"
                  onClick={startNewChat}
                  title={t('chat.newChat')}
                  aria-label={t('chat.newChat')}
                >
                  <Plus size={18} />
                </button>
              </>
            )}
            <span className="chat-topbar-title">
              {activeConversation ? activeConversation.title : ' New Chat'}
            </span>
          </div>
          <div className="lang-toggle-group" role="group" aria-label={t('nav.language')}>
            <button
              type="button"
              className={`lang-pill ${lang === 'en' ? 'active' : ''}`}
              onClick={() => setLang('en')}
              aria-pressed={lang === 'en'}
            >
              EN
            </button>
            <button
              type="button"
              className={`lang-pill ${lang === 'vi' ? 'active' : ''}`}
              onClick={() => setLang('vi')}
              aria-pressed={lang === 'vi'}
            >
              VI
            </button>
          </div>
        </div>

        <div className="chat-frame">
          <div className="chat-scroll">
            {loadingConv ? (
              <div className="chat-empty">
                <RefreshCw size={20} className="spinner" />
                <p style={{ marginTop: '0.75rem' }}>{t('chat.loadingConv')}</p>
              </div>
            ) : turns.length === 0 ? (
              <div className="chat-empty">
                <div className="chat-empty-icon">
                  <Sparkles size={22} />
                </div>
                <h2>{t('chat.emptyTitle')}</h2>
                <p>{t('chat.emptySub')}</p>
                <div className="suggestions">
                  {suggestions.map((s) => (
                    <button key={s} className="suggestion" onClick={() => send(s)}>
                      {s}
                    </button>
                  ))}
                </div>
              </div>
            ) : (
              <div className="chat-thread">
                {turns.map((turn) =>
                  turn.role === 'user' ? (
                    <div key={turn.id} className="msg msg-user">
                      <div className="bubble">{turn.text}</div>
                    </div>
                  ) : (
                    <div key={turn.id} className={`msg msg-bot${turn.status === 'error' ? ' msg-bot-error' : ''}`}>
                      <div className="avatar">
                        <Bot size={16} />
                      </div>
                      <div className="bubble">
                        {turn.pending ? (
                          <div className="typing">
                            <span />
                            <span />
                            <span />
                            <em>{t('chat.thinking')}</em>
                          </div>
                        ) : (
                          <>
                            <Reply text={turn.text} />
                            {turn.sources && turn.sources.length > 0 && (
                              <div className="chat-sources">
                                {turn.sources.map((src) => (
                                  <span key={src} className="tag-pill">
                                    {src}
                                  </span>
                                ))}
                              </div>
                            )}
                            <Actions actions={turn.actions ?? []} />
                          </>
                        )}
                      </div>
                    </div>
                  )
                )}
                <div ref={bottomRef} />
              </div>
            )}
          </div>

          <div className="composer-area">
            <form
              className="composer"
              onSubmit={(e) => {
                e.preventDefault()
                send(input)
              }}
            >
              <textarea
                ref={inputRef}
                rows={1}
                value={input}
                onChange={(e) => setInput(e.target.value)}
                onKeyDown={onKeyDown}
                placeholder={t('chat.placeholder')}
                aria-label={t('chat.placeholder')}
              />
              <button
                type="submit"
                className="send"
                disabled={!input.trim() || isSending || sendingKey !== null}
                aria-label={t('chat.send')}
              >
                {isSending ? <RefreshCw size={16} className="spinner" /> : <ArrowUp size={16} />}
              </button>
            </form>
            <p className="composer-hint">{t('chat.hint')}</p>
          </div>
        </div>
      </section>
    </div>
  )
}
