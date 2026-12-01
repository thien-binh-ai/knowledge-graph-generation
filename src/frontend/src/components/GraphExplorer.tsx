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

export type GraphLayoutMode = 'hierarchical' | 'grid' | 'radial' | 'force'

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
    prevMap: Map<string, SimNode>
  ) => {
    const cx = canvasW / 2
    const cy = canvasH / 2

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
    } else if (mode === 'grid') {
      const typeMap = new Map<string, SimNode[]>()
      entitySimNodes.forEach((n) => {
        const list = typeMap.get(n.type) || []
        list.push(n)
        typeMap.set(n.type, list)
      })

      let rowIndex = 0
      typeMap.forEach((group) => {
        group.sort((a, b) => a.name.localeCompare(b.name, 'vi'))
        const rowY = 90 + rowIndex * 125
        const spacingX = 200
        const startX = cx - ((group.length - 1) * spacingX) / 2

        group.forEach((node, colIdx) => {
          node.x = startX + colIdx * spacingX
          node.y = rowY
          node.vx = 0
          node.vy = 0
        })
        rowIndex++
      })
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

  // Grid of nodes without relations, below the lowest connected node, grouped by type then name
  const layoutIsolated = (
    isolated: SimNode[],
    connected: SimNode[],
    mode: GraphLayoutMode,
    canvasW: number,
    canvasH: number
  ) => {
    if (isolated.length === 0) {
      isolatedZoneRef.current = null
      return
    }
    isolated.sort((a, b) => a.type.localeCompare(b.type) || a.name.localeCompare(b.name, 'vi'))
    const spacingX = 170
    const spacingY = 105
    const cols = Math.max(1, Math.min(isolated.length, Math.floor((canvasW - 140) / spacingX)))
    const rows = Math.ceil(isolated.length / cols)
    const lowest = connected.length ? Math.max(...connected.map((n) => n.y)) : 0
    // force layout spreads from the centre after this runs, so keep the zone clear of it
    const top = Math.max(lowest + 130, mode === 'force' ? canvasH / 2 + 380 : 60)
    const startX = canvasW / 2 - ((cols - 1) * spacingX) / 2
    isolated.forEach((n, i) => {
      n.x = startX + (i % cols) * spacingX
      n.y = top + 60 + Math.floor(i / cols) * spacingY
      n.vx = 0
      n.vy = 0
    })
    isolatedZoneRef.current = {
      x: startX - spacingX / 2,
      y: top,
      w: cols * spacingX,
      h: rows * spacingY + 25,
      count: isolated.length,
    }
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
    applyLayoutToNodes(currentMode, connected, canvasW, canvasH, prevMap)
    layoutIsolated(isolated, connected, currentMode, canvasW, canvasH)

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
      layoutIsolated(isolated, graphNodes, layoutMode, canvasW, canvasRef.current ? canvasRef.current.height : 740)
    } else {
      isolatedZoneRef.current = { ...zone, count: isolated.length }
    }

    simNodesRef.current = all
    simLinksRef.current = links
  }

  const switchLayout = (mode: GraphLayoutMode) => {
    setLayoutMode(mode)
    if (mode !== 'force') {
      setFreezeMotion(true)
    }
    rebuildSimulation(nodes, relations, mode)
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

      // Only calculate physics if motion is enabled and in force mode
      if (!freezeMotion && layoutMode === 'force') {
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
          ctx.strokeStyle = 'rgba(255, 255, 255, 0.05)'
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

      // Zone for nodes without relations
      const zone = isolatedZoneRef.current
      if (zone) {
        ctx.save()
        ctx.fillStyle = 'rgba(100, 116, 139, 0.06)'
        ctx.strokeStyle = 'rgba(148, 163, 184, 0.35)'
        ctx.setLineDash([6, 6])
        ctx.lineWidth = 1
        ctx.beginPath()
        ctx.roundRect(zone.x, zone.y, zone.w, zone.h, 10)
        ctx.fill()
        ctx.stroke()
        ctx.font = 'bold 10px JetBrains Mono, monospace'
        ctx.fillStyle = '#94a3b8'
        ctx.textAlign = 'left'
        ctx.textBaseline = 'top'
        ctx.fillText(`NODE CHƯA CÓ RELATION (${zone.count})`, zone.x + 14, zone.y + 10)
        ctx.restore()
      }

      const hovered = hoveredNodeRef.current
      const selected = selectedSimNode

      // Draw Links (Directed lines with arrows and relation pill on edge)
      for (const link of links) {
        const src = link.source
        const tgt = link.target
        if (!src || !tgt) continue

        const isHighlighted =
          (hovered && (hovered.id === src.id || hovered.id === tgt.id)) ||
          (selected && (selected.id === src.id || selected.id === tgt.id))

        ctx.strokeStyle = isHighlighted ? '#60a5fa' : 'rgba(148, 163, 184, 0.35)'
        ctx.lineWidth = isHighlighted ? 2.5 : 1.3

        ctx.beginPath()
        ctx.moveTo(src.x, src.y)
        ctx.lineTo(tgt.x, tgt.y)
        ctx.stroke()

        // Draw arrow head on incoming target
        const angle = Math.atan2(tgt.y - src.y, tgt.x - src.x)
        const arrowDist = tgt.radius + 4
        const arrowX = tgt.x - Math.cos(angle) * arrowDist
        const arrowY = tgt.y - Math.sin(angle) * arrowDist

        ctx.fillStyle = ctx.strokeStyle
        ctx.beginPath()
        ctx.moveTo(arrowX, arrowY)
        ctx.lineTo(
          arrowX - 7 * Math.cos(angle - Math.PI / 6),
          arrowY - 7 * Math.sin(angle - Math.PI / 6)
        )
        ctx.lineTo(
          arrowX - 7 * Math.cos(angle + Math.PI / 6),
          arrowY - 7 * Math.sin(angle + Math.PI / 6)
        )
        ctx.closePath()
        ctx.fill()

        // Draw Relation Label Pill directly on the edge
        if (link.label) {
          const midX = (src.x + tgt.x) / 2
          const midY = (src.y + tgt.y) / 2

          ctx.font = 'bold 9px JetBrains Mono, monospace'
          const textW = ctx.measureText(link.label).width
          const pillW = textW + 10
          const pillH = 17

          ctx.save()
          ctx.fillStyle = isHighlighted ? '#1e293b' : '#0b1120'
          ctx.strokeStyle = isHighlighted ? '#f59e0b' : 'rgba(245, 158, 11, 0.45)'
          ctx.lineWidth = isHighlighted ? 1.5 : 1
          ctx.beginPath()
          ctx.roundRect(midX - pillW / 2, midY - pillH / 2, pillW, pillH, 4)
          ctx.fill()
          ctx.stroke()

          ctx.fillStyle = isHighlighted ? '#ffffff' : '#fde68a'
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

        // Glow ring
        if (isHovered || isSelected) {
          ctx.save()
          ctx.beginPath()
          ctx.arc(n.x, n.y, n.radius + 8, 0, 2 * Math.PI)
          ctx.fillStyle = isSelected
            ? 'rgba(59, 130, 246, 0.35)'
            : 'rgba(255, 255, 255, 0.18)'
          ctx.fill()
          ctx.restore()
        }

        // Main Circle (a draft: dashed and faded, it is not a graph node yet)
        const isDraft = !!n.entityData?.is_draft
        ctx.save()
        if (isDraft) ctx.globalAlpha = 0.55
        ctx.beginPath()
        ctx.arc(n.x, n.y, n.radius, 0, 2 * Math.PI)
        ctx.fillStyle = '#0f172a'
        ctx.fill()
        ctx.lineWidth = isSelected ? 3.5 : isHovered ? 3 : 2.2
        ctx.strokeStyle = n.color
        if (isDraft) ctx.setLineDash([5, 4])
        ctx.stroke()
        ctx.restore()

        // Center Icon dot
        ctx.beginPath()
        ctx.arc(n.x, n.y, 6, 0, 2 * Math.PI)
        ctx.fillStyle = n.color
        ctx.fill()

        // Text labels below circle
        ctx.font = isSelected
          ? 'bold 11px Plus Jakarta Sans, sans-serif'
          : '600 11px Plus Jakarta Sans, sans-serif'
        ctx.fillStyle = isSelected ? '#ffffff' : '#f1f5f9'
        ctx.textAlign = 'center'
        ctx.textBaseline = 'top'

        const displayName = n.name.length > 20 ? n.name.slice(0, 18) + '...' : n.name
        ctx.fillText(displayName, n.x, n.y + n.radius + 5)

        // Subtext: type
        ctx.font = '9px JetBrains Mono, monospace'
        ctx.fillStyle = n.color
        ctx.fillText(isDraft ? `draft · ${n.type}` : n.type, n.x, n.y + n.radius + 19)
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
      if (dx * dx + dy * dy <= n.radius * n.radius) {
        draggedNodeRef.current = n
        setSelectedSimNode(n)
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
      if (dx * dx + dy * dy <= n.radius * n.radius) {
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

  const handleZoom = (delta: number) => {
    const newScale = Math.min(Math.max(transformRef.current.scale + delta, 0.35), 2.5)
    transformRef.current.scale = newScale
  }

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
            <Layers size={14} color="#60a5fa" /> Entity Nodes
          </div>
          <div style={{ fontSize: '1.5rem', fontWeight: 700, color: '#60a5fa', marginTop: '0.2rem' }}>
            {nodes.length}
            {nodeTotal > nodes.length && (
              <span style={{ fontSize: '0.8rem', color: 'var(--text-muted)', fontWeight: 500 }}> / {nodeTotal}</span>
            )}
          </div>
        </div>

        <div className="card" style={{ padding: '0.875rem 1.25rem' }}>
          <div style={{ color: 'var(--text-muted)', fontSize: '0.8rem', display: 'flex', alignItems: 'center', gap: '0.4rem' }}>
            <GitFork size={14} color="#f59e0b" /> Circular Relation Nodes
          </div>
          <div style={{ fontSize: '1.5rem', fontWeight: 700, color: '#f59e0b', marginTop: '0.2rem' }}>
            {relations.length}
            {relTotal > relations.length && (
              <span style={{ fontSize: '0.8rem', color: 'var(--text-muted)', fontWeight: 500 }}> / {relTotal}</span>
            )}
          </div>
        </div>

        <div className="card" style={{ padding: '0.875rem 1.25rem' }}>
          <div style={{ color: 'var(--text-muted)', fontSize: '0.8rem', display: 'flex', alignItems: 'center', gap: '0.4rem' }}>
            <Layers size={14} color="#94a3b8" /> Nodes Without Relations
          </div>
          <div style={{ fontSize: '1.5rem', fontWeight: 700, color: '#94a3b8', marginTop: '0.2rem' }}>
            {isolatedCount}
          </div>
        </div>

        <div className="card" style={{ padding: '0.875rem 1.25rem' }}>
          <div style={{ color: 'var(--text-muted)', fontSize: '0.8rem', display: 'flex', alignItems: 'center', gap: '0.4rem' }}>
            <ShieldCheck size={14} color="#34d399" /> Verified / Accepted
          </div>
          <div style={{ fontSize: '1.5rem', fontWeight: 700, color: '#34d399', marginTop: '0.2rem' }}>
            {stats?.accepted_drafts ?? stats?.active_nodes ?? 0}
          </div>
        </div>

        <div className="card" style={{ padding: '0.875rem 1.25rem' }}>
          <div style={{ color: 'var(--text-muted)', fontSize: '0.8rem', display: 'flex', alignItems: 'center', gap: '0.4rem' }}>
            <Sparkles size={14} color="#c084fc" /> Total In-Flight Drafts
          </div>
          <div style={{ fontSize: '1.5rem', fontWeight: 700, color: '#c084fc', marginTop: '0.2rem' }}>
            {stats?.total_drafts ?? 0}
          </div>
        </div>
      </div>

      {/* Main Workbench Card */}
      <div className="card">
        <div className="card-header flex-between">
          <div className="flex-gap">
            <Network size={20} color="#3b82f6" />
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
            <div style={{ position: 'relative', width: '100%', height: '740px', background: '#070b14', overflow: 'hidden' }}>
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
                  background: 'rgba(15, 23, 42, 0.92)',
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
                  onClick={() => handleZoom(0.15)}
                >
                  <ZoomIn size={13} />
                </button>
                <button
                  className="btn btn-secondary btn-sm"
                  style={{ padding: '0.2rem 0.45rem' }}
                  title="Zoom Out"
                  onClick={() => handleZoom(-0.15)}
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
                    className={`btn btn-sm ${layoutMode === 'grid' ? 'btn-primary' : 'btn-secondary'}`}
                    style={{ padding: '0.2rem 0.5rem', fontSize: '0.75rem' }}
                    onClick={() => switchLayout('grid')}
                    title="Bố cục lưới theo nhóm loại node"
                  >
                    <LayoutGrid size={12} /> Lưới nhóm
                  </button>
                  <button
                    className={`btn btn-sm ${layoutMode === 'radial' ? 'btn-primary' : 'btn-secondary'}`}
                    style={{ padding: '0.2rem 0.5rem', fontSize: '0.75rem' }}
                    onClick={() => switchLayout('radial')}
                    title="Bố cục vòng đồng tâm"
                  >
                    <Disc size={12} /> Đồng tâm
                  </button>
                  <button
                    className={`btn btn-sm ${layoutMode === 'force' ? 'btn-primary' : 'btn-secondary'}`}
                    style={{ padding: '0.2rem 0.5rem', fontSize: '0.75rem' }}
                    onClick={() => switchLayout('force')}
                    title="Lực đàn hồi động"
                  >
                    <Network size={12} /> Động
                  </button>
                </div>

                <span style={{ borderLeft: '1px solid var(--border)', height: '16px', margin: '0 0.2rem' }} />

                {/* Freeze / Motion Lock Button */}
                <button
                  className={`btn btn-sm ${freezeMotion ? 'btn-secondary' : 'btn-warning'}`}
                  style={{ padding: '0.2rem 0.5rem', fontSize: '0.75rem' }}
                  onClick={() => setFreezeMotion(!freezeMotion)}
                  title="Cố định vị trí để các nút không chạy lộn xộn"
                >
                  {freezeMotion ? <Lock size={12} color="#10b981" /> : <Unlock size={12} color="#fbbf24" />}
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
                  background: 'rgba(15, 23, 42, 0.9)',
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
                  <span style={{ width: 14, height: 2, background: '#f59e0b', borderRadius: 1 }} />
                  <span style={{ color: '#fde68a', fontWeight: 600 }}>Relation (nhãn trên cạnh)</span>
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
                    left: `${Math.min(tooltipPos.x, 820)}px`,
                    top: `${Math.min(tooltipPos.y, 400)}px`,
                    maxWidth: '380px',
                    background: 'rgba(11, 15, 25, 0.96)',
                    border: `1.5px solid ${hoveredSimNode.color}`,
                    borderRadius: 10,
                    padding: '0.875rem 1rem',
                    boxShadow: '0 12px 32px rgba(0, 0, 0, 0.65)',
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
                      <div style={{ fontSize: '1rem', fontWeight: 700, color: '#ffffff', marginBottom: '0.4rem' }}>
                        {hoveredSimNode.name}
                      </div>

                      {hoveredSimNode.entityData.invariants && hoveredSimNode.entityData.invariants.length > 0 && (
                        <div style={{ marginTop: '0.4rem' }}>
                          <div style={{ fontSize: '0.7rem', fontWeight: 700, color: '#fbbf24', textTransform: 'uppercase' }}>
                            Invariants / Rules:
                          </div>
                          <div style={{ fontSize: '0.75rem', color: '#fef08a' }}>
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
                            background: 'rgba(59, 130, 246, 0.1)',
                            borderRadius: 6,
                            border: '1px solid rgba(59, 130, 246, 0.3)',
                          }}
                        >
                          <div className="flex-between" style={{ marginBottom: '0.2rem' }}>
                            <span style={{ fontSize: '0.7rem', fontWeight: 700, color: '#93c5fd' }}>
                              DECISION TRACE
                            </span>
                            <span className="badge badge-green" style={{ fontSize: '0.65rem', padding: '0.1rem 0.35rem' }}>
                              {hoveredSimNode.entityData.trace.decision}
                            </span>
                          </div>
                          <div style={{ fontSize: '0.75rem', color: '#cbd5e1' }}>
                            By {hoveredSimNode.entityData.trace.decision_by}
                            {hoveredSimNode.entityData.trace.precision !== undefined && (
                              <span style={{ color: '#34d399', marginLeft: '0.4rem', fontWeight: 600 }}>
                                (P: {((hoveredSimNode.entityData.trace.precision ?? 1) * 100).toFixed(0)}%, R: {((hoveredSimNode.entityData.trace.recall ?? 1) * 100).toFixed(0)}%)
                              </span>
                            )}
                          </div>
                          {hoveredSimNode.entityData.trace.evidence_span && (
                            <div style={{ fontSize: '0.7rem', color: '#94a3b8', fontStyle: 'italic', marginTop: '0.2rem' }}>
                              Evidence: "{hoveredSimNode.entityData.trace.evidence_span.length > 100 ? hoveredSimNode.entityData.trace.evidence_span.slice(0, 95) + '...' : hoveredSimNode.entityData.trace.evidence_span}"
                            </div>
                          )}
                        </div>
                      )}

                      {hoveredSimNode.entityData.facts && hoveredSimNode.entityData.facts.length > 0 && (
                        <div style={{ marginTop: '0.4rem' }}>
                          <div style={{ fontSize: '0.7rem', fontWeight: 700, color: '#60a5fa', textTransform: 'uppercase' }}>
                            Facts:
                          </div>
                          <div style={{ fontSize: '0.75rem', color: '#cbd5e1', fontStyle: 'italic' }}>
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
                    background: 'rgba(15, 23, 42, 0.96)',
                    borderRadius: 10,
                    border: '1px solid var(--border)',
                    boxShadow: '0 12px 36px rgba(0, 0, 0, 0.5)',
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
                    <h3 style={{ fontSize: '1.15rem', fontWeight: 700, color: '#f1f5f9', marginBottom: '0.4rem' }}>
                      {selectedSimNode.name}
                    </h3>

                    {selectedSimNode.entityData ? (
                      <div>
                        {/* DECISION TRACING & AUDIT TRAIL */}
                        {selectedSimNode.entityData.trace && (
                          <div
                            style={{
                              marginBottom: '1.25rem',
                              background: '#0a1020',
                              border: '1px solid rgba(59, 130, 246, 0.4)',
                              borderRadius: 8,
                              padding: '0.875rem',
                            }}
                          >
                            <div className="flex-between" style={{ marginBottom: '0.5rem' }}>
                              <span style={{ fontSize: '0.75rem', fontWeight: 700, color: '#60a5fa', textTransform: 'uppercase', letterSpacing: '0.04em' }}>
                                Decision Tracing & Audit Trail
                              </span>
                              <span className="badge badge-green">
                                {selectedSimNode.entityData.trace.decision}
                              </span>
                            </div>

                            <div style={{ fontSize: '0.8rem', color: 'var(--text-muted)', marginBottom: '0.5rem' }}>
                              Decision Maker: <strong style={{ color: '#f1f5f9' }}>{selectedSimNode.entityData.trace.decision_by}</strong>
                            </div>

                            {selectedSimNode.entityData.trace.precision !== undefined && (
                              <div
                                style={{
                                  display: 'grid',
                                  gridTemplateColumns: '1fr 1fr',
                                  gap: '0.5rem',
                                  background: 'rgba(255, 255, 255, 0.03)',
                                  padding: '0.5rem',
                                  borderRadius: 6,
                                  fontSize: '0.75rem',
                                  marginBottom: '0.6rem',
                                  textAlign: 'center',
                                }}
                              >
                                <div>
                                  <div style={{ color: 'var(--text-dim)' }}>BERTScore Precision</div>
                                  <div style={{ fontWeight: 700, color: '#34d399', fontSize: '0.9rem' }}>
                                    {(selectedSimNode.entityData.trace.precision * 100).toFixed(1)}%
                                  </div>
                                </div>
                                <div>
                                  <div style={{ color: 'var(--text-dim)' }}>BERTScore Recall</div>
                                  <div style={{ fontWeight: 700, color: '#60a5fa', fontSize: '0.9rem' }}>
                                    {((selectedSimNode.entityData.trace.recall ?? 1) * 100).toFixed(1)}%
                                  </div>
                                </div>
                              </div>
                            )}

                            {selectedSimNode.entityData.trace.evidence_span && (
                              <div style={{ marginTop: '0.5rem' }}>
                                <div style={{ fontSize: '0.75rem', fontWeight: 600, color: '#93c5fd', marginBottom: '0.2rem' }}>
                                  Grounding Evidence Span (from document):
                                </div>
                                <div
                                  style={{
                                    fontSize: '0.75rem',
                                    color: '#e2e8f0',
                                    fontStyle: 'italic',
                                    background: 'rgba(0, 0, 0, 0.3)',
                                    padding: '0.4rem 0.6rem',
                                    borderRadius: 4,
                                    borderLeft: '2px solid #3b82f6',
                                  }}
                                >
                                  "{selectedSimNode.entityData.trace.evidence_span}"
                                </div>
                              </div>
                            )}

                            {selectedSimNode.entityData.trace.history && selectedSimNode.entityData.trace.history.length > 1 && (
                              <div style={{ marginTop: '0.75rem', borderTop: '1px solid rgba(255, 255, 255, 0.08)', paddingTop: '0.5rem' }}>
                                <div style={{ fontSize: '0.7rem', fontWeight: 600, color: '#f59e0b', marginBottom: '0.3rem' }}>
                                  Revision History ({selectedSimNode.entityData.trace.history.length} attempts):
                                </div>
                                {selectedSimNode.entityData.trace.history.map((h, hi) => (
                                  <div key={hi} style={{ fontSize: '0.7rem', color: '#cbd5e1', marginBottom: '0.25rem' }}>
                                    • Attempt {h.attempt}: {h.critique ? `Critique: ${h.critique}` : 'Accepted'}
                                  </div>
                                ))}
                              </div>
                            )}
                          </div>
                        )}

                        {selectedSimNode.entityData.invariants && selectedSimNode.entityData.invariants.length > 0 && (
                          <div style={{ marginBottom: '1rem' }}>
                            <div style={{ fontSize: '0.75rem', fontWeight: 700, color: '#fbbf24', marginBottom: '0.35rem', textTransform: 'uppercase' }}>
                              Invariants / Rules
                            </div>
                            <div style={{ display: 'flex', flexDirection: 'column', gap: '0.3rem' }}>
                              {selectedSimNode.entityData.invariants.map((inv, i) => (
                                <div
                                  key={i}
                                  style={{
                                    background: 'rgba(245, 158, 11, 0.08)',
                                    border: '1px solid rgba(245, 158, 11, 0.25)',
                                    borderRadius: 6,
                                    padding: '0.4rem 0.6rem',
                                    fontSize: '0.8rem',
                                    color: '#fef08a',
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
                            <div style={{ fontSize: '0.75rem', fontWeight: 700, color: '#60a5fa', marginBottom: '0.35rem', textTransform: 'uppercase' }}>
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
                      <span style={{ fontWeight: 700, fontSize: '1.05rem', color: '#60a5fa' }}>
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
                        <span style={{ fontSize: '0.75rem', color: '#fbbf24', fontWeight: 600 }}>
                          Rules / Invariants:
                        </span>
                        {n.invariants.map((inv, ii) => (
                          <div key={ii} style={{ fontSize: '0.8rem', color: '#fef08a', paddingLeft: '0.5rem' }}>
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
                      <span style={{ fontWeight: 600, color: '#60a5fa', fontSize: '0.95rem' }}>
                        {rel.source_name}
                      </span>

                      <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', color: '#fbbf24' }}>
                        <span style={{ height: 1, width: 30, background: '#fbbf24' }}></span>
                        <span className="badge badge-yellow">{rel.type}</span>
                        <span>→</span>
                      </div>

                      <span style={{ fontWeight: 600, color: '#34d399', fontSize: '0.95rem' }}>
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
