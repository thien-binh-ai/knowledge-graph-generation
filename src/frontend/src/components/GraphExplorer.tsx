import React, { useEffect, useRef, useState } from 'react'
import {
  Compass,
  Disc,
  GitFork,
  Layers,
  LayoutGrid,
  ListTree,
  Lock,
  Minimize2,
  Network,
  RefreshCw,
  RotateCcw,
  Search,
  ShieldCheck,
  Sparkles,
  Unlock,
  X,
  ZoomIn,
  ZoomOut,
} from 'lucide-react'
import {
  getGraphNodes, getGraphRelations, getGraphStats, getNodeDetail, getNodeNeighbors, searchGraphNodes,
  GraphNode, GraphRelation, GraphStats,
} from '../api'

interface GraphExplorerProps {
  showToast: (msg: string, type?: 'success' | 'error' | 'info') => void
}

export type GraphLayoutMode = 'hierarchical' | 'islands' | 'radial'

type NodeKind = 'entity'

interface SimNode {
  id: string
  kind: NodeKind
  name: string
  type: string
  x: number
  y: number
  vx: number
  vy: number
  radius: number
  color: string
  entityData?: GraphNode
  isolated?: boolean // no relation to any shown node: laid out in the separate zone below the graph
}

interface IsolatedZone {
  x: number
  y: number
  w: number
  h: number
  count: number
}

interface SimLink {
  id: string
  source: SimNode
  target: SimNode
  label: string
  relationData?: GraphRelation
}

const TYPE_COLORS: Record<string, string> = {
  organization: '#3b82f6', // blue
  regulation: '#8b5cf6', // purple
  fund: '#10b981', // emerald green
  committee: '#f59e0b', // amber
  role: '#ec4899', // pink
  department: '#06b6d4', // cyan
  eligibility_criteria: '#ef4444', // red
  scholarship_level: '#eab308', // gold
  procedure: '#14b8a6', // teal
  scholarship: '#6366f1', // indigo
  limit: '#f97316', // orange
  relation: '#f59e0b', // relation node color
  Entity: '#64748b', // slate
}

function getNodeColor(type: string): string {
  const t = type.toLowerCase()
  for (const [key, val] of Object.entries(TYPE_COLORS)) {
    if (t.includes(key)) return val
  }
  return '#3b82f6'
}

function getNodeTier(type: string, name: string): number {
  const t = type.toLowerCase()
  const n = name.toLowerCase()
  if (t === 'organization' || n.includes('trường') || n.includes('ban giám hiệu')) return 0
  if (t === 'regulation' || n.includes('quy định') || n.includes('quyết định') || n.includes('văn bản')) return 1
  if (t === 'committee' || t === 'department' || t === 'fund' || n.includes('hội đồng') || n.includes('phòng') || n.includes('quỹ')) return 2
  if (t === 'scholarship' || n.includes('học bổng')) return 3
  if (t === 'scholarship_level' || t === 'limit' || t === 'eligibility_criteria' || t === 'procedure' || n.includes('loại') || n.includes('tiêu chí') || n.includes('học kỳ')) return 4
  return 3
}

const CLOUD_STRETCH = 1.6

// Offsets from the cloud's centre: walk a golden-angle spiral outwards and take each spot that is clear of the
// ones already taken (further apart sideways than up and down, because labels are wide)
// Community per node by modularity local moving (first phase of Louvain), same as kg/graph/domain/communities.py:
// each node joins the neighbouring community that raises modularity most, until no move helps.
function detectCommunities(nodes: SimNode[], adj: Map<string, SimNode[]>, rounds = 30): Map<string, string> {
  const degree = new Map(nodes.map((n) => [n.id, adj.get(n.id)!.length]))
  const twoM = [...degree.values()].reduce((a, b) => a + b, 0)
  const label = new Map(nodes.map((n) => [n.id, n.id]))
  const total = new Map(degree)
  const order = nodes.map((n) => n.id).sort()
  for (let r = 0; r < (twoM ? rounds : 0); r++) {
    let changed = false
    for (const n of order) {
      const nb = adj.get(n)!
      if (!nb.length) continue
      const own = label.get(n)!
      const d = degree.get(n)!
      total.set(own, total.get(own)! - d)
      const links = new Map<string, number>()
      nb.forEach((m) => links.set(label.get(m.id)!, (links.get(label.get(m.id)!) ?? 0) + 1))
      const gain = (c: string) => (links.get(c) ?? 0) - ((total.get(c) ?? 0) * d) / twoM
      let best = own
      let bestGain = gain(own)
      for (const c of [...links.keys()].sort()) {
        if (gain(c) > bestGain + 1e-12) { best = c; bestGain = gain(c) }
      }
      label.set(n, best)
      total.set(best, (total.get(best) ?? 0) + d)
      if (best !== own) changed = true
    }
    if (!changed) break
  }
  return label
}

// Force layout run to rest before drawing, like a classic graph drawing: links pull their ends together (more
// strongly inside a community), every pair pushes apart, and each node is drawn to its community's centre, so
// communities sit side by side as compact islands with short bridges between them.
// shortcut: repulsion is all pairs, O(n²) per step; fine for the few hundred loaded nodes, use a grid past ~2000.
// Drawn size of nodes, edges and labels (world units) at a zoom: past 100% they shrink by 1/√zoom, so on screen
// they grow only by √zoom while the gaps grow by zoom, and a dense island opens up as you zoom in.
const sizeAt = (scale: number) => (scale > 1 ? 1 / Math.sqrt(scale) : 1)

// Semantic zoom in the islands layout: below BUBBLE_ZOOM a community is one bubble, above NODE_ZOOM its nodes show,
// crossfading between; relation labels show from LABEL_ZOOM (always on the hovered or selected node's edges).
const BUBBLE_ZOOM = 0.3
const NODE_ZOOM = 0.6
const LABEL_ZOOM = 0.8
const detailAt = (scale: number) => Math.min(Math.max((scale - BUBBLE_ZOOM) / (NODE_ZOOM - BUBBLE_ZOOM), 0), 1)

const BUBBLE_MARGIN = 60 // bubble radius beyond its farthest node, room for that node's label

// Circles (communities) placed without overlap: linked ones are pulled together (more links, stronger pull), all
// are pulled to the centre, and any two closer than their radii plus a gap are pushed apart. Largest in the middle.
function packCircles(circles: { x: number; y: number; r: number }[], bridges: Map<string, number>) {
  const gap = 40
  const spots = cloudSpots(circles.length)
  const avg = circles.reduce((s, c) => s + c.r, 0) / Math.max(circles.length, 1)
  circles.forEach((c, i) => { c.x = (spots[i].x * avg) / 50; c.y = (spots[i].y * avg) / 50 })
  const separate = () => {
    let moved = false
    for (let i = 0; i < circles.length; i++) {
      for (let j = i + 1; j < circles.length; j++) {
        const a = circles[i]
        const b = circles[j]
        const dx = b.x - a.x || (j - i) * 0.01
        const dy = b.y - a.y
        const d = Math.hypot(dx, dy)
        const min = a.r + b.r + gap
        if (d >= min) continue
        const push = (min - d) / d / 2
        a.x -= dx * push
        a.y -= dy * push
        b.x += dx * push
        b.y += dy * push
        moved = true
      }
    }
    return moved
  }
  for (let step = 0; step < 300; step++) {
    bridges.forEach((w, key) => {
      const [a, b] = key.split(',').map((v) => circles[Number(v)])
      const dx = b.x - a.x
      const dy = b.y - a.y
      const d = Math.hypot(dx, dy) || 1
      const pull = (Math.max(d - (a.r + b.r + gap), 0) * Math.min(0.02 * w, 0.2)) / d / 2
      a.x += dx * pull
      a.y += dy * pull
      b.x -= dx * pull
      b.y -= dy * pull
    })
    circles.forEach((c) => { c.x *= 0.98; c.y *= 0.98 })
    separate()
  }
  for (let round = 0; round < 200 && separate(); round++);
}

type Bubble = { x: number; y: number; r: number; count: number; title: string }

function settleIslands(nodes: SimNode[], links: SimLink[], group: Map<string, number>) {
  const degree = new Map<SimNode, number>()
  links.forEach((l) => {
    degree.set(l.source, (degree.get(l.source) ?? 0) + 1)
    degree.set(l.target, (degree.get(l.target) ?? 0) + 1)
  })
  const steps = nodes.length > 800 ? 80 : 250
  for (let step = 0; step < steps; step++) {
    const temp = 40 * (1 - step / steps) + 1 // max move per step, cooling down so the layout settles
    const fx = new Map(nodes.map((n) => [n, 0]))
    const fy = new Map(nodes.map((n) => [n, 0]))
    for (let i = 0; i < nodes.length; i++) {
      for (let j = i + 1; j < nodes.length; j++) {
        const a = nodes[i]
        const b = nodes[j]
        const dx = b.x - a.x || 0.1
        const dy = b.y - a.y
        const d2 = Math.max(dx * dx + dy * dy, 400)
        const d = Math.sqrt(d2)
        const f = 40000 / d2
        fx.set(a, fx.get(a)! - (dx / d) * f)
        fy.set(a, fy.get(a)! - (dy / d) * f)
        fx.set(b, fx.get(b)! + (dx / d) * f)
        fy.set(b, fy.get(b)! + (dy / d) * f)
      }
    }
    for (const l of links) {
      const a = l.source
      const b = l.target
      if (a === b || !fx.has(a) || !fx.has(b)) continue
      const same = group.get(a.id) === group.get(b.id)
      const dx = b.x - a.x
      const dy = b.y - a.y
      const d = Math.hypot(dx, dy) || 1
      // a hub's links are longer, so its many neighbours have room around it
      const rest = (same ? 150 : 240) + 22 * Math.sqrt(Math.max(degree.get(a) ?? 1, degree.get(b) ?? 1))
      const f = (d - rest) * (same ? 0.06 : 0.02)
      fx.set(a, fx.get(a)! + (dx / d) * f)
      fy.set(a, fy.get(a)! + (dy / d) * f)
      fx.set(b, fx.get(b)! - (dx / d) * f)
      fy.set(b, fy.get(b)! - (dy / d) * f)
    }
    const centre = new Map<number, { x: number; y: number; k: number }>()
    nodes.forEach((n) => {
      const c = centre.get(group.get(n.id)!) ?? { x: 0, y: 0, k: 0 }
      centre.set(group.get(n.id)!, { x: c.x + n.x, y: c.y + n.y, k: c.k + 1 })
    })
    nodes.forEach((n) => {
      const c = centre.get(group.get(n.id)!)!
      let mx = fx.get(n)! + (c.x / c.k - n.x) * 0.01
      let my = fy.get(n)! + (c.y / c.k - n.y) * 0.01
      const m = Math.hypot(mx, my)
      if (m > temp) {
        mx = (mx / m) * temp
        my = (my / m) * temp
      }
      n.x += mx
      n.y += my
    })
  }
  // Last, no two nodes closer than a node with its label (an ellipse ~170 wide, 90 tall): push overlapping pairs apart
  for (let round = 0; round < 60; round++) {
    let moved = false
    for (let i = 0; i < nodes.length; i++) {
      for (let j = i + 1; j < nodes.length; j++) {
        const a = nodes[i]
        const b = nodes[j]
        const dx = b.x - a.x || (j - i) * 0.01
        const dy = b.y - a.y
        const q = Math.hypot(dx / 170, dy / 90)
        if (q >= 1) continue
        const push = (1 / Math.max(q, 0.05) - 1) / 2
        a.x -= dx * push
        a.y -= dy * push
        b.x += dx * push
        b.y += dy * push
        moved = true
      }
    }
    if (!moved) break
  }
}

function cloudSpots(count: number, sx = 145, sy = 90): { x: number; y: number }[] {
  const spots: { x: number; y: number }[] = []
  for (let k = 0; spots.length < count; k++) {
    const r = 20 * Math.sqrt(k)
    const x = r * Math.cos(k * 2.39996) * CLOUD_STRETCH
    const y = r * Math.sin(k * 2.39996)
    if (spots.every((p) => Math.hypot((p.x - x) / sx, (p.y - y) / sy) >= 1)) spots.push({ x, y })
  }
  return spots
}

const TIER_META = [
  { tier: 0, title: 'TẦNG 1: CƠ QUAN / BAN GIÁM HIỆU', y: 85, color: '#3b82f6' },
  { tier: 1, title: 'TẦNG 2: VĂN BẢN & QUY ĐỊNH PHÁP LÝ', y: 220, color: '#8b5cf6' },
  { tier: 2, title: 'TẦNG 3: HỘI ĐỒNG, PHÒNG BAN & QUỸ HỌC BỔNG', y: 360, color: '#10b981' },
  { tier: 3, title: 'TẦNG 4: CHƯƠNG TRÌNH HỌC BỔNG CHÍNH', y: 500, color: '#6366f1' },
  { tier: 4, title: 'TẦNG 5: MỨC HỌC BỔNG, ĐIỀU KIỆN & TIÊU CHÍ', y: 640, color: '#eab308' },
]

export const GraphExplorer: React.FC<GraphExplorerProps> = ({ showToast }) => {
  const [nodes, setNodes] = useState<GraphNode[]>([])
  const [relations, setRelations] = useState<GraphRelation[]>([])
  const [stats, setStats] = useState<GraphStats | null>(null)
  const [loading, setLoading] = useState(false)
  const [selectedSimNode, setSelectedSimNode] = useState<SimNode | null>(null)
  const [hoveredSimNode, setHoveredSimNode] = useState<SimNode | null>(null)
  const [tooltipPos, setTooltipPos] = useState<{ x: number; y: number } | null>(null)
  const [searchTerm, setSearchTerm] = useState('')
  const [viewMode, setViewMode] = useState<'visual' | 'cards' | 'triples'>('visual')
  const [autoRefresh, setAutoRefresh] = useState(true)
  const [layoutMode, setLayoutMode] = useState<GraphLayoutMode>('hierarchical')
  const [freezeMotion, setFreezeMotion] = useState(true)
  // Drafts are not in the graph yet; off by default so two drafts of one concept never look like duplicate nodes
  const [showDrafts, setShowDrafts] = useState(false)
  const showDraftsRef = useRef(showDrafts)

  // Canvas / Simulation Refs
  const canvasRef = useRef<HTMLCanvasElement | null>(null)
  const simNodesRef = useRef<SimNode[]>([])
  const simLinksRef = useRef<SimLink[]>([])
  const simAnimRef = useRef<number | null>(null)
  const transformRef = useRef({ x: 0, y: 0, scale: 1 })
  const isDraggingCanvasRef = useRef(false)
  const draggedNodeRef = useRef<SimNode | null>(null)
  const dragStartPosRef = useRef({ x: 0, y: 0 })
  const hoveredNodeRef = useRef<SimNode | null>(null)
  const isolatedZoneRef = useRef<IsolatedZone | null>(null)
  const communityRef = useRef<Map<string, number> | null>(null) // node id → community, islands layout only
  const bubblesRef = useRef<Bubble[]>([]) // as last drawn, for clicks
  // The list endpoints return lightweight nodes; full detail (facts, trace, ...) is fetched per node on demand
  const detailRef = useRef<Map<string, GraphNode>>(new Map())
  const [, setDetailVersion] = useState(0)
  const withDetail = (n: GraphNode): GraphNode => {
    const d = detailRef.current.get(n.id)
    return d ? { ...d, ...n } : n
  }
  // Nodes and relations pulled in by search / neighborhood beyond the loaded pages; kept across refreshes
  const extraNodesRef = useRef<Map<string, GraphNode>>(new Map())
  const extraRelsRef = useRef<Map<string, GraphRelation>>(new Map())
  const [nodeTotal, setNodeTotal] = useState(0)
  const [relTotal, setRelTotal] = useState(0)
  const [serverHits, setServerHits] = useState<GraphNode[]>([])

  const fetchData = async (isInitial = false) => {
    setLoading(true)
    try {
      const [nodeRes, relRes, statRes] = await Promise.all([
        getGraphNodes('all'),
        getGraphRelations(),
        getGraphStats(),
      ])
      const loaded = new Set((nodeRes.nodes || []).map((n) => n.id))
      const fetchedNodes = [...(nodeRes.nodes || []), ...[...extraNodesRef.current.values()].filter((n) => !loaded.has(n.id))]
        .filter((n) => showDraftsRef.current || !n.is_draft)
      const loadedRels = new Set((relRes.relations || []).map((r) => r.id))
      const fetchedRels = [...(relRes.relations || []), ...[...extraRelsRef.current.values()].filter((r) => !loadedRels.has(r.id))]
      setNodeTotal(nodeRes.total)
      setRelTotal(relRes.total)

      setNodes(fetchedNodes)
      setRelations(fetchedRels)
      setStats(statRes)

      // Only re-calculate layout positions if initial load or node count/set changed
      const currentIds = new Set(simNodesRef.current.map((n) => n.id))
      const fetchedIds = new Set(fetchedNodes.map((n) => n.id))
      const linked = new Set<string>()
      fetchedRels.forEach((r) => {
        if (fetchedIds.has(r.source) && fetchedIds.has(r.target)) {
          linked.add(r.source)
          linked.add(r.target)
        }
      })
      // a node gaining its first relation (or losing its last) moves between the graph and the isolated zone
      const isolationChanged = simNodesRef.current.some((n) => !!n.isolated === linked.has(n.id))
      const hasStructureChanged =
        fetchedNodes.length !== simNodesRef.current.length ||
        fetchedNodes.some((n) => !currentIds.has(n.id)) ||
        isolationChanged

      if (isInitial || simNodesRef.current.length === 0) {
        rebuildSimulation(fetchedNodes, fetchedRels, layoutMode)
      } else if (hasStructureChanged) {
        mergeIntoCanvas(fetchedNodes, fetchedRels)
      } else {
        // Soft update metadata and links without resetting node (x, y) coordinates
        const nodeMap = new Map(simNodesRef.current.map((n) => [n.id, n]))
        fetchedNodes.forEach((n) => {
          const simN = nodeMap.get(n.id)
          if (simN) {
            simN.entityData = withDetail(n)
            simN.name = n.name
            simN.type = n.type
            simN.color = getNodeColor(n.type)
          }
        })
        const newLinks: SimLink[] = []
        fetchedRels.forEach((rel) => {
          const srcNode = nodeMap.get(rel.source)
          const tgtNode = nodeMap.get(rel.target)
          if (srcNode && tgtNode) {
            newLinks.push({
              id: rel.id,
              source: srcNode,
              target: tgtNode,
              label: rel.type,
              relationData: rel,
            })
          }
        })
        simLinksRef.current = newLinks
      }
    } catch (err: any) {
      showToast(err.message || 'Failed to load graph data', 'error')
    } finally {
      setLoading(false)
    }
  }

  // Position nodes according to deterministic orderly layout
  const applyLayoutToNodes = (
    mode: GraphLayoutMode,
    entitySimNodes: SimNode[],
    canvasW: number,
    canvasH: number,
    prevMap: Map<string, SimNode>,
    links: SimLink[]
  ) => {
    const cx = canvasW / 2
    const cy = canvasH / 2
    communityRef.current = null

    if (mode === 'hierarchical') {
      const tierGroups: SimNode[][] = [[], [], [], [], []]
      entitySimNodes.forEach((n) => {
        const tier = getNodeTier(n.type, n.name)
        tierGroups[tier].push(n)
      })

      tierGroups.forEach((group, tierIdx) => {
        group.sort((a, b) => a.name.localeCompare(b.name, 'vi'))
        const count = group.length
        const spacingX = Math.min(220, Math.max(160, (canvasW - 140) / Math.max(count, 1)))
        const startX = cx - ((count - 1) * spacingX) / 2
        const tierY = TIER_META[tierIdx].y

        group.forEach((node, idx) => {
          const prev = prevMap.get(node.id)
          if (prev && (prev.x !== 0 || prev.y !== 0) && draggedNodeRef.current === prev) {
            node.x = prev.x
            node.y = prev.y
          } else {
            node.x = startX + idx * spacingX
            node.y = tierY
          }
          node.vx = 0
          node.vy = 0
        })
      })
    } else if (mode === 'islands') {
      // One island per community (densely linked group), so one big web splits into its natural parts;
      // links between islands stay drawn as bridges. Inside an island the hub sits in the middle.
      const adj = new Map<string, SimNode[]>(entitySimNodes.map((n) => [n.id, []]))
      links.forEach((l) => {
        if (l.source === l.target) return
        adj.get(l.source.id)?.push(l.target)
        adj.get(l.target.id)?.push(l.source)
      })
      const label = detectCommunities(entitySimNodes, adj)
      const groups = new Map<string, SimNode[]>()
      entitySimNodes.forEach((n) => groups.set(label.get(n.id)!, [...(groups.get(label.get(n.id)!) ?? []), n]))
      const comps: SimNode[][] = [...groups.values()].map((members) => {
        const inside = new Set(members.map((m) => m.id))
        const near = (n: SimNode) => adj.get(n.id)!.filter((m) => inside.has(m.id))
        const hub = members.reduce((x, y) => (near(y).length > near(x).length ? y : x))
        const order = [hub]
        const done = new Set([hub.id])
        for (let i = 0; i < order.length; i++) {
          near(order[i]).forEach((m) => { if (!done.has(m.id)) { done.add(m.id); order.push(m) } })
        }
        members.forEach((m) => { if (!done.has(m.id)) order.push(m) })
        return order
      })
      comps.sort((a, b) => b.length - a.length)

      // Each community is laid out on its own, then the communities are packed as circles that never overlap,
      // so a community's nodes stay together and its bubble (zoomed out) covers only them
      const group = new Map<string, number>()
      comps.forEach((order, ci) => order.forEach((n) => group.set(n.id, ci)))
      const circles = comps.map((order, ci) => {
        const spots = cloudSpots(order.length)
        order.forEach((n, i) => {
          n.x = spots[i].x * 0.6
          n.y = spots[i].y * 0.6
          n.vx = 0
          n.vy = 0
        })
        settleIslands(order, links.filter((l) => group.get(l.source.id) === ci && group.get(l.target.id) === ci), group)
        const mx = order.reduce((s, n) => s + n.x, 0) / order.length
        const my = order.reduce((s, n) => s + n.y, 0) / order.length
        order.forEach((n) => { n.x -= mx; n.y -= my })
        return { x: 0, y: 0, r: Math.max(...order.map((n) => Math.hypot(n.x, n.y))) + BUBBLE_MARGIN }
      })
      const bridges = new Map<string, number>()
      links.forEach((l) => {
        const a = group.get(l.source.id)!
        const b = group.get(l.target.id)!
        if (a !== b) bridges.set(a < b ? `${a},${b}` : `${b},${a}`, (bridges.get(a < b ? `${a},${b}` : `${b},${a}`) ?? 0) + 1)
      })
      packCircles(circles, bridges)
      comps.forEach((order, ci) => order.forEach((n) => {
        n.x += cx + circles[ci].x
        n.y += cy + circles[ci].y
      }))
      communityRef.current = group
    } else if (mode === 'radial') {
      const tierRadii = [70, 160, 270, 380, 480]
      const tierGroups: SimNode[][] = [[], [], [], [], []]
      entitySimNodes.forEach((n) => {
        const tier = getNodeTier(n.type, n.name)
        tierGroups[tier].push(n)
      })

      tierGroups.forEach((group, tierIdx) => {
        group.sort((a, b) => a.name.localeCompare(b.name, 'vi'))
        const r = tierRadii[tierIdx]
        const count = group.length
        group.forEach((node, idx) => {
          const angle = (idx / Math.max(count, 1)) * 2 * Math.PI - Math.PI / 2
          node.x = cx + Math.cos(angle) * r
          node.y = cy + Math.sin(angle) * r
          node.vx = 0
          node.vy = 0
        })
      })
    }
  }

  // Cloud of nodes without relations, below the lowest connected node; nodes of one type tend to sit together
  const layoutIsolated = (
    isolated: SimNode[],
    connected: SimNode[],
    canvasW: number
  ) => {
    if (isolated.length === 0) {
      isolatedZoneRef.current = null
      return
    }
    isolated.sort((a, b) => a.type.localeCompare(b.type) || a.name.localeCompare(b.name, 'vi'))
    const spots = cloudSpots(isolated.length, 72, 34) // crowded on purpose: the cloud is a pool to pick from, not a graph
    // the bubble is an ellipse, wider than tall like the spots it holds, with room for the outer labels
    const reach = Math.max(...spots.map((p) => Math.hypot(p.x / CLOUD_STRETCH, p.y)))
    const rx = reach * CLOUD_STRETCH + 90
    const ry = reach + 60
    const lowest = connected.length ? Math.max(...connected.map((n) => n.y)) : 0
    const top = Math.max(lowest + 130, 60)
    isolated.forEach((n, i) => {
      n.x = canvasW / 2 + spots[i].x
      n.y = top + ry + spots[i].y
      n.vx = 0
      n.vy = 0
    })
    isolatedZoneRef.current = { x: canvasW / 2 - rx, y: top, w: rx * 2, h: ry * 2, count: isolated.length }
  }

  // Build entity circular nodes and direct edge relations (label on edge)
  const rebuildSimulation = (
    fetchedNodes: GraphNode[],
    fetchedRels: GraphRelation[],
    currentMode = layoutMode
  ) => {
    const prevMap = new Map(simNodesRef.current.map((n) => [n.id, n]))
    const canvasW = canvasRef.current ? canvasRef.current.width : 1300
    const canvasH = canvasRef.current ? canvasRef.current.height : 740

    // 1. Entity Nodes Only (Zero relation nodes on canvas)
    const entitySimNodes: SimNode[] = fetchedNodes.map((n) => {
      const existing = prevMap.get(n.id)
      return {
        id: n.id,
        kind: 'entity',
        name: n.name,
        type: n.type,
        x: existing?.x || canvasW / 2,
        y: existing?.y || canvasH / 2,
        vx: 0,
        vy: 0,
        radius: 26,
        color: getNodeColor(n.type),
        entityData: withDetail(n),
      }
    })

    const entityMap = new Map(entitySimNodes.map((n) => [n.id, n]))

    // 2. Direct Links connecting Entities with relation name on edge
    const newLinks: SimLink[] = []

    fetchedRels.forEach((rel) => {
      const srcNode = entityMap.get(rel.source)
      const tgtNode = entityMap.get(rel.target)

      if (srcNode && tgtNode) {
        newLinks.push({
          id: rel.id,
          source: srcNode,
          target: tgtNode,
          label: rel.type,
          relationData: rel,
        })
      }
    })

    // 3. Nodes with no relation go to their own zone, so the graph shows only what is connected
    const linkedIds = new Set<string>()
    newLinks.forEach((l) => {
      linkedIds.add(l.source.id)
      linkedIds.add(l.target.id)
    })
    entitySimNodes.forEach((n) => {
      n.isolated = !linkedIds.has(n.id)
    })
    const connected = entitySimNodes.filter((n) => !n.isolated)
    const isolated = entitySimNodes.filter((n) => n.isolated)

    // Apply layout coordinates deterministically
    applyLayoutToNodes(currentMode, connected, canvasW, canvasH, prevMap, newLinks)
    layoutIsolated(isolated, connected, canvasW)

    simNodesRef.current = entitySimNodes
    simLinksRef.current = newLinks
  }

  // Live update while documents build: nodes already on the canvas keep their place; only new nodes, and
  // nodes moving between the graph and the isolated zone, are placed. "Sắp xếp lại" runs the full layout.
  const mergeIntoCanvas = (fetchedNodes: GraphNode[], fetchedRels: GraphRelation[]) => {
    const canvasW = canvasRef.current ? canvasRef.current.width : 1300
    const prev = new Map(simNodesRef.current.map((n) => [n.id, n]))
    const fetchedIds = new Set(fetchedNodes.map((n) => n.id))
    const linked = new Set<string>()
    fetchedRels.forEach((r) => {
      if (fetchedIds.has(r.source) && fetchedIds.has(r.target)) {
        linked.add(r.source)
        linked.add(r.target)
      }
    })

    const kept: SimNode[] = []
    const placeInGraph: SimNode[] = []
    const placeInZone: SimNode[] = []
    fetchedNodes.forEach((n) => {
      const old = prev.get(n.id)
      const isolated = !linked.has(n.id)
      const sim: SimNode = old ?? {
        id: n.id, kind: 'entity', name: n.name, type: n.type, x: 0, y: 0, vx: 0, vy: 0, radius: 26,
        color: getNodeColor(n.type), entityData: withDetail(n),
      }
      Object.assign(sim, { entityData: withDetail(n), name: n.name, type: n.type, color: getNodeColor(n.type) })
      if (old && !!old.isolated === isolated) kept.push(sim)
      else (isolated ? placeInZone : placeInGraph).push(sim)
      sim.isolated = isolated
    })
    const all = [...kept, ...placeInGraph, ...placeInZone]
    const byId = new Map(all.map((n) => [n.id, n]))
    const links: SimLink[] = []
    fetchedRels.forEach((rel) => {
      const s = byId.get(rel.source)
      const t = byId.get(rel.target)
      if (s && t) links.push({ id: rel.id, source: s, target: t, label: rel.type, relationData: rel })
    })

    // The zone moves down only if a node joining the graph lands below its top edge
    const graphNodes = all.filter((n) => !n.isolated)
    const placed = new Set(kept.map((n) => n.id))
    const occupied = (x: number, y: number) => graphNodes.some((o) => placed.has(o.id) && Math.hypot(o.x - x, o.y - y) < 70)
    placeInGraph.forEach((n) => {
      // next to a node it is linked to and that already has a place; else at the end of its tier's row
      const anchor = links
        .map((l) => (l.source === n ? l.target : l.target === n ? l.source : null))
        .find((o) => o && placed.has(o.id) && !o.isolated)
      let x: number
      let y: number
      if (anchor) {
        let a = 0
        do {
          x = anchor.x + Math.cos(a) * 140
          y = anchor.y + 90 + Math.sin(a) * 40
          a += Math.PI / 4
        } while (occupied(x, y) && a < 4 * Math.PI)
      } else {
        const tier = TIER_META[getNodeTier(n.type, n.name)]
        const row = graphNodes.filter((o) => placed.has(o.id) && Math.abs(o.y - tier.y) < 30)
        y = tier.y
        x = row.length ? Math.max(...row.map((o) => o.x)) + 180 : canvasW / 2
      }
      n.x = x
      n.y = y
      n.vx = 0
      n.vy = 0
      placed.add(n.id)
    })

    const isolated = all.filter((n) => n.isolated)
    const zone = isolatedZoneRef.current
    const lowest = graphNodes.length ? Math.max(...graphNodes.map((n) => n.y)) : 0
    if (isolated.length === 0) {
      isolatedZoneRef.current = null
    } else if (!zone || lowest + 60 > zone.y || placeInZone.length) {
      layoutIsolated(isolated, graphNodes, canvasW)
    } else {
      isolatedZoneRef.current = { ...zone, count: isolated.length }
    }

    simNodesRef.current = all
    simLinksRef.current = links
  }

  const switchLayout = (mode: GraphLayoutMode) => {
    setLayoutMode(mode)
    setFreezeMotion(true) // show the chosen layout as arranged
    rebuildSimulation(nodes, relations, mode)
  }

  const toggleMotion = () => {
    const zone = isolatedZoneRef.current
    // moving nodes spread from the centre and cannot enter the zone of nodes without relations: move it clear first
    const shift = freezeMotion && zone ? (canvasRef.current?.height ?? 740) / 2 + 380 - zone.y : 0
    if (zone && shift > 0) {
      isolatedZoneRef.current = { ...zone, y: zone.y + shift }
      simNodesRef.current.forEach((n) => {
        if (n.isolated) n.y += shift
      })
    }
    setFreezeMotion(!freezeMotion)
  }

  useEffect(() => {
    fetchData(true)
  }, [])

  // Full detail for the node being looked at, once per node
  const loadDetail = async (sim: SimNode | null) => {
    if (!sim || detailRef.current.has(sim.id)) return
    try {
      const d = await getNodeDetail(sim.id)
      detailRef.current.set(sim.id, d)
      sim.entityData = withDetail(sim.entityData ?? d)
      setDetailVersion((v) => v + 1)
    } catch {
      /* the panel shows the lightweight fields */
    }
  }
  useEffect(() => { loadDetail(selectedSimNode) }, [selectedSimNode])
  useEffect(() => { loadDetail(hoveredSimNode) }, [hoveredSimNode])

  // Search the whole graph on the server, not only the loaded nodes
  useEffect(() => {
    const q = searchTerm.trim()
    if (q.length < 2) { setServerHits([]); return }
    const t = setTimeout(() => {
      searchGraphNodes(q).then((r) => setServerHits(r.nodes || [])).catch(() => setServerHits([]))
    }, 300)
    return () => clearTimeout(t)
  }, [searchTerm])

  // Bring a node and its neighborhood onto the canvas, even when it is beyond the loaded pages
  const expandNeighborhood = async (id: string) => {
    try {
      const r = await getNodeNeighbors(id, 1)
      r.nodes.forEach((n) => extraNodesRef.current.set(n.id, n))
      r.relations.forEach((rel) => extraRelsRef.current.set(rel.id, rel))
      if (r.truncated) showToast('Neighborhood truncated: too many neighbors to draw', 'info')
      await fetchData(false)
    } catch (err: any) {
      showToast(err.message || 'Failed to load neighbors', 'error')
    }
  }

  useEffect(() => {
    showDraftsRef.current = showDrafts
    fetchData(true)
  }, [showDrafts])

  useEffect(() => {
    if (!autoRefresh) return
    const timer = setInterval(() => fetchData(false), 4000)
    return () => clearInterval(timer)
  }, [autoRefresh])

  // Canvas Force Simulation & Render Loop
  useEffect(() => {
    if (viewMode !== 'visual') return

    const canvas = canvasRef.current
    if (!canvas) return
    const ctx = canvas.getContext('2d')
    if (!ctx) return

    let isRunning = true

    const stepSimulation = () => {
      const simNodes = simNodesRef.current
      const links = simLinksRef.current

      // Handle HiDPI / Retina displays so canvas doesn't blur or distort
      const dpr = window.devicePixelRatio || 1
      const rect = canvas.getBoundingClientRect()
      const displayW = Math.round(rect.width || 1400)
      const displayH = Math.round(rect.height || 740)

      if (canvas.width !== Math.round(displayW * dpr) || canvas.height !== Math.round(displayH * dpr)) {
        canvas.width = Math.round(displayW * dpr)
        canvas.height = Math.round(displayH * dpr)
      }

      const width = displayW
      const height = displayH
      const cx = width / 2
      const cy = height / 2

      // Only calculate physics if motion is enabled
      if (!freezeMotion) {
        const kRepulsion = 18000
        const kSpring = 0.025
        const damping = 0.84
        const centerGravity = 0.003

        // 1. Repulsion between all node pairs (nodes without relations stay in their zone)
        // Only pairs closer than CUTOFF push each other, so a grid of CUTOFF-sized cells finds them:
        // each node is compared with the nodes of its own and the 8 neighboring cells, not with every node.
        const CUTOFF = 450
        const moving = simNodes.filter((n) => !n.isolated)
        const grid = new Map<string, SimNode[]>()
        for (const n of moving) {
          const key = `${Math.floor(n.x / CUTOFF)},${Math.floor(n.y / CUTOFF)}`
          const cell = grid.get(key)
          if (cell) cell.push(n)
          else grid.set(key, [n])
        }
        const index = new Map(moving.map((n, i) => [n, i]))
        for (const n1 of moving) {
          const gx = Math.floor(n1.x / CUTOFF)
          const gy = Math.floor(n1.y / CUTOFF)
          const i = index.get(n1)!
          for (let ox = -1; ox <= 1; ox++) for (let oy = -1; oy <= 1; oy++) {
            for (const n2 of grid.get(`${gx + ox},${gy + oy}`) ?? []) {
            if (index.get(n2)! <= i) continue // each pair once
            const dx = n2.x - n1.x
            const dy = n2.y - n1.y
            const distSq = dx * dx + dy * dy || 1
            const dist = Math.sqrt(distSq)
            if (dist < CUTOFF) {
              const force = kRepulsion / distSq
              const fx = (dx / dist) * force
              const fy = (dy / dist) * force
              n1.vx -= fx
              n1.vy -= fy
              n2.vx += fx
              n2.vy += fy
            }
            }
          }
        }

        // 2. Spring attraction along links
        for (const link of links) {
          const src = link.source
          const tgt = link.target
          if (src && tgt && src !== tgt) {
            const dx = tgt.x - src.x
            const dy = tgt.y - src.y
            const dist = Math.sqrt(dx * dx + dy * dy) || 1
            const desiredDist = 160
            const force = (dist - desiredDist) * kSpring
            const fx = (dx / dist) * force
            const fy = (dy / dist) * force
            src.vx += fx
            src.vy += fy
            tgt.vx -= fx
            tgt.vy -= fy
          }
        }

        // 3. Center gravity & update velocity
        for (const n of moving) {
          if (draggedNodeRef.current === n) continue
          n.vx += (cx - n.x) * centerGravity
          n.vy += (cy - n.y) * centerGravity

          n.vx *= damping
          n.vy *= damping

          n.x += n.vx
          n.y += n.vy

          // keep connected nodes out of the zone of nodes without relations
          const z = isolatedZoneRef.current
          if (z && n.y > z.y - n.radius - 30) {
            n.y = z.y - n.radius - 30
            n.vy = Math.min(n.vy, 0)
          }
        }
      }

      // Theme colours (CSS variables in index.css), read each frame so a theme switch shows at once
      const css = getComputedStyle(canvas)
      const v = (name: string) => css.getPropertyValue(name).trim()
      const C = {
        grid: v('--g-grid'), node: v('--g-node'), text: v('--g-text'), strong: v('--g-text-strong'), muted: v('--g-muted'),
        edge: v('--g-edge'), edgeHi: v('--g-edge-hi'), pill: v('--g-pill'), pillHi: v('--g-pill-hi'),
        pillLine: v('--g-pill-line'), pillLineHi: v('--g-pill-line-hi'), pillText: v('--g-pill-text'),
        pillTextHi: v('--g-pill-text-hi'), glowSel: v('--g-glow-sel'), glowHover: v('--g-glow-hover'), zone: v('--g-zone'),
      }

      // 4. Render Canvas
      ctx.setTransform(1, 0, 0, 1, 0, 0)
      ctx.clearRect(0, 0, canvas.width, canvas.height)

      ctx.save()
      ctx.scale(dpr, dpr)
      ctx.translate(transformRef.current.x, transformRef.current.y)
      ctx.scale(transformRef.current.scale, transformRef.current.scale)

      // Draw background tier guidelines when in hierarchical layout
      if (layoutMode === 'hierarchical') {
        ctx.save()
        TIER_META.forEach((tm) => {
          ctx.strokeStyle = C.grid
          ctx.setLineDash([4, 6])
          ctx.beginPath()
          ctx.moveTo(30, tm.y - 45)
          ctx.lineTo(width - 30, tm.y - 45)
          ctx.stroke()

          ctx.font = 'bold 9.5px JetBrains Mono, monospace'
          ctx.fillStyle = tm.color + 'aa'
          ctx.textAlign = 'left'
          ctx.fillText(tm.title, 40, tm.y - 32)
        })
        ctx.restore()
      }


      const hovered = hoveredNodeRef.current
      const selected = selectedSimNode
      const k = sizeAt(transformRef.current.scale)
      const scale = transformRef.current.scale
      const groups = communityRef.current
      const detail = groups ? detailAt(scale) : 1
      // nodes in a community or the no-relation group fold into their bubble; new, ungrouped nodes always show
      const fades = (n: SimNode) => !!groups && (groups.has(n.id) || !!n.isolated)

      // Communities as bubbles (centre and reach of their members), with one line per pair of linked communities
      const members = new Map<number, SimNode[]>()
      const degree = new Map<SimNode, number>()
      if (groups) links.forEach((l) => {
        degree.set(l.source, (degree.get(l.source) ?? 0) + 1)
        degree.set(l.target, (degree.get(l.target) ?? 0) + 1)
      })
      if (groups) simNodes.forEach((n) => {
        const g = groups.get(n.id)
        if (g !== undefined) members.set(g, [...(members.get(g) ?? []), n])
      })
      const bubbles = new Map<number, Bubble>()
      members.forEach((ms, g) => {
        const x = ms.reduce((a, n) => a + n.x, 0) / ms.length
        const y = ms.reduce((a, n) => a + n.y, 0) / ms.length
        const hub = ms.reduce((a, b) => ((degree.get(b) ?? 0) > (degree.get(a) ?? 0) ? b : a))
        bubbles.set(g, { x, y, r: Math.max(...ms.map((n) => Math.hypot(n.x - x, n.y - y))) + BUBBLE_MARGIN, count: ms.length, title: hub.name })
      })
      bubblesRef.current = [...bubbles.values()]
      // Zoomed in, a bubble stays as a light dashed boundary around its community's nodes
      if (bubbles.size) {
        const px = 1 / scale // one screen pixel in world units: bubble lines and text keep their screen size
        ctx.save()
        ctx.globalAlpha = 1 - detail
        const pairs = new Map<string, number>()
        links.forEach((l) => {
          const a = groups!.get(l.source.id)
          const b = groups!.get(l.target.id)
          if (a === undefined || b === undefined || a === b) return
          const key = a < b ? `${a},${b}` : `${b},${a}`
          pairs.set(key, (pairs.get(key) ?? 0) + 1)
        })
        if (detail < 1) pairs.forEach((count, key) => {
          const [a, b] = key.split(',').map((v) => bubbles.get(Number(v))!)
          ctx.strokeStyle = C.edge
          ctx.lineWidth = (1 + Math.log2(count) * 1.5) * px
          const d = Math.hypot(b.x - a.x, b.y - a.y) || 1
          const ux = (b.x - a.x) / d
          const uy = (b.y - a.y) / d
          if (d <= a.r + b.r) return
          ctx.beginPath() // rim to rim, not through the bubbles
          ctx.moveTo(a.x + ux * a.r, a.y + uy * a.r)
          ctx.lineTo(b.x - ux * b.r, b.y - uy * b.r)
          ctx.stroke()
        })
        bubbles.forEach((b, g) => {
          const color = getNodeColor(members.get(g)!.find((n) => n.name === b.title)!.type)
          ctx.beginPath()
          ctx.arc(b.x, b.y, b.r, 0, 2 * Math.PI)
          ctx.globalAlpha = 1 - detail * 0.6
          ctx.fillStyle = color + '26'
          ctx.fill()
          ctx.globalAlpha = 1 - detail * 0.35 // full at bubble zoom, still clearly visible once nodes show
          ctx.strokeStyle = color
          ctx.lineWidth = (2 - detail) * px
          ctx.setLineDash(detail > 0 ? [6 * px, 6 * px] : [])
          ctx.stroke()
          ctx.setLineDash([])
          ctx.globalAlpha = 1 - detail
          if (detail === 1) return
          ctx.fillStyle = C.text
          ctx.textAlign = 'center'
          ctx.textBaseline = 'middle'
          // the title only when the bubble is big enough on screen to hold it; else just the count
          const fit = Math.floor((b.r * scale * 1.8) / 7.5)
          if (fit >= 8) {
            ctx.font = `600 ${13 * px}px Montserrat, Helvetica, Arial, sans-serif`
            ctx.fillText(b.title.length > fit ? b.title.slice(0, fit - 1) + '…' : b.title, b.x, b.y - 8 * px)
            ctx.font = `${10 * px}px JetBrains Mono, monospace`
            ctx.fillStyle = C.muted
            ctx.fillText(`${b.count} node`, b.x, b.y + 10 * px)
          } else {
            ctx.font = `bold ${11 * px}px JetBrains Mono, monospace`
            ctx.fillText(String(b.count), b.x, b.y)
          }
        })
        ctx.restore()
      }

      // Nodes without relations: one group drawn like a community bubble (a filled ellipse with its count when
      // zoomed out, a dashed boundary once its nodes show)
      const zone = isolatedZoneRef.current
      if (zone) {
        const zx = zone.x + zone.w / 2
        const zy = zone.y + zone.h / 2
        const px = 1 / scale
        ctx.save()
        ctx.beginPath()
        ctx.ellipse(zx, zy, zone.w / 2, zone.h / 2, 0, 0, 2 * Math.PI)
        ctx.globalAlpha = 1 - detail * 0.6
        ctx.fillStyle = C.zone
        ctx.fill()
        ctx.globalAlpha = 1 - detail * 0.35
        ctx.strokeStyle = C.muted
        ctx.lineWidth = (2 - detail) * px
        ctx.setLineDash(detail > 0 ? [6 * px, 6 * px] : [])
        ctx.stroke()
        ctx.setLineDash([])
        ctx.fillStyle = C.text
        ctx.textAlign = 'center'
        if (detail < 1) {
          ctx.globalAlpha = 1 - detail
          ctx.textBaseline = 'middle'
          ctx.font = `600 ${13 * px}px Montserrat, Helvetica, Arial, sans-serif`
          ctx.fillText('Chưa có relation', zx, zy - 8 * px)
          ctx.font = `${10 * px}px JetBrains Mono, monospace`
          ctx.fillStyle = C.muted
          ctx.fillText(`${zone.count} node`, zx, zy + 10 * px)
        }
        if (detail > 0) {
          ctx.globalAlpha = detail
          ctx.textBaseline = 'top'
          ctx.font = `bold ${10 * px}px JetBrains Mono, monospace`
          ctx.fillText(`NODE CHƯA CÓ RELATION (${zone.count})`, zx, zone.y + 14 * px)
        }
        ctx.restore()
        if (groups) bubblesRef.current.push({ x: zx, y: zy, r: Math.max(zone.w, zone.h) / 2, count: zone.count, title: '' })
      }

      // While hovering, everything outside the hovered node and its direct neighbours is dimmed
      const family = hovered ? new Set([hovered.id]) : null
      if (family) links.forEach((l) => {
        if (l.source.id === hovered!.id) family.add(l.target.id)
        if (l.target.id === hovered!.id) family.add(l.source.id)
      })

      // Draw Links (Directed lines with arrows and relation pill on edge)
      for (const link of links) {
        const src = link.source
        const tgt = link.target
        if (!src || !tgt) continue

        const isHighlighted =
          (hovered && (hovered.id === src.id || hovered.id === tgt.id)) ||
          (selected && (selected.id === src.id || selected.id === tgt.id))

        const linkFade = fades(src) || fades(tgt) ? detail : 1
        if (linkFade === 0) continue
        ctx.globalAlpha = (family && !(src.id === hovered!.id || tgt.id === hovered!.id) ? 0.08 : 1) * linkFade
        ctx.strokeStyle = isHighlighted ? C.edgeHi : C.edge
        ctx.lineWidth = (isHighlighted ? 2.5 : 1.3) * k

        ctx.beginPath()
        ctx.moveTo(src.x, src.y)
        ctx.lineTo(tgt.x, tgt.y)
        ctx.stroke()

        // Draw arrow head on incoming target
        const angle = Math.atan2(tgt.y - src.y, tgt.x - src.x)
        const arrowDist = (tgt.radius + 4) * k
        const arrowX = tgt.x - Math.cos(angle) * arrowDist
        const arrowY = tgt.y - Math.sin(angle) * arrowDist

        ctx.fillStyle = ctx.strokeStyle
        ctx.beginPath()
        ctx.moveTo(arrowX, arrowY)
        ctx.lineTo(
          arrowX - 7 * k * Math.cos(angle - Math.PI / 6),
          arrowY - 7 * k * Math.sin(angle - Math.PI / 6)
        )
        ctx.lineTo(
          arrowX - 7 * k * Math.cos(angle + Math.PI / 6),
          arrowY - 7 * k * Math.sin(angle + Math.PI / 6)
        )
        ctx.closePath()
        ctx.fill()

        // Draw Relation Label Pill directly on the edge
        if (link.label && (isHighlighted || scale >= LABEL_ZOOM)) {
          const midX = (src.x + tgt.x) / 2
          const midY = (src.y + tgt.y) / 2

          ctx.font = `bold ${9 * k}px JetBrains Mono, monospace`
          const textW = ctx.measureText(link.label).width
          const pillW = textW + 10 * k
          const pillH = 17 * k

          ctx.save()
          ctx.fillStyle = isHighlighted ? C.pillHi : C.pill
          ctx.strokeStyle = isHighlighted ? C.pillLineHi : C.pillLine
          ctx.lineWidth = (isHighlighted ? 1.5 : 1) * k
          ctx.beginPath()
          ctx.roundRect(midX - pillW / 2, midY - pillH / 2, pillW, pillH, 4 * k)
          ctx.fill()
          ctx.stroke()

          ctx.fillStyle = isHighlighted ? C.pillTextHi : C.pillText
          ctx.textAlign = 'center'
          ctx.textBaseline = 'middle'
          ctx.fillText(link.label, midX, midY)
          ctx.restore()
        }
      }

      // Draw Circular Nodes (Entity Nodes Only)
      for (const n of simNodes) {
        const isHovered = hovered?.id === n.id
        const isSelected = selected?.id === n.id
        const r = n.radius * k
        const nodeFade = fades(n) ? detail : 1
        if (nodeFade === 0) continue
        ctx.globalAlpha = (family && !family.has(n.id) ? 0.15 : 1) * nodeFade

        // Glow ring
        if (isHovered || isSelected) {
          ctx.save()
          ctx.beginPath()
          ctx.arc(n.x, n.y, r + 8 * k, 0, 2 * Math.PI)
          ctx.fillStyle = isSelected
            ? C.glowSel
            : C.glowHover
          ctx.fill()
          ctx.restore()
        }

        // Main Circle (a draft: dashed and faded, it is not a graph node yet)
        const isDraft = !!n.entityData?.is_draft
        ctx.save()
        if (isDraft) ctx.globalAlpha *= 0.55
        ctx.beginPath()
        ctx.arc(n.x, n.y, r, 0, 2 * Math.PI)
        ctx.fillStyle = C.node
        ctx.fill()
        ctx.lineWidth = (isSelected ? 3.5 : isHovered ? 3 : 2.2) * k
        ctx.strokeStyle = n.color
        if (isDraft) ctx.setLineDash([5 * k, 4 * k])
        ctx.stroke()
        ctx.restore()

        // Center Icon dot
        ctx.beginPath()
        ctx.arc(n.x, n.y, 6 * k, 0, 2 * Math.PI)
        ctx.fillStyle = n.color
        ctx.fill()

        // Text labels below circle
        ctx.font = isSelected
          ? `bold ${11 * k}px Montserrat, Helvetica, Arial, sans-serif`
          : `600 ${11 * k}px Montserrat, Helvetica, Arial, sans-serif`
        ctx.fillStyle = isSelected ? C.strong : C.text
        ctx.textAlign = 'center'
        ctx.textBaseline = 'top'

        const displayName = n.name.length > 20 ? n.name.slice(0, 18) + '...' : n.name
        ctx.fillText(displayName, n.x, n.y + r + 5 * k)

        // Subtext: type
        ctx.font = `${9 * k}px JetBrains Mono, monospace`
        ctx.fillStyle = n.color
        ctx.fillText(isDraft ? `draft · ${n.type}` : n.type, n.x, n.y + r + 19 * k)
      }

      ctx.restore()

      if (isRunning) {
        simAnimRef.current = requestAnimationFrame(stepSimulation)
      }
    }

    simAnimRef.current = requestAnimationFrame(stepSimulation)

    return () => {
      isRunning = false
      if (simAnimRef.current) cancelAnimationFrame(simAnimRef.current)
    }
  }, [viewMode, selectedSimNode, layoutMode, freezeMotion])

  // Mouse Handlers: Dragging, Zooming, and Hover Tooltip
  const handleMouseDown = (e: React.MouseEvent<HTMLCanvasElement>) => {
    const canvas = canvasRef.current
    if (!canvas) return
    const rect = canvas.getBoundingClientRect()
    const mouseX = (e.clientX - rect.left - transformRef.current.x) / transformRef.current.scale
    const mouseY = (e.clientY - rect.top - transformRef.current.y) / transformRef.current.scale

    for (let i = simNodesRef.current.length - 1; i >= 0; i--) {
      const n = simNodesRef.current[i]
      const dx = mouseX - n.x
      const dy = mouseY - n.y
      if (communityRef.current && (communityRef.current.has(n.id) || n.isolated) && detailAt(transformRef.current.scale) < 0.5) continue
      if (dx * dx + dy * dy <= (n.radius * sizeAt(transformRef.current.scale)) ** 2) {
        draggedNodeRef.current = n
        setSelectedSimNode(n)
        return
      }
    }

    if (communityRef.current && detailAt(transformRef.current.scale) < 0.5) {
      const b = bubblesRef.current.find((b) => Math.hypot(mouseX - b.x, mouseY - b.y) <= b.r)
      if (b) {
        const scale = Math.max((Math.min(rect.width, rect.height) * 0.9) / (2 * b.r), NODE_ZOOM)
        transformRef.current = { scale, x: rect.width / 2 - b.x * scale, y: rect.height / 2 - b.y * scale }
        return
      }
    }

    isDraggingCanvasRef.current = true
    dragStartPosRef.current = { x: e.clientX, y: e.clientY }
  }

  const handleMouseMove = (e: React.MouseEvent<HTMLCanvasElement>) => {
    const canvas = canvasRef.current
    if (!canvas) return
    const rect = canvas.getBoundingClientRect()
    const mouseX = (e.clientX - rect.left - transformRef.current.x) / transformRef.current.scale
    const mouseY = (e.clientY - rect.top - transformRef.current.y) / transformRef.current.scale

    if (draggedNodeRef.current) {
      draggedNodeRef.current.x = mouseX
      draggedNodeRef.current.y = mouseY
      draggedNodeRef.current.vx = 0
      draggedNodeRef.current.vy = 0
      setTooltipPos(null)
      return
    }

    if (isDraggingCanvasRef.current) {
      const dx = e.clientX - dragStartPosRef.current.x
      const dy = e.clientY - dragStartPosRef.current.y
      transformRef.current.x += dx
      transformRef.current.y += dy
      dragStartPosRef.current = { x: e.clientX, y: e.clientY }
      setTooltipPos(null)
      return
    }

    // Check hover
    let hovered: SimNode | null = null
    for (let i = simNodesRef.current.length - 1; i >= 0; i--) {
      const n = simNodesRef.current[i]
      const dx = mouseX - n.x
      const dy = mouseY - n.y
      if (communityRef.current && (communityRef.current.has(n.id) || n.isolated) && detailAt(transformRef.current.scale) < 0.5) continue
      if (dx * dx + dy * dy <= (n.radius * sizeAt(transformRef.current.scale)) ** 2) {
        hovered = n
        break
      }
    }

    hoveredNodeRef.current = hovered
    setHoveredSimNode(hovered)

    if (hovered) {
      canvas.style.cursor = 'pointer'
      setTooltipPos({ x: e.clientX - rect.left + 16, y: e.clientY - rect.top + 16 })
    } else {
      canvas.style.cursor = isDraggingCanvasRef.current ? 'grabbing' : 'default'
      setTooltipPos(null)
    }
  }

  const handleMouseUp = () => {
    draggedNodeRef.current = null
    isDraggingCanvasRef.current = false
  }

  // Zoom by a factor around a point on the canvas (CSS px), which stays put under the cursor. No upper or lower limit.
  const zoomAt = (factor: number, px: number, py: number) => {
    const t = transformRef.current
    transformRef.current = { scale: t.scale * factor, x: px - (px - t.x) * factor, y: py - (py - t.y) * factor }
  }

  const handleZoom = (factor: number) => {
    const rect = canvasRef.current?.getBoundingClientRect()
    zoomAt(factor, (rect?.width ?? 0) / 2, (rect?.height ?? 0) / 2)
  }

  // Scroll inside the canvas zooms; a native listener because React's onWheel is passive and cannot stop page scroll
  useEffect(() => {
    const canvas = canvasRef.current
    if (viewMode !== 'visual' || !canvas) return
    const onWheel = (e: WheelEvent) => {
      e.preventDefault()
      const rect = canvas.getBoundingClientRect()
      zoomAt(Math.exp(-e.deltaY * 0.0015), e.clientX - rect.left, e.clientY - rect.top)
    }
    canvas.addEventListener('wheel', onWheel, { passive: false })
    return () => canvas.removeEventListener('wheel', onWheel)
  }, [viewMode])

  const resetView = () => {
    transformRef.current = { x: 0, y: 0, scale: 1 }
  }

  const shownIds = new Set(nodes.map((n) => n.id))
  const linkedIds = new Set<string>()
  relations.forEach((r) => {
    if (shownIds.has(r.source) && shownIds.has(r.target)) {
      linkedIds.add(r.source)
      linkedIds.add(r.target)
    }
  })
  const isolatedCount = nodes.filter((n) => !linkedIds.has(n.id)).length

  const localHits = nodes.filter(
    (n) =>
      n.name.toLowerCase().includes(searchTerm.toLowerCase()) ||
      (n.type && n.type.toLowerCase().includes(searchTerm.toLowerCase())) ||
      (n.keywords && n.keywords.some((k) => k.toLowerCase().includes(searchTerm.toLowerCase())))
  )
  // plus matches from the whole graph that are not loaded on the canvas
  const localIds = new Set(localHits.map((n) => n.id))
  const filteredNodes = [...localHits, ...serverHits.filter((n) => !localIds.has(n.id))]

  return (
    <div>
      {/* Overview Stats Bar */}
      <div
        style={{
          display: 'grid',
          gridTemplateColumns: 'repeat(auto-fit, minmax(170px, 1fr))',
          gap: '1rem',
          marginBottom: '1.25rem',
        }}
      >
        <div className="card" style={{ padding: '0.875rem 1.25rem' }}>
          <div style={{ color: 'var(--text-muted)', fontSize: '0.8rem', display: 'flex', alignItems: 'center', gap: '0.4rem' }}>
            <Layers size={14} style={{ color: 'var(--primary-text)' }} /> Entity Nodes
          </div>
          <div style={{ fontSize: '1.5rem', fontWeight: 700, color: 'var(--primary-text)', marginTop: '0.2rem' }}>
            {nodes.length}
            {nodeTotal > nodes.length && (
              <span style={{ fontSize: '0.8rem', color: 'var(--text-muted)', fontWeight: 500 }}> / {nodeTotal}</span>
            )}
          </div>
        </div>

        <div className="card" style={{ padding: '0.875rem 1.25rem' }}>
          <div style={{ color: 'var(--text-muted)', fontSize: '0.8rem', display: 'flex', alignItems: 'center', gap: '0.4rem' }}>
            <GitFork size={14} style={{ color: 'var(--warning-text)' }} /> Circular Relation Nodes
          </div>
          <div style={{ fontSize: '1.5rem', fontWeight: 700, color: 'var(--warning-text)', marginTop: '0.2rem' }}>
            {relations.length}
            {relTotal > relations.length && (
              <span style={{ fontSize: '0.8rem', color: 'var(--text-muted)', fontWeight: 500 }}> / {relTotal}</span>
            )}
          </div>
        </div>

        <div className="card" style={{ padding: '0.875rem 1.25rem' }}>
          <div style={{ color: 'var(--text-muted)', fontSize: '0.8rem', display: 'flex', alignItems: 'center', gap: '0.4rem' }}>
            <Layers size={14} style={{ color: 'var(--text-muted)' }} /> Nodes Without Relations
          </div>
          <div style={{ fontSize: '1.5rem', fontWeight: 700, color: 'var(--text-muted)', marginTop: '0.2rem' }}>
            {isolatedCount}
          </div>
        </div>

        <div className="card" style={{ padding: '0.875rem 1.25rem' }}>
          <div style={{ color: 'var(--text-muted)', fontSize: '0.8rem', display: 'flex', alignItems: 'center', gap: '0.4rem' }}>
            <ShieldCheck size={14} style={{ color: 'var(--success-text)' }} /> Verified / Accepted
          </div>
          <div style={{ fontSize: '1.5rem', fontWeight: 700, color: 'var(--success-text)', marginTop: '0.2rem' }}>
            {stats?.accepted_drafts ?? stats?.active_nodes ?? 0}
          </div>
        </div>

        <div className="card" style={{ padding: '0.875rem 1.25rem' }}>
          <div style={{ color: 'var(--text-muted)', fontSize: '0.8rem', display: 'flex', alignItems: 'center', gap: '0.4rem' }}>
            <Sparkles size={14} style={{ color: 'var(--purple-text)' }} /> Total In-Flight Drafts
          </div>
          <div style={{ fontSize: '1.5rem', fontWeight: 700, color: 'var(--purple-text)', marginTop: '0.2rem' }}>
            {stats?.total_drafts ?? 0}
          </div>
        </div>
      </div>

      {/* Main Workbench Card */}
      <div className="card">
        <div className="card-header flex-between">
          <div className="flex-gap">
            <Network size={20} style={{ color: 'var(--primary-text)' }} />
            <div className="card-title">Knowledge Graph Visual Workbench</div>
            <div className="flex-gap" style={{ marginLeft: '1rem' }}>
              <button
                className={`btn btn-sm ${viewMode === 'visual' ? 'btn-primary' : 'btn-secondary'}`}
                onClick={() => setViewMode('visual')}
              >
                <Compass size={14} /> Network Graph (Canvas)
              </button>
              <button
                className={`btn btn-sm ${viewMode === 'cards' ? 'btn-primary' : 'btn-secondary'}`}
                onClick={() => setViewMode('cards')}
              >
                <Layers size={14} /> Node Cards ({nodes.length})
              </button>
              <button
                className={`btn btn-sm ${viewMode === 'triples' ? 'btn-primary' : 'btn-secondary'}`}
                onClick={() => setViewMode('triples')}
              >
                <GitFork size={14} /> Relations List ({relations.length})
              </button>
            </div>
          </div>

          <div className="flex-gap">
            <label
              title="Drafts are still being verified or committed; they are not graph nodes yet"
              style={{ fontSize: '0.8rem', display: 'flex', alignItems: 'center', gap: '0.4rem', cursor: 'pointer', color: 'var(--text-muted)' }}
            >
              <input type="checkbox" checked={showDrafts} onChange={(e) => setShowDrafts(e.target.checked)} />
              Show drafts
            </label>
            <label style={{ fontSize: '0.8rem', display: 'flex', alignItems: 'center', gap: '0.4rem', cursor: 'pointer', color: 'var(--text-muted)' }}>
              <input
                type="checkbox"
                checked={autoRefresh}
                onChange={(e) => setAutoRefresh(e.target.checked)}
              />
              Live Polling (4s)
            </label>

            <button className="btn btn-secondary btn-sm" onClick={() => fetchData(false)} disabled={loading}>
              <RefreshCw size={14} className={loading ? 'spinner' : ''} /> Refresh
            </button>
          </div>
        </div>

        <div className="card-body" style={{ padding: viewMode === 'visual' ? 0 : '1.5rem', position: 'relative' }}>
          {viewMode === 'visual' ? (
            <div style={{ position: 'relative', width: '100%', height: '740px', background: 'var(--g-bg)', overflow: 'hidden' }}>
              <canvas
                ref={canvasRef}
                width={1400}
                height={740}
                style={{ width: '100%', height: '100%', display: 'block' }}
                onMouseDown={handleMouseDown}
                onMouseMove={handleMouseMove}
                onMouseUp={handleMouseUp}
              />

              {/* Floating Top Controls */}
              <div
                style={{
                  position: 'absolute',
                  top: '1rem',
                  left: '1rem',
                  display: 'flex',
                  alignItems: 'center',
                  gap: '0.45rem',
                  background: 'var(--overlay)',
                  padding: '0.4rem 0.65rem',
                  borderRadius: 8,
                  backdropFilter: 'blur(8px)',
                  border: '1px solid var(--border)',
                  zIndex: 10,
                }}
              >
                <button
                  className="btn btn-secondary btn-sm"
                  style={{ padding: '0.2rem 0.45rem' }}
                  title="Zoom In"
                  onClick={() => handleZoom(1.25)}
                >
                  <ZoomIn size={13} />
                </button>
                <button
                  className="btn btn-secondary btn-sm"
                  style={{ padding: '0.2rem 0.45rem' }}
                  title="Zoom Out"
                  onClick={() => handleZoom(0.8)}
                >
                  <ZoomOut size={13} />
                </button>
                <button
                  className="btn btn-secondary btn-sm"
                  style={{ padding: '0.2rem 0.45rem' }}
                  title="Center View"
                  onClick={resetView}
                >
                  <Minimize2 size={13} /> Center
                </button>
                <button
                  className="btn btn-secondary btn-sm"
                  style={{ padding: '0.2rem 0.45rem' }}
                  title="Tính lại vị trí của mọi node theo bố cục đang chọn. Khi đang build, node mới chỉ được thêm vào, các node cũ giữ nguyên chỗ."
                  onClick={() => rebuildSimulation(nodes, relations, layoutMode)}
                >
                  <RotateCcw size={13} /> Sắp xếp lại
                </button>

                <span style={{ borderLeft: '1px solid var(--border)', height: '16px', margin: '0 0.2rem' }} />

                {/* Layout Selectors */}
                <div style={{ display: 'flex', gap: '0.25rem' }}>
                  <button
                    className={`btn btn-sm ${layoutMode === 'hierarchical' ? 'btn-primary' : 'btn-secondary'}`}
                    style={{ padding: '0.2rem 0.5rem', fontSize: '0.75rem' }}
                    onClick={() => switchLayout('hierarchical')}
                    title="Bố cục phân tầng 5 cấp ngăn nắp theo thứ tự"
                  >
                    <ListTree size={12} /> Phân tầng thứ tự
                  </button>
                  <button
                    className={`btn btn-sm ${layoutMode === 'islands' ? 'btn-primary' : 'btn-secondary'}`}
                    style={{ padding: '0.2rem 0.5rem', fontSize: '0.75rem' }}
                    onClick={() => switchLayout('islands')}
                    title="Tách đồ thị thành các đảo (cụm node liên kết dày)"
                  >
                    <LayoutGrid size={12} /> Đảo
                  </button>
                  <button
                    className={`btn btn-sm ${layoutMode === 'radial' ? 'btn-primary' : 'btn-secondary'}`}
                    style={{ padding: '0.2rem 0.5rem', fontSize: '0.75rem' }}
                    onClick={() => switchLayout('radial')}
                    title="Bố cục vòng đồng tâm"
                  >
                    <Disc size={12} /> Đồng tâm
                  </button>
                </div>

                <span style={{ borderLeft: '1px solid var(--border)', height: '16px', margin: '0 0.2rem' }} />

                {/* Freeze / Motion Lock Button */}
                <button
                  className={`btn btn-sm ${freezeMotion ? 'btn-secondary' : 'btn-warning'}`}
                  style={{ padding: '0.2rem 0.5rem', fontSize: '0.75rem' }}
                  onClick={toggleMotion}
                  title="Cố định vị trí để các nút không chạy lộn xộn"
                >
                  {freezeMotion ? <Lock size={12} style={{ color: 'var(--success-text)' }} /> : <Unlock size={12} style={{ color: 'var(--warning-text)' }} />}
                  {freezeMotion ? 'Cố định (Không chạy lộn xộn)' : 'Đang chuyển động'}
                </button>

                <span style={{ borderLeft: '1px solid var(--border)', height: '16px', margin: '0 0.2rem' }} />
                <span style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>
                  {nodes.length} nodes · {relations.length} relations
                </span>
              </div>

              {/* Legend overlay */}
              <div
                style={{
                  position: 'absolute',
                  bottom: '1rem',
                  left: '1rem',
                  background: 'var(--overlay)',
                  padding: '0.6rem 0.875rem',
                  borderRadius: 8,
                  backdropFilter: 'blur(8px)',
                  border: '1px solid var(--border)',
                  display: 'flex',
                  flexWrap: 'wrap',
                  gap: '0.6rem',
                  maxWidth: '560px',
                  fontSize: '0.75rem',
                }}
              >
                <div style={{ display: 'flex', alignItems: 'center', gap: '0.35rem' }}>
                  <span style={{ width: 14, height: 2, background: 'var(--warning-text)', borderRadius: 1 }} />
                  <span style={{ color: 'var(--warning-text)', fontWeight: 600 }}>Relation (nhãn trên cạnh)</span>
                </div>
                {Object.entries(TYPE_COLORS)
                  .filter(([k]) => k !== 'relation')
                  .slice(0, 6)
                  .map(([type, color]) => (
                    <div key={type} style={{ display: 'flex', alignItems: 'center', gap: '0.35rem' }}>
                      <span style={{ width: 8, height: 8, borderRadius: '50%', background: color }} />
                      <span style={{ color: 'var(--text-muted)' }}>{type}</span>
                    </div>
                  ))}
              </div>

              {/* HOVER TOOLTIP: Real-Time Details on Hover */}
              {hoveredSimNode && tooltipPos && (
                <div
                  style={{
                    position: 'absolute',
                    // pinned top right; left of the inspector sheet (380px) when a node is selected
                    top: '1rem',
                    right: selectedSimNode ? 'calc(380px + 2rem)' : '1rem',
                    maxWidth: '380px',
                    background: 'var(--overlay)',
                    border: `1.5px solid ${hoveredSimNode.color}`,
                    borderRadius: 10,
                    padding: '0.875rem 1rem',
                    boxShadow: 'var(--shadow)',
                    backdropFilter: 'blur(12px)',
                    pointerEvents: 'none',
                    zIndex: 30,
                  }}
                >
                  {hoveredSimNode.entityData ? (
                    <div>
                      <div className="flex-between" style={{ marginBottom: '0.35rem' }}>
                        <span className="badge" style={{ background: hoveredSimNode.color + '22', color: hoveredSimNode.color, border: `1px solid ${hoveredSimNode.color}55` }}>
                          {hoveredSimNode.type}
                        </span>
                        <span className="badge badge-green">{hoveredSimNode.entityData.state}</span>
                      </div>
                      <div style={{ fontSize: '1rem', fontWeight: 700, color: 'var(--text-main)', marginBottom: '0.4rem' }}>
                        {hoveredSimNode.name}
                      </div>

                      {hoveredSimNode.entityData.invariants && hoveredSimNode.entityData.invariants.length > 0 && (
                        <div style={{ marginTop: '0.4rem' }}>
                          <div style={{ fontSize: '0.7rem', fontWeight: 700, color: 'var(--warning-text)', textTransform: 'uppercase' }}>
                            Invariants / Rules:
                          </div>
                          <div style={{ fontSize: '0.75rem', color: 'var(--warning-text)' }}>
                            {hoveredSimNode.entityData.invariants.map((inv, i) => (
                              <div key={i}>• {inv}</div>
                            ))}
                          </div>
                        </div>
                      )}

                      {/* Decision Trace in Tooltip */}
                      {hoveredSimNode.entityData.trace && (
                        <div
                          style={{
                            marginTop: '0.5rem',
                            padding: '0.45rem 0.6rem',
                            background: 'var(--primary-bg)',
                            borderRadius: 6,
                            border: '1px solid var(--primary-border)',
                          }}
                        >
                          <div className="flex-between" style={{ marginBottom: '0.2rem' }}>
                            <span style={{ fontSize: '0.7rem', fontWeight: 700, color: 'var(--primary-text)' }}>
                              DECISION TRACE
                            </span>
                            <span className="badge badge-green" style={{ fontSize: '0.65rem', padding: '0.1rem 0.35rem' }}>
                              {hoveredSimNode.entityData.trace.decision}
                            </span>
                          </div>
                          <div style={{ fontSize: '0.75rem', color: 'var(--text-main)' }}>
                            By {hoveredSimNode.entityData.trace.decision_by}
                            {hoveredSimNode.entityData.trace.precision !== undefined && (
                              <span style={{ color: 'var(--success-text)', marginLeft: '0.4rem', fontWeight: 600 }}>
                                (P: {((hoveredSimNode.entityData.trace.precision ?? 1) * 100).toFixed(0)}%, R: {((hoveredSimNode.entityData.trace.recall ?? 1) * 100).toFixed(0)}%)
                              </span>
                            )}
                          </div>
                          {hoveredSimNode.entityData.trace.evidence_span && (
                            <div style={{ fontSize: '0.7rem', color: 'var(--text-muted)', fontStyle: 'italic', marginTop: '0.2rem' }}>
                              Evidence: "{hoveredSimNode.entityData.trace.evidence_span.length > 100 ? hoveredSimNode.entityData.trace.evidence_span.slice(0, 95) + '...' : hoveredSimNode.entityData.trace.evidence_span}"
                            </div>
                          )}
                        </div>
                      )}

                      {hoveredSimNode.entityData.facts && hoveredSimNode.entityData.facts.length > 0 && (
                        <div style={{ marginTop: '0.4rem' }}>
                          <div style={{ fontSize: '0.7rem', fontWeight: 700, color: 'var(--primary-text)', textTransform: 'uppercase' }}>
                            Facts:
                          </div>
                          <div style={{ fontSize: '0.75rem', color: 'var(--text-main)', fontStyle: 'italic' }}>
                            "{hoveredSimNode.entityData.facts[0]}"
                          </div>
                        </div>
                      )}
                    </div>
                  ) : null}
                </div>
              )}

              {/* Side Inspector Sheet for Selected Node */}
              {selectedSimNode && (
                <div
                  style={{
                    position: 'absolute',
                    top: '1rem',
                    right: '1rem',
                    bottom: '1rem',
                    width: '380px',
                    background: 'var(--overlay)',
                    borderRadius: 10,
                    border: '1px solid var(--border)',
                    boxShadow: 'var(--shadow)',
                    backdropFilter: 'blur(12px)',
                    display: 'flex',
                    flexDirection: 'column',
                    zIndex: 20,
                  }}
                >
                  <div
                    style={{
                      padding: '1rem',
                      borderBottom: '1px solid var(--border)',
                      display: 'flex',
                      justifyContent: 'space-between',
                      alignItems: 'center',
                    }}
                  >
                    <div>
                      <span className="badge" style={{ background: selectedSimNode.color + '22', color: selectedSimNode.color, border: `1px solid ${selectedSimNode.color}55` }}>
                        {selectedSimNode.type}
                      </span>
                      <span className="badge badge-green" style={{ marginLeft: '0.4rem' }}>
                        {selectedSimNode.entityData?.state}
                      </span>
                    </div>
                    <button
                      className="btn btn-secondary btn-sm"
                      style={{ padding: '0.2rem 0.5rem', marginLeft: 'auto', marginRight: '0.4rem' }}
                      title="Load this node's neighbors onto the canvas"
                      onClick={() => expandNeighborhood(selectedSimNode.id)}
                    >
                      <Network size={14} /> Neighbors
                    </button>
                    <button
                      className="btn btn-secondary btn-sm"
                      style={{ padding: '0.2rem 0.4rem' }}
                      onClick={() => setSelectedSimNode(null)}
                    >
                      <X size={14} />
                    </button>
                  </div>

                  <div style={{ padding: '1rem', overflowY: 'auto', flex: 1 }}>
                    <h3 style={{ fontSize: '1.15rem', fontWeight: 700, color: 'var(--text-main)', marginBottom: '0.4rem' }}>
                      {selectedSimNode.name}
                    </h3>

                    {selectedSimNode.entityData ? (
                      <div>
                        {/* DECISION TRACING & AUDIT TRAIL */}
                        {selectedSimNode.entityData.trace && (
                          <div
                            style={{
                              marginBottom: '1.25rem',
                              background: 'var(--bg-input)',
                              border: '1px solid var(--primary-border)',
                              borderRadius: 8,
                              padding: '0.875rem',
                            }}
                          >
                            <div className="flex-between" style={{ marginBottom: '0.5rem' }}>
                              <span style={{ fontSize: '0.75rem', fontWeight: 700, color: 'var(--primary-text)', textTransform: 'uppercase', letterSpacing: '0.04em' }}>
                                Decision Tracing & Audit Trail
                              </span>
                              <span className="badge badge-green">
                                {selectedSimNode.entityData.trace.decision}
                              </span>
                            </div>

                            <div style={{ fontSize: '0.8rem', color: 'var(--text-muted)', marginBottom: '0.5rem' }}>
                              Decision Maker: <strong style={{ color: 'var(--text-main)' }}>{selectedSimNode.entityData.trace.decision_by}</strong>
                            </div>

                            {selectedSimNode.entityData.trace.precision !== undefined && (
                              <div
                                style={{
                                  display: 'grid',
                                  gridTemplateColumns: '1fr 1fr',
                                  gap: '0.5rem',
                                  background: 'var(--bg-card)',
                                  padding: '0.5rem',
                                  borderRadius: 6,
                                  fontSize: '0.75rem',
                                  marginBottom: '0.6rem',
                                  textAlign: 'center',
                                }}
                              >
                                <div>
                                  <div style={{ color: 'var(--text-dim)' }}>BERTScore Precision</div>
                                  <div style={{ fontWeight: 700, color: 'var(--success-text)', fontSize: '0.9rem' }}>
                                    {(selectedSimNode.entityData.trace.precision * 100).toFixed(1)}%
                                  </div>
                                </div>
                                <div>
                                  <div style={{ color: 'var(--text-dim)' }}>BERTScore Recall</div>
                                  <div style={{ fontWeight: 700, color: 'var(--primary-text)', fontSize: '0.9rem' }}>
                                    {((selectedSimNode.entityData.trace.recall ?? 1) * 100).toFixed(1)}%
                                  </div>
                                </div>
                              </div>
                            )}

                            {selectedSimNode.entityData.trace.evidence_span && (
                              <div style={{ marginTop: '0.5rem' }}>
                                <div style={{ fontSize: '0.75rem', fontWeight: 600, color: 'var(--primary-text)', marginBottom: '0.2rem' }}>
                                  Grounding Evidence Span (from document):
                                </div>
                                <div
                                  style={{
                                    fontSize: '0.75rem',
                                    color: 'var(--text-main)',
                                    fontStyle: 'italic',
                                    background: 'var(--bg-input)',
                                    padding: '0.4rem 0.6rem',
                                    borderRadius: 4,
                                    borderLeft: '2px solid var(--primary)',
                                  }}
                                >
                                  "{selectedSimNode.entityData.trace.evidence_span}"
                                </div>
                              </div>
                            )}

                            {selectedSimNode.entityData.trace.history && selectedSimNode.entityData.trace.history.length > 1 && (
                              <div style={{ marginTop: '0.75rem', borderTop: '1px solid var(--border)', paddingTop: '0.5rem' }}>
                                <div style={{ fontSize: '0.7rem', fontWeight: 600, color: 'var(--warning-text)', marginBottom: '0.3rem' }}>
                                  Revision History ({selectedSimNode.entityData.trace.history.length} attempts):
                                </div>
                                {selectedSimNode.entityData.trace.history.map((h, hi) => (
                                  <div key={hi} style={{ fontSize: '0.7rem', color: 'var(--text-main)', marginBottom: '0.25rem' }}>
                                    • Attempt {h.attempt}: {h.critique ? `Critique: ${h.critique}` : 'Accepted'}
                                  </div>
                                ))}
                              </div>
                            )}
                          </div>
                        )}

                        {selectedSimNode.entityData.invariants && selectedSimNode.entityData.invariants.length > 0 && (
                          <div style={{ marginBottom: '1rem' }}>
                            <div style={{ fontSize: '0.75rem', fontWeight: 700, color: 'var(--warning-text)', marginBottom: '0.35rem', textTransform: 'uppercase' }}>
                              Invariants / Rules
                            </div>
                            <div style={{ display: 'flex', flexDirection: 'column', gap: '0.3rem' }}>
                              {selectedSimNode.entityData.invariants.map((inv, i) => (
                                <div
                                  key={i}
                                  style={{
                                    background: 'var(--warning-bg)',
                                    border: '1px solid var(--warning-border)',
                                    borderRadius: 6,
                                    padding: '0.4rem 0.6rem',
                                    fontSize: '0.8rem',
                                    color: 'var(--warning-text)',
                                  }}
                                >
                                  • {inv}
                                </div>
                              ))}
                            </div>
                          </div>
                        )}

                        {selectedSimNode.entityData.facts && selectedSimNode.entityData.facts.length > 0 && (
                          <div style={{ marginBottom: '1rem' }}>
                            <div style={{ fontSize: '0.75rem', fontWeight: 700, color: 'var(--primary-text)', marginBottom: '0.35rem', textTransform: 'uppercase' }}>
                              Verified Provenance Facts
                            </div>
                            <div style={{ display: 'flex', flexDirection: 'column', gap: '0.4rem' }}>
                              {selectedSimNode.entityData.facts.map((f, i) => (
                                <div
                                  key={i}
                                  style={{
                                    background: 'var(--bg-input)',
                                    borderLeft: '3px solid var(--primary)',
                                    borderRadius: '0 6px 6px 0',
                                    padding: '0.4rem 0.6rem',
                                    fontSize: '0.8rem',
                                  }}
                                >
                                  {f}
                                </div>
                              ))}
                            </div>
                          </div>
                        )}

                        {selectedSimNode.entityData.keywords && selectedSimNode.entityData.keywords.length > 0 && (
                          <div>
                            <div style={{ fontSize: '0.75rem', fontWeight: 700, color: 'var(--text-muted)', marginBottom: '0.35rem', textTransform: 'uppercase' }}>
                              Keywords
                            </div>
                            <div>
                              {selectedSimNode.entityData.keywords.map((k, i) => (
                                <span key={i} className="tag-pill">
                                  {k}
                                </span>
                              ))}
                            </div>
                          </div>
                        )}
                      </div>
                    ) : null}
                  </div>
                </div>
              )}
            </div>
          ) : viewMode === 'cards' ? (
            <div>
              <div style={{ marginBottom: '1.25rem', position: 'relative' }}>
                <Search
                  size={16}
                  style={{ position: 'absolute', left: '0.875rem', top: '50%', transform: 'translateY(-50%)', color: 'var(--text-dim)' }}
                />
                <input
                  type="text"
                  className="input"
                  style={{ paddingLeft: '2.5rem' }}
                  placeholder="Filter nodes by name, type, or keyword..."
                  value={searchTerm}
                  onChange={(e) => setSearchTerm(e.target.value)}
                />
              </div>

              <div
                style={{
                  display: 'grid',
                  gridTemplateColumns: 'repeat(auto-fill, minmax(360px, 1fr))',
                  gap: '1.25rem',
                }}
              >
                {filteredNodes.map((n) => (
                  <div
                    key={n.id}
                    onClick={() => {
                      const sim = simNodesRef.current.find((s) => s.id === n.id)
                      if (sim) setSelectedSimNode(sim)
                      else expandNeighborhood(n.id) // not loaded yet: bring it and its neighbors in
                      setViewMode('visual')
                    }}
                    style={{
                      background: 'var(--bg-card)',
                      border: '1px solid var(--border)',
                      borderRadius: 8,
                      padding: '1.25rem',
                      cursor: 'pointer',
                    }}
                  >
                    <div className="flex-between" style={{ marginBottom: '0.5rem' }}>
                      <span style={{ fontWeight: 700, fontSize: '1.05rem', color: 'var(--primary-text)' }}>
                        {n.name}
                      </span>
                      <div style={{ display: 'flex', gap: '0.35rem' }}>
                        <span className="badge badge-purple">{n.type}</span>
                        <span className="badge badge-green">{n.state}</span>
                      </div>
                    </div>

                    <div style={{ fontSize: '0.75rem', fontFamily: 'var(--font-mono)', color: 'var(--text-dim)', marginBottom: '0.75rem' }}>
                      ID: {n.id}
                    </div>

                    {n.invariants && n.invariants.length > 0 && (
                      <div style={{ marginBottom: '0.75rem' }}>
                        <span style={{ fontSize: '0.75rem', color: 'var(--warning-text)', fontWeight: 600 }}>
                          Rules / Invariants:
                        </span>
                        {n.invariants.map((inv, ii) => (
                          <div key={ii} style={{ fontSize: '0.8rem', color: 'var(--warning-text)', paddingLeft: '0.5rem' }}>
                            • {inv}
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                ))}
              </div>
            </div>
          ) : (
            <div>
              <div style={{ display: 'flex', flexDirection: 'column', gap: '0.75rem' }}>
                {relations.map((rel) => (
                  <div
                    key={rel.id}
                    style={{
                      background: 'var(--bg-card)',
                      border: '1px solid var(--border)',
                      borderRadius: 8,
                      padding: '1rem 1.25rem',
                      display: 'flex',
                      alignItems: 'center',
                      justifyContent: 'space-between',
                    }}
                  >
                    <div style={{ display: 'flex', alignItems: 'center', gap: '1rem', flex: 1 }}>
                      <span style={{ fontWeight: 600, color: 'var(--primary-text)', fontSize: '0.95rem' }}>
                        {rel.source_name}
                      </span>

                      <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', color: 'var(--warning-text)' }}>
                        <span style={{ height: 1, width: 30, background: 'var(--warning-text)' }}></span>
                        <span className="badge badge-yellow">{rel.type}</span>
                        <span>→</span>
                      </div>

                      <span style={{ fontWeight: 600, color: 'var(--success-text)', fontSize: '0.95rem' }}>
                        {rel.target_name}
                      </span>
                    </div>

                    <span className="badge badge-blue">{rel.state}</span>
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  )
}
