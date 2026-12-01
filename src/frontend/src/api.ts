import { ApprovalPayload, ChatAction, DocumentRecord, HeldOutResponse, LogEntry, MapRequest } from './types'

let apiBaseUrl = '' // Empty uses Vite proxy directly, or custom e.g. http://localhost:8000
const logListeners: Array<(entry: LogEntry) => void> = []

export function setApiBaseUrl(url: string) {
  apiBaseUrl = url.trim().replace(/\/$/, '')
}

export function getApiBaseUrl(): string {
  return apiBaseUrl
}

export function addLogListener(listener: (entry: LogEntry) => void) {
  logListeners.push(listener)
  return () => {
    const idx = logListeners.indexOf(listener)
    if (idx >= 0) logListeners.splice(idx, 1)
  }
}

function broadcastLog(entry: LogEntry) {
  logListeners.forEach((l) => {
    try {
      l(entry)
    } catch (e) {
      console.error('Error in log listener', e)
    }
  })
}

async function request<T>(
  method: string,
  path: string,
  options: {
    body?: BodyInit | null
    json?: unknown
    headers?: Record<string, string>
  } = {}
): Promise<T> {
  const fullUrl = `${apiBaseUrl}${path}`
  const start = performance.now()
  const logId = Math.random().toString(36).substring(2, 9)

  const headers: Record<string, string> = { ...(options.headers || {}) }
  let body = options.body

  if (options.json !== undefined) {
    headers['Content-Type'] = 'application/json'
    body = JSON.stringify(options.json)
  }

  const reqLog: LogEntry = {
    id: logId,
    timestamp: new Date().toLocaleTimeString(),
    method,
    url: fullUrl,
    requestBody: options.json ?? (body instanceof FormData ? '[FormData]' : undefined),
  }

  try {
    const response = await fetch(fullUrl, {
      method,
      headers,
      body,
    })

    const durationMs = Math.round(performance.now() - start)
    const isJson = response.headers.get('content-type')?.includes('application/json')
    let responseData: any = null

    if (response.status === 204) {
      responseData = null
    } else if (isJson) {
      responseData = await response.json()
    } else {
      responseData = await response.text()
    }

    reqLog.status = response.status
    reqLog.durationMs = durationMs
    reqLog.responseBody = responseData

    if (!response.ok) {
      const errorMsg =
        responseData && typeof responseData === 'object' && responseData.detail
          ? responseData.detail
          : `HTTP ${response.status} ${response.statusText}`
      reqLog.error = errorMsg
      broadcastLog(reqLog)
      throw new Error(errorMsg)
    }

    broadcastLog(reqLog)
    return responseData as T
  } catch (err: any) {
    if (!reqLog.status) {
      reqLog.durationMs = Math.round(performance.now() - start)
      reqLog.error = err.message || 'Network error'
      broadcastLog(reqLog)
    }
    throw err
  }
}

// 1. Documents
export async function getDocuments(): Promise<DocumentRecord[]> {
  return request<DocumentRecord[]>('GET', '/documents')
}

export async function uploadDocument(file: File): Promise<{ id: string; state: string }> {
  const formData = new FormData()
  formData.append('file', file, file.name)
  return request<{ id: string; state: string }>('POST', '/documents', {
    body: formData,
  })
}

export type BatchUploadResult =
  | { filename: string; id: string; state: string; error?: undefined }
  | { filename: string; error: string }

export async function uploadDocuments(files: File[]): Promise<BatchUploadResult[]> {
  const formData = new FormData()
  files.forEach((file) => formData.append('files', file, file.name))
  return request<BatchUploadResult[]>('POST', '/documents/batch', {
    body: formData,
  })
}

export async function uploadDocumentText(filename: string, text: string): Promise<{ id: string; state: string }> {
  const file = new File([text], filename, { type: 'text/plain' })
  return uploadDocument(file)
}

export async function uploadNewVersion(
  documentId: string,
  file: File
): Promise<{ id: string; state: string; queued: boolean }> {
  const formData = new FormData()
  formData.append('file', file, file.name)
  return request<{ id: string; state: string; queued: boolean }>('PUT', `/documents/${documentId}`, {
    body: formData,
  })
}

export async function deleteDocument(documentId: string): Promise<void> {
  return request<void>('DELETE', `/documents/${documentId}`)
}

// 2. Review
export async function getHeldOut(after?: string, limit = 50): Promise<HeldOutResponse> {
  const params = new URLSearchParams()
  if (after) params.set('after', after)
  if (limit) params.set('limit', limit.toString())
  const qs = params.toString() ? `?${params.toString()}` : ''
  return request<HeldOutResponse>('GET', `/review/held-out${qs}`)
}

export async function approveHeldOut(
  draftId: string,
  payload: ApprovalPayload
): Promise<{ draft_id: string; state: string }> {
  return request<{ draft_id: string; state: string }>('POST', `/review/${draftId}/approve`, {
    json: payload,
  })
}

export async function autoApproveAll(): Promise<{ approved_count: number; draft_ids: string[] }> {
  return request<{ approved_count: number; draft_ids: string[] }>('POST', '/review/auto-approve-all')
}

export async function discardHeldOut(
  draftId: string,
  reviewer: string
): Promise<{ draft_id: string; state: string }> {
  return request<{ draft_id: string; state: string }>('POST', `/review/${draftId}/discard`, {
    json: { reviewer },
  })
}

// 3. Mapping
export async function submitMap(text: string): Promise<{ id: string; state: string }> {
  return request<{ id: string; state: string }>('POST', '/map', {
    json: { text },
  })
}

export async function getMapStatus(requestId: string): Promise<MapRequest> {
  return request<MapRequest>('GET', `/map/${requestId}`)
}

// 3b. Assistant chat: one turn of the assistant agent, with the tool calls it made.
// The server builds `reply` from the agent's structured result; `sources` are the nodes it cites.
export interface ChatReply {
  reply: string
  status: string
  sources: string[]
  actions: ChatAction[]
}

export async function sendChat(
  message: string,
  history: Array<{ role: string; text: string }>,
  file?: File | null
): Promise<ChatReply> {
  const form = new FormData()
  form.append('message', message)
  form.append('history', JSON.stringify(history))
  if (file) form.append('file', file, file.name)
  return request<ChatReply>('POST', '/chat', { body: form })
}

export async function pingBackend(): Promise<boolean> {
  try {
    const res = await fetch(`${apiBaseUrl}/review/held-out?limit=1`)
    return res.status === 200 || res.status === 404
  } catch {
    return false
  }
}

// 4. Knowledge Graph
export interface NodeTrace {
  decision: string
  decision_by: string
  draft_id?: string
  attempts_count: number
  precision?: number
  recall?: number
  evidence_span?: string
  critique?: string
  history?: Array<{
    attempt: number
    p?: number
    r?: number
    critique?: string
    span?: string
  }>
}

export interface GraphNode {
  id: string
  name: string
  type: string
  state: string
  is_draft?: boolean
  // detail fields: the graph list omits them (detail=false); getNodeDetail fills them on demand
  verification?: string
  merged_into?: string | null
  aliases?: string[]
  keywords?: string[]
  invariants?: string[]
  facts?: string[]
  trace?: NodeTrace
}

export interface GraphRelation {
  id: string
  source: string
  source_name: string
  type: string
  target: string
  target_name: string
  state: string
}

export interface GraphStats {
  active_nodes: number
  retired_nodes: number
  active_relations: number
  total_drafts: number
  accepted_drafts?: number
  held_out_drafts: number
  edge_drafts?: number
}

// How many nodes the canvas draws at once. The graph itself has no limit: the view loads up to this many
// lightweight rows, page by page, and reaches the rest through search and neighborhoods.
export const GRAPH_RENDER_BUDGET = 5000
const PAGE = 2000

async function pages<T>(path: string, key: 'nodes' | 'relations', budget: number): Promise<{ items: T[]; total: number }> {
  const items: T[] = []
  let after: string | null = null
  let total = 0
  do {
    const sep = path.includes('?') ? '&' : '?'
    const page: Record<string, unknown> = await request('GET',
      `${path}${sep}limit=${Math.min(PAGE, budget - items.length)}${after ? `&after=${after}` : ''}`)
    items.push(...((page[key] as T[]) || []))
    total = (page.total as number) ?? items.length
    after = (page.next_cursor as string | null) ?? null
  } while (after && items.length < budget)
  return { items, total }
}

export async function getGraphNodes(state = 'Active', budget = GRAPH_RENDER_BUDGET): Promise<{ nodes: GraphNode[]; total: number }> {
  const { items, total } = await pages<GraphNode>(`/graph/nodes?state=${state}&detail=false`, 'nodes', budget)
  return { nodes: items, total }
}

export async function getGraphRelations(budget = GRAPH_RENDER_BUDGET * 3): Promise<{ relations: GraphRelation[]; total: number }> {
  const { items, total } = await pages<GraphRelation>('/graph/relations', 'relations', budget)
  return { relations: items, total }
}

export async function getNodeDetail(id: string): Promise<GraphNode> {
  return request<GraphNode>('GET', `/graph/nodes/${id}`)
}

export async function searchGraphNodes(q: string): Promise<{ nodes: GraphNode[] }> {
  return request<{ nodes: GraphNode[] }>('GET', `/graph/nodes/search?q=${encodeURIComponent(q)}`)
}

export async function getNodeNeighbors(id: string, depth = 1):
  Promise<{ nodes: GraphNode[]; relations: GraphRelation[]; truncated: boolean }> {
  return request('GET', `/graph/nodes/${id}/neighbors?depth=${depth}`)
}

export async function getGraphStats(): Promise<GraphStats> {
  return request<GraphStats>('GET', '/graph/stats')
}
