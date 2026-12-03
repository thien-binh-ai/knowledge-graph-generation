export interface DocumentRecord {
  id: string
  filename: string
  state: string
  version?: number
  built_version?: number | null
  parsed?: boolean
  passage_count?: number
  drafts_total?: number
  drafts_done?: number
  drafts_held_out?: number
  queued?: boolean
  timestamp?: string
}

export interface CandidateNode {
  name: string
  type: string
  facts: Array<{ text: string; provenance?: string[] } | string>
  keywords: string[]
  invariants: string[]
  [key: string]: unknown
}

export interface HeldOutItem {
  draft_id: string
  batch_id: string
  document_id: string
  candidate: CandidateNode
  critiques: Array<{ kind: string; detail: string } | null> // one per attempt; null = that attempt passed
}

export interface HeldOutResponse {
  items: HeldOutItem[]
  next: string | null
}

export interface ApprovalPayload {
  reviewer: string
  edits?: {
    name?: string
    type?: string
    facts?: Array<{ text: string; provenance?: string[] } | string>
    keywords?: string[]
    invariants?: string[]
  } | null
}

export interface MapCandidate {
  id?: string
  node_id?: string
  name: string
  type?: string
  score?: number
  scores?: {
    facts?: number
    keywords?: number
    semantics?: number
    invariants?: number
  }
  facts?: string[]
  keywords?: string[]
  invariants?: string[]
  verification?: string
  cosine?: number
  [key: string]: unknown
}

export interface MapSignals {
  keywords?: string[]
  invariants?: string[]
  facts?: string[]
}

export interface MapRequest {
  id: string
  state: 'Received' | 'InProgress' | 'Mapped' | 'NoMatch' | 'Resolved' | 'Failed' | string
  input: string
  signals?: MapSignals | null
  candidates: MapCandidate[] | null
}

export interface LogEntry {
  id: string
  timestamp: string
  method: string
  url: string
  status?: number
  durationMs?: number
  requestBody?: unknown
  responseBody?: unknown
  error?: string
}

export interface ChatAction {
  step: number
  tool: string
  args: Record<string, unknown>
  result?: unknown
  error?: string
  ms: number
}

export interface ChatTurn {
  id: string
  role: 'user' | 'assistant'
  text: string
  file?: string
  actions?: ChatAction[]
  status?: string // answered | not_found | action | needs_info | error
  sources?: string[] // node names the answer cites
  pending?: boolean
}

export interface ConversationSummary {
  id: string
  user_id: string
  title: string
  created_at: string
  updated_at: string
}

export interface Conversation extends ConversationSummary {
  turns: ChatTurn[]
}

export type AuthRole = 'ADMIN' | 'USER'

export interface AuthUser {
  id: string
  username: string
  role: AuthRole
}

export interface PromptRecord {
  id: string
  text: string
  created_at: string
  conversation_id: string
  conversation_title: string
  user_id: string
  username: string | null
  reply_text: string | null
  reply_status: string | null
}

export interface PromptUser {
  user_id: string
  username: string | null
  prompts: number
}

export interface PromptPage {
  total: number
  prompts: PromptRecord[]
  users: PromptUser[]
}

export interface PromptFilter {
  q?: string
  userId?: string
  dateFrom?: string
  dateTo?: string
}
