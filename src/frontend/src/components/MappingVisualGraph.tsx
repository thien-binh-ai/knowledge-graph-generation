import React, { useEffect, useRef, useState } from 'react'
import {
  Award,
  Minimize2,
  X,
  ZoomIn,
  ZoomOut,
} from 'lucide-react'
import { getGraphNodes, getGraphRelations, GraphNode, GraphRelation } from '../api'
import { MapCandidate, MapRequest } from '../types'

interface MappingVisualGraphProps {
  request: MapRequest
}

type NodeKind = 'query' | 'top1_model_node' | 'path_model_node' | 'connected_model_node'

interface VisualNode {
  id: string
  kind: NodeKind
  name: string
  type?: string
  subtext?: string
  x: number
  y: number
  radius: number
  color: string
  score?: number
  candidateData?: MapCandidate
  graphNodeData?: GraphNode
  relationData?: GraphRelation
  isPathEnd?: boolean
}

interface VisualLink {
  source: VisualNode
  target: VisualNode
  label: string
  weight: number
  color?: string
}

const TYPE_COLORS: Record<string, string> = {
  organization: '#3b82f6', // blue
  regulation: '#8b5cf6', // purple
  fund: '#10b981', // emerald
  committee: '#f59e0b', // amber
  role: '#ec4899', // pink
  department: '#06b6d4', // cyan
  eligibility_criteria: '#ef4444', // red
  scholarship_level: '#eab308', // gold
  procedure: '#14b8a6', // teal
  scholarship: '#6366f1', // indigo
  limit: '#f97316', // orange
  circular_relation: '#f59e0b', // amber
  Entity: '#64748b',
}

function getNodeColor(type?: string): string {
  if (!type) return '#3b82f6'
  const t = type.toLowerCase()
  for (const [key, val] of Object.entries(TYPE_COLORS)) {
    if (t.includes(key)) return val
  }
  return '#3b82f6'
}

export const MappingVisualGraph: React.FC<MappingVisualGraphProps> = ({ request }) => {
  const canvasRef = useRef<HTMLCanvasElement | null>(null)
  const nodesRef = useRef<VisualNode[]>([])
  const linksRef = useRef<VisualLink[]>([])
  const transformRef = useRef({ x: 0, y: 0, scale: 1 })
  const isDraggingCanvasRef = useRef(false)
  const draggedNodeRef = useRef<VisualNode | null>(null)
  const dragStartPosRef = useRef({ x: 0, y: 0 })
  const hoveredNodeRef = useRef<VisualNode | null>(null)

  const [hoveredNode, setHoveredNode] = useState<VisualNode | null>(null)
  const [tooltipPos, setTooltipPos] = useState<{ x: number; y: number } | null>(null)
  const [selectedNode, setSelectedNode] = useState<VisualNode | null>(null)

  // ONLY TOP 1 CANDIDATE (User requirement: Trong mapping chỉ chọn top 1 trong top k để visualize)
  const candidates = request.candidates || []
  const top1Candidate: MapCandidate | null = candidates.length > 0 ? candidates[0] : null

  // Fetch model nodes & relations, then build the orderly Model-based Graph (NO keyword/invariant nodes)
  useEffect(() => {
    let isCancelled = false

    const buildGraph = async () => {
      let modelNodes: GraphNode[] = []
      let modelRelations: GraphRelation[] = []

      try {
        const [nodeRes, relRes] = await Promise.all([
          getGraphNodes('Active'),
          getGraphRelations(),
        ])
        modelNodes = nodeRes.nodes || []
        modelRelations = (relRes.relations || []).filter((r) => r.state !== 'Retired')
      } catch (err) {
        console.warn('Failed to fetch full model graph for mapping tracing', err)
      }

      if (isCancelled) return

      const canvasH = canvasRef.current ? canvasRef.current.height : 540
      const cy = canvasH / 2

      const newNodes: VisualNode[] = []
      const newLinks: VisualLink[] = []

      // Stage 1: Input Query Node (Left Column)
      const queryNode: VisualNode = {
        id: 'query_root',
        kind: 'query',
        name: request.input.length > 36 ? request.input.slice(0, 34) + '...' : request.input,
        subtext: 'Input Query',
        x: 170,
        y: cy,
        radius: 34,
        color: '#06b6d4',
      }
      newNodes.push(queryNode)

      if (top1Candidate) {
        const score = top1Candidate.score || 0
        const isHighMatch = score >= 0.75
        const top1Id = top1Candidate.node_id || top1Candidate.id || 'cand_top1'

        // Match with graph node data
        const matchedModelNode = modelNodes.find(
          (n) => n.id === top1Id || n.name.trim().toLowerCase() === top1Candidate.name.trim().toLowerCase()
        )

        const top1Type = matchedModelNode?.type || top1Candidate.type || 'scholarship'
        const nodeA_Name = top1Candidate.name

        // Check if query mentions a second node B in the model
        // Sort other model nodes by length descending so specific names take precedence
        const inputLower = request.input.toLowerCase()
        const otherModelNodes = modelNodes.filter(
          (n) => n.name.trim().toLowerCase() !== nodeA_Name.trim().toLowerCase()
        )
        const sortedOtherNodes = [...otherModelNodes].sort((a, b) => b.name.length - a.name.length)

        let nodeB_Model: GraphNode | null = null
        for (const mn of sortedOtherNodes) {
          const mName = mn.name.toLowerCase().trim()
          if (mName.length >= 4 && inputLower.includes(mName)) {
            nodeB_Model = mn
            break
          }
          // Check significant token overlap
          const words = mName.split(/\s+/).filter((w) => w.length > 2)
          if (words.length >= 2) {
            const matchedWords = words.filter((w) => inputLower.includes(w))
            if (matchedWords.length >= 2 && matchedWords.length / words.length >= 0.7) {
              nodeB_Model = mn
              break
            }
          }
        }

        // Check graph path between node A and node B if node B is detected
        interface PathStep {
          fromNode: string
          toNode: string
          relType: string
          isOutgoing: boolean
        }

        let pathAB: PathStep[] | null = null

        if (nodeB_Model) {
          // BFS Shortest Path between nodeA and nodeB in modelRelations
          interface BFSState {
            nodeName: string
            path: PathStep[]
          }
          const queue: BFSState[] = [{ nodeName: nodeA_Name.toLowerCase().trim(), path: [] }]
          const visited = new Set<string>([nodeA_Name.toLowerCase().trim()])
          const targetName = nodeB_Model.name.toLowerCase().trim()

          while (queue.length > 0) {
            const current = queue.shift()!
            if (current.nodeName === targetName) {
              pathAB = current.path
              break
            }

            for (const r of modelRelations) {
              const s = (r.source_name || '').toLowerCase().trim()
              const t = (r.target_name || '').toLowerCase().trim()
              if (!s || !t) continue

              if (s === current.nodeName && !visited.has(t)) {
                visited.add(t)
                queue.push({
                  nodeName: t,
                  path: [...current.path, { fromNode: s, toNode: t, relType: r.type, isOutgoing: true }],
                })
              } else if (t === current.nodeName && !visited.has(s)) {
                visited.add(s)
                queue.push({
                  nodeName: s,
                  path: [...current.path, { fromNode: t, toNode: s, relType: r.type, isOutgoing: false }],
                })
              }
            }
          }
        }

        if (pathAB && pathAB.length > 0 && nodeB_Model) {
          // SCENARIO 1: PATH DETECTED FROM NODE A TO NODE B
          // Visualize the linear chain path from Node A to Node B
          const pathNodeNames: string[] = [nodeA_Name.toLowerCase().trim()]
          pathAB.forEach((step) => {
            pathNodeNames.push(step.toNode.toLowerCase().trim())
          })

          const totalPathNodes = pathNodeNames.length
          const startX = 460
          const endX = 1040
          const stepX = (endX - startX) / Math.max(totalPathNodes - 1, 1)

          const pathVisualNodes: VisualNode[] = []

          pathNodeNames.forEach((pName, idx) => {
            const mNode = modelNodes.find((n) => n.name.toLowerCase().trim() === pName)
            const pType = mNode?.type || 'Entity'
            const isStart = idx === 0
            const isEnd = idx === totalPathNodes - 1
            const pId = mNode?.id || `path_node_${idx}`
            const pColor = isStart ? (isHighMatch ? '#10b981' : '#60a5fa') : isEnd ? '#ec4899' : getNodeColor(pType)

            const vNode: VisualNode = {
              id: pId,
              kind: isStart ? 'top1_model_node' : 'path_model_node',
              name: mNode?.name || pName,
              type: pType,
              subtext: isStart
                ? `Node A (Top 1) · ${(score * 100).toFixed(1)}%`
                : isEnd
                ? 'Node B (Target Query Node)'
                : `Path Step ${idx}`,
              x: startX + idx * stepX,
              y: cy,
              radius: isStart || isEnd ? 34 : 26,
              color: pColor,
              score: isStart ? score : undefined,
              candidateData: isStart ? top1Candidate : undefined,
              graphNodeData: mNode,
              isPathEnd: isEnd,
            }
            pathVisualNodes.push(vNode)
            newNodes.push(vNode)
          })

          // Link Query -> Node A
          newLinks.push({
            source: queryNode,
            target: pathVisualNodes[0],
            label: `Top 1 Semantic Match ${(score * 100).toFixed(0)}%`,
            weight: 2.2,
            color: isHighMatch ? 'rgba(16, 185, 129, 0.85)' : 'rgba(96, 165, 250, 0.7)',
          })

          // Links along the path from Node A to Node B
          pathAB.forEach((step, idx) => {
            const srcVNode = pathVisualNodes[idx]
            const tgtVNode = pathVisualNodes[idx + 1]
            if (srcVNode && tgtVNode) {
              if (step.isOutgoing) {
                newLinks.push({
                  source: srcVNode,
                  target: tgtVNode,
                  label: step.relType,
                  weight: 2,
                  color: 'rgba(245, 158, 11, 0.85)',
                })
              } else {
                newLinks.push({
                  source: tgtVNode,
                  target: srcVNode,
                  label: step.relType,
                  weight: 2,
                  color: 'rgba(139, 92, 246, 0.85)',
                })
              }
            }
          })
        } else {
          // SCENARIO 2: SINGLE TOP 1 NODE VISUALIZATION -> CONNECTED GRAPH
          const top1Node: VisualNode = {
            id: top1Id,
            kind: 'top1_model_node',
            name: top1Candidate.name,
            type: top1Type,
            subtext: `Top 1 · ${(score * 100).toFixed(1)}% match`,
            x: 520,
            y: cy,
            radius: 38,
            color: isHighMatch ? '#10b981' : '#60a5fa',
            score,
            candidateData: top1Candidate,
            graphNodeData: matchedModelNode,
          }
          newNodes.push(top1Node)

          // Query -> Top 1 Model Node Link
          newLinks.push({
            source: queryNode,
            target: top1Node,
            label: `semantic similarity ${(score * 100).toFixed(0)}%`,
            weight: Math.max(1, score * 2.5),
            color: isHighMatch ? 'rgba(16, 185, 129, 0.8)' : 'rgba(96, 165, 250, 0.6)',
          })

          // Find 1-hop connected relations in the model graph for this top-1 node
          const top1Names = [top1Candidate.name.toLowerCase().trim()]
          if (matchedModelNode) {
            top1Names.push(matchedModelNode.name.toLowerCase().trim())
          }

          const connectedRels = modelRelations.filter((r) => {
            const sName = (r.source_name || '').toLowerCase().trim()
            const tName = (r.target_name || '').toLowerCase().trim()
            const isSrc =
              r.source === top1Id ||
              (matchedModelNode && r.source === matchedModelNode.id) ||
              top1Names.includes(sName)
            const isTgt =
              r.target === top1Id ||
              (matchedModelNode && r.target === matchedModelNode.id) ||
              top1Names.includes(tName)
            return isSrc || isTgt
          })

          interface ConnectedTarget {
            nodeId: string
            nodeName: string
            relType: string
            isOutgoing: boolean
            modelNode?: GraphNode
          }

          const connectedTargetsMap = new Map<string, ConnectedTarget>()

          connectedRels.forEach((r) => {
            const sName = (r.source_name || '').toLowerCase().trim()
            const isSrc =
              r.source === top1Id ||
              (matchedModelNode && r.source === matchedModelNode.id) ||
              top1Names.includes(sName)

            const otherId = isSrc ? r.target : r.source
            const otherName = isSrc ? r.target_name : r.source_name
            if (!otherId || !otherName) return

            const otherModelNode = modelNodes.find(
              (n) =>
                n.id === otherId ||
                n.name.trim().toLowerCase() === otherName.trim().toLowerCase()
            )

            if (!connectedTargetsMap.has(otherName)) {
              connectedTargetsMap.set(otherName, {
                nodeId: otherId,
                nodeName: otherName,
                relType: r.type,
                isOutgoing: isSrc,
                modelNode: otherModelNode,
              })
            }
          })

          const connectedList = Array.from(connectedTargetsMap.values()).slice(0, 5)

          if (connectedList.length > 0) {
            const totalConnected = connectedList.length
            const gapY = Math.min(85, (canvasH - 120) / Math.max(totalConnected, 1))
            const startY = cy - ((totalConnected - 1) * gapY) / 2

            connectedList.forEach((item, idx) => {
              const mNode = item.modelNode
              const nodeType = mNode?.type || 'Entity'
              const nodeY = startY + idx * gapY

              const connNode: VisualNode = {
                id: `conn_${item.nodeId}_${idx}`,
                kind: 'connected_model_node',
                name: item.nodeName,
                type: nodeType,
                subtext: `Model ${nodeType}`,
                x: 880,
                y: nodeY,
                radius: 26,
                color: getNodeColor(nodeType),
                graphNodeData: mNode,
              }
              newNodes.push(connNode)

              // Direct Link with relation name written on edge
              if (item.isOutgoing) {
                newLinks.push({
                  source: top1Node,
                  target: connNode,
                  label: item.relType,
                  weight: 1.5,
                  color: 'rgba(245, 158, 11, 0.65)',
                })
              } else {
                newLinks.push({
                  source: connNode,
                  target: top1Node,
                  label: item.relType,
                  weight: 1.5,
                  color: 'rgba(139, 92, 246, 0.65)',
                })
              }
            })
          }
        }
      } else {
        // No match found placeholder node
        const noMatchNode: VisualNode = {
          id: 'no_match_top1',
          kind: 'top1_model_node',
          name: 'No Model Match Found',
          subtext: 'Score < 0.75 threshold',
          x: 520,
          y: cy,
          radius: 36,
          color: '#ef4444',
        }
        newNodes.push(noMatchNode)
        newLinks.push({
          source: queryNode,
          target: noMatchNode,
          label: 'below threshold',
          weight: 0.5,
          color: 'rgba(239, 68, 68, 0.4)',
        })
      }

      nodesRef.current = newNodes
      linksRef.current = newLinks
      renderCanvas()
    }

    buildGraph()

    return () => {
      isCancelled = true
    }
  }, [request, top1Candidate])

  // Deterministic Orderly Canvas Renderer
  const renderCanvas = () => {
    const canvas = canvasRef.current
    if (!canvas) return
    const ctx = canvas.getContext('2d')
    if (!ctx) return

    // Handle HiDPI / Retina displays so canvas doesn't blur or distort
    const dpr = window.devicePixelRatio || 1
    const rect = canvas.getBoundingClientRect()
    const displayW = Math.round(rect.width || 1150)
    const displayH = Math.round(rect.height || 540)

    if (canvas.width !== Math.round(displayW * dpr) || canvas.height !== Math.round(displayH * dpr)) {
      canvas.width = Math.round(displayW * dpr)
      canvas.height = Math.round(displayH * dpr)
    }

    const height = displayH
    const nodes = nodesRef.current
    const links = linksRef.current

    ctx.setTransform(1, 0, 0, 1, 0, 0)
    ctx.clearRect(0, 0, canvas.width, canvas.height)

    ctx.save()
    ctx.scale(dpr, dpr)
    ctx.translate(transformRef.current.x, transformRef.current.y)
    ctx.scale(transformRef.current.scale, transformRef.current.scale)

    const hovered = hoveredNodeRef.current
    const selected = selectedNode

    // 1. Orderly Stage Background Guidelines
    const hasPath = nodes.some((n) => n.kind === 'path_model_node' || n.isPathEnd)
    ctx.save()
    ctx.strokeStyle = 'rgba(255, 255, 255, 0.05)'
    ctx.setLineDash([4, 6])
    ctx.beginPath()
    ctx.moveTo(340, 25)
    ctx.lineTo(340, height - 25)
    if (!hasPath) {
      ctx.moveTo(700, 25)
      ctx.lineTo(700, height - 25)
    }
    ctx.stroke()

    ctx.font = '10px JetBrains Mono, monospace'
    ctx.fillStyle = 'rgba(255, 255, 255, 0.28)'
    ctx.textAlign = 'center'
    ctx.fillText('STAGE 1: INPUT QUERY', 170, 22)
    if (hasPath) {
      ctx.fillText('STAGE 2: DISCOVERED GRAPH PATH FROM NODE A TO NODE B', 720, 22)
    } else {
      ctx.fillText('STAGE 2: TOP 1 MATCHED MODEL NODE', 520, 22)
      ctx.fillText('STAGE 3: CONNECTED MODEL GRAPH', 880, 22)
    }
    ctx.restore()

    // 2. Draw Directed Curved Links
    for (const link of links) {
      const src = link.source
      const tgt = link.target
      if (!src || !tgt) continue

      const isHighlighted =
        (hovered && (hovered.id === src.id || hovered.id === tgt.id)) ||
        (selected && (selected.id === src.id || selected.id === tgt.id))

      ctx.strokeStyle = isHighlighted ? '#ffffff' : link.color || 'rgba(255, 255, 255, 0.22)'
      ctx.lineWidth = isHighlighted ? 2.5 : Math.max(1.4, link.weight * 1.8)

      // Smooth Bezier Curve
      const dx = tgt.x - src.x
      const cp1x = src.x + dx * 0.45
      const cp1y = src.y
      const cp2x = src.x + dx * 0.55
      const cp2y = tgt.y

      ctx.beginPath()
      ctx.moveTo(src.x, src.y)
      ctx.bezierCurveTo(cp1x, cp1y, cp2x, cp2y, tgt.x, tgt.y)
      ctx.stroke()

      // Arrow head at target
      const angle = Math.atan2(tgt.y - cp2y, tgt.x - cp2x)
      const arrowDist = tgt.radius + 4
      const arrowX = tgt.x - Math.cos(angle) * arrowDist
      const arrowY = tgt.y - Math.sin(angle) * arrowDist

      ctx.fillStyle = ctx.strokeStyle
      ctx.beginPath()
      ctx.moveTo(arrowX, arrowY)
      ctx.lineTo(arrowX - 7 * Math.cos(angle - Math.PI / 6), arrowY - 7 * Math.sin(angle - Math.PI / 6))
      ctx.lineTo(arrowX - 7 * Math.cos(angle + Math.PI / 6), arrowY - 7 * Math.sin(angle + Math.PI / 6))
      ctx.closePath()
      ctx.fill()

      // Link Label Pill directly on the edge
      if (link.label) {
        const midX = (src.x + tgt.x) / 2
        const midY = (src.y + tgt.y) / 2
        ctx.font = 'bold 9px JetBrains Mono, monospace'
        const tw = ctx.measureText(link.label).width
        const pillW = tw + 12
        const pillH = 18

        ctx.save()
        ctx.fillStyle = isHighlighted ? '#1e293b' : '#0b1120'
        ctx.strokeStyle = isHighlighted ? '#ffffff' : link.color || 'rgba(245, 158, 11, 0.5)'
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

    // 3. Draw Nodes
    for (const n of nodes) {
      const isHovered = hovered?.id === n.id
      const isSelected = selected?.id === n.id

      // Glow on highlight or top match
      if (isHovered || isSelected || n.kind === 'top1_model_node') {
        ctx.save()
        ctx.beginPath()
        ctx.arc(n.x, n.y, n.radius + 8, 0, 2 * Math.PI)
        ctx.fillStyle = isSelected
          ? 'rgba(59, 130, 246, 0.4)'
          : isHovered
          ? 'rgba(255, 255, 255, 0.22)'
          : 'rgba(16, 185, 129, 0.25)'
        ctx.fill()
        ctx.restore()
      }

      // Circular Node Body
      ctx.beginPath()
      ctx.arc(n.x, n.y, n.radius, 0, 2 * Math.PI)
      ctx.fillStyle = '#0f172a'
      ctx.fill()
      ctx.lineWidth = isSelected ? 3.5 : isHovered ? 3 : n.kind === 'top1_model_node' ? 3 : 2.2
      ctx.strokeStyle = n.color
      ctx.stroke()

      // Center Icon dot
      ctx.beginPath()
      ctx.arc(
        n.x,
        n.y,
        n.kind === 'top1_model_node' ? 9 : n.kind === 'query' ? 7 : 5,
        0,
        2 * Math.PI
      )
      ctx.fillStyle = n.color
      ctx.fill()

      // Label below
      ctx.font =
        n.kind === 'top1_model_node' || n.kind === 'query'
          ? 'bold 11px Plus Jakarta Sans, sans-serif'
          : '600 10px Plus Jakarta Sans, sans-serif'
      ctx.fillStyle = isSelected ? '#ffffff' : '#f1f5f9'
      ctx.textAlign = 'center'
      ctx.textBaseline = 'top'

      const displayName = n.name.length > 22 ? n.name.slice(0, 20) + '...' : n.name
      ctx.fillText(displayName, n.x, n.y + n.radius + 5)

      // Subtext
      if (n.subtext) {
        ctx.font = 'bold 8.5px JetBrains Mono, monospace'
        ctx.fillStyle = n.color
        ctx.fillText(n.subtext, n.x, n.y + n.radius + 20)
      }
    }

    ctx.restore()
  }

  // Mouse Handlers: Dragging and Zooming
  const handleMouseDown = (e: React.MouseEvent<HTMLCanvasElement>) => {
    const canvas = canvasRef.current
    if (!canvas) return
    const rect = canvas.getBoundingClientRect()
    const mouseX = (e.clientX - rect.left - transformRef.current.x) / transformRef.current.scale
    const mouseY = (e.clientY - rect.top - transformRef.current.y) / transformRef.current.scale

    for (let i = nodesRef.current.length - 1; i >= 0; i--) {
      const n = nodesRef.current[i]
      const dx = mouseX - n.x
      const dy = mouseY - n.y
      if (dx * dx + dy * dy <= n.radius * n.radius) {
        draggedNodeRef.current = n
        setSelectedNode(n)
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
      setTooltipPos(null)
      renderCanvas()
      return
    }

    if (isDraggingCanvasRef.current) {
      const dx = e.clientX - dragStartPosRef.current.x
      const dy = e.clientY - dragStartPosRef.current.y
      transformRef.current.x += dx
      transformRef.current.y += dy
      dragStartPosRef.current = { x: e.clientX, y: e.clientY }
      setTooltipPos(null)
      renderCanvas()
      return
    }

    let hovered: VisualNode | null = null
    for (let i = nodesRef.current.length - 1; i >= 0; i--) {
      const n = nodesRef.current[i]
      const dx = mouseX - n.x
      const dy = mouseY - n.y
      if (dx * dx + dy * dy <= n.radius * n.radius) {
        hovered = n
        break
      }
    }

    hoveredNodeRef.current = hovered
    setHoveredNode(hovered)

    if (hovered) {
      canvas.style.cursor = 'pointer'
      setTooltipPos({ x: e.clientX - rect.left + 16, y: e.clientY - rect.top + 16 })
    } else {
      canvas.style.cursor = isDraggingCanvasRef.current ? 'grabbing' : 'default'
      setTooltipPos(null)
    }
    renderCanvas()
  }

  const handleMouseUp = () => {
    draggedNodeRef.current = null
    isDraggingCanvasRef.current = false
    renderCanvas()
  }

  const handleZoom = (delta: number) => {
    const newScale = Math.min(Math.max(transformRef.current.scale + delta, 0.4), 2.5)
    transformRef.current.scale = newScale
    renderCanvas()
  }

  const resetView = () => {
    transformRef.current = { x: 0, y: 0, scale: 1 }
    renderCanvas()
  }

  return (
    <div style={{ position: 'relative', width: '100%', height: '540px', background: '#070b14', borderRadius: 8, overflow: 'hidden', border: '1px solid var(--border)' }}>
      <canvas
        ref={canvasRef}
        width={1150}
        height={540}
        style={{ width: '100%', height: '100%', display: 'block' }}
        onMouseDown={handleMouseDown}
        onMouseMove={handleMouseMove}
        onMouseUp={handleMouseUp}
      />

      {/* Floating Toolbar */}
      <div
        style={{
          position: 'absolute',
          top: '0.875rem',
          left: '0.875rem',
          display: 'flex',
          gap: '0.4rem',
          background: 'rgba(15, 23, 42, 0.92)',
          padding: '0.35rem 0.6rem',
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
          <ZoomIn size={14} />
        </button>
        <button
          className="btn btn-secondary btn-sm"
          style={{ padding: '0.2rem 0.45rem' }}
          title="Zoom Out"
          onClick={() => handleZoom(-0.15)}
        >
          <ZoomOut size={14} />
        </button>
        <button
          className="btn btn-secondary btn-sm"
          style={{ padding: '0.2rem 0.45rem' }}
          title="Center View"
          onClick={resetView}
        >
          <Minimize2 size={14} /> Center
        </button>
        <span style={{ borderLeft: '1px solid var(--border)', margin: '0 0.25rem' }} />
        <span style={{ fontSize: '0.75rem', color: '#10b981', fontWeight: 600, display: 'flex', alignItems: 'center', gap: '0.3rem' }}>
          <Award size={14} color="#10b981" /> Top 1 Model Node Visualization (Theo thứ tự phân tầng mô hình)
        </span>
      </div>

      {/* Legend */}
      <div
        style={{
          position: 'absolute',
          bottom: '0.875rem',
          left: '0.875rem',
          background: 'rgba(15, 23, 42, 0.92)',
          padding: '0.5rem 0.75rem',
          borderRadius: 8,
          backdropFilter: 'blur(8px)',
          border: '1px solid var(--border)',
          display: 'flex',
          flexWrap: 'wrap',
          gap: '0.75rem',
          fontSize: '0.75rem',
          zIndex: 10,
        }}
      >
        <div style={{ display: 'flex', alignItems: 'center', gap: '0.35rem' }}>
          <span style={{ width: 10, height: 10, borderRadius: '50%', background: '#06b6d4' }} />
          <span style={{ color: '#06b6d4', fontWeight: 600 }}>Input Query</span>
        </div>
        <div style={{ display: 'flex', alignItems: 'center', gap: '0.35rem' }}>
          <span style={{ width: 12, height: 12, borderRadius: '50%', background: '#10b981' }} />
          <span style={{ color: '#10b981', fontWeight: 700 }}>Top 1 Matched Model Node</span>
        </div>
        <div style={{ display: 'flex', alignItems: 'center', gap: '0.35rem' }}>
          <span style={{ width: 14, height: 2, background: '#f59e0b' }} />
          <span style={{ color: '#fde68a', fontWeight: 600 }}>Relation Edge (nhãn trên cạnh)</span>
        </div>
        <div style={{ display: 'flex', alignItems: 'center', gap: '0.35rem' }}>
          <span style={{ width: 12, height: 12, borderRadius: '50%', background: '#ec4899' }} />
          <span style={{ color: '#ec4899', fontWeight: 600 }}>Target Node B (nếu xác định 2 node)</span>
        </div>
        <div style={{ display: 'flex', alignItems: 'center', gap: '0.35rem' }}>
          <span style={{ width: 9, height: 9, borderRadius: '50%', background: '#8b5cf6' }} />
          <span style={{ color: 'var(--text-muted)' }}>Connected Model Entities</span>
        </div>
      </div>

      {/* Hover Tooltip */}
      {hoveredNode && tooltipPos && (
        <div
          style={{
            position: 'absolute',
            left: `${Math.min(tooltipPos.x, 780)}px`,
            top: `${Math.min(tooltipPos.y, 360)}px`,
            maxWidth: '360px',
            background: 'rgba(11, 15, 25, 0.96)',
            border: `1.5px solid ${hoveredNode.color}`,
            borderRadius: 8,
            padding: '0.75rem 0.875rem',
            boxShadow: '0 12px 32px rgba(0, 0, 0, 0.65)',
            backdropFilter: 'blur(12px)',
            pointerEvents: 'none',
            zIndex: 30,
          }}
        >
          <div className="flex-between" style={{ marginBottom: '0.25rem' }}>
            <span
              className="badge"
              style={{
                background: hoveredNode.color + '22',
                color: hoveredNode.color,
                border: `1px solid ${hoveredNode.color}55`,
              }}
            >
              {hoveredNode.type ? hoveredNode.type.toUpperCase() : hoveredNode.kind.toUpperCase()}
            </span>
            {hoveredNode.score !== undefined && (
              <span className="badge badge-green">Score: {(hoveredNode.score * 100).toFixed(1)}%</span>
            )}
          </div>

          <div style={{ fontSize: '0.95rem', fontWeight: 700, color: '#f1f5f9', marginBottom: '0.3rem' }}>
            {hoveredNode.name}
          </div>

          {hoveredNode.candidateData?.scores && (
            <div
              style={{
                display: 'grid',
                gridTemplateColumns: 'repeat(4, 1fr)',
                gap: '0.3rem',
                fontSize: '0.7rem',
                textAlign: 'center',
                marginTop: '0.4rem',
                background: 'rgba(255, 255, 255, 0.04)',
                padding: '0.35rem',
                borderRadius: 4,
              }}
            >
              <div>
                <span style={{ color: 'var(--text-dim)' }}>Sem</span>
                <div style={{ color: '#60a5fa', fontWeight: 600 }}>
                  {((hoveredNode.candidateData.scores.semantics || 0) * 100).toFixed(0)}%
                </div>
              </div>
              <div>
                <span style={{ color: 'var(--text-dim)' }}>Facts</span>
                <div style={{ color: '#34d399', fontWeight: 600 }}>
                  {((hoveredNode.candidateData.scores.facts || 0) * 100).toFixed(0)}%
                </div>
              </div>
              <div>
                <span style={{ color: 'var(--text-dim)' }}>Key</span>
                <div style={{ color: '#fbbf24', fontWeight: 600 }}>
                  {((hoveredNode.candidateData.scores.keywords || 0) * 100).toFixed(0)}%
                </div>
              </div>
              <div>
                <span style={{ color: 'var(--text-dim)' }}>Inv</span>
                <div style={{ color: '#c084fc', fontWeight: 600 }}>
                  {((hoveredNode.candidateData.scores.invariants || 0) * 100).toFixed(0)}%
                </div>
              </div>
            </div>
          )}

          {hoveredNode.graphNodeData?.facts && hoveredNode.graphNodeData.facts.length > 0 && (
            <div style={{ marginTop: '0.4rem', fontSize: '0.75rem', color: 'var(--text-muted)' }}>
              • {hoveredNode.graphNodeData.facts[0]}
            </div>
          )}
        </div>
      )}

      {/* Selected Node Drawer */}
      {selectedNode && (
        <div
          style={{
            position: 'absolute',
            top: '0.75rem',
            right: '0.75rem',
            bottom: '0.75rem',
            width: '350px',
            background: 'rgba(15, 23, 42, 0.96)',
            borderRadius: 8,
            border: '1px solid var(--border)',
            boxShadow: '0 12px 32px rgba(0, 0, 0, 0.5)',
            backdropFilter: 'blur(12px)',
            display: 'flex',
            flexDirection: 'column',
            zIndex: 20,
          }}
        >
          <div
            style={{
              padding: '0.875rem',
              borderBottom: '1px solid var(--border)',
              display: 'flex',
              justifyContent: 'space-between',
              alignItems: 'center',
            }}
          >
            <span
              className="badge"
              style={{
                background: selectedNode.color + '22',
                color: selectedNode.color,
                border: `1px solid ${selectedNode.color}55`,
              }}
            >
              {selectedNode.type ? selectedNode.type.toUpperCase() : selectedNode.kind.toUpperCase()}
            </span>
            <button
              className="btn btn-secondary btn-sm"
              style={{ padding: '0.2rem 0.4rem' }}
              onClick={() => setSelectedNode(null)}
            >
              <X size={14} />
            </button>
          </div>

          <div style={{ padding: '0.875rem', overflowY: 'auto', flex: 1 }}>
            <h4 style={{ fontSize: '1.05rem', fontWeight: 700, color: '#f1f5f9', marginBottom: '0.4rem' }}>
              {selectedNode.name}
            </h4>
            <div style={{ fontSize: '0.75rem', fontFamily: 'var(--font-mono)', color: 'var(--text-dim)', marginBottom: '0.75rem' }}>
              ID: {selectedNode.id}
            </div>

            {selectedNode.candidateData && (
              <div>
                {selectedNode.score !== undefined && (
                  <div style={{ marginBottom: '0.75rem' }}>
                    <div className="flex-between">
                      <span style={{ fontSize: '0.75rem', color: 'var(--text-muted)' }}>Top 1 Match Score</span>
                      <span style={{ fontWeight: 700, color: '#10b981' }}>{(selectedNode.score * 100).toFixed(1)}%</span>
                    </div>
                  </div>
                )}

                {selectedNode.candidateData.scores && (
                  <div style={{ marginBottom: '1rem' }}>
                    <span style={{ fontSize: '0.75rem', color: 'var(--text-muted)', fontWeight: 600 }}>4-Signal Weights</span>
                    <div style={{ display: 'flex', flexDirection: 'column', gap: '0.35rem', marginTop: '0.35rem' }}>
                      <div className="flex-between" style={{ fontSize: '0.75rem' }}>
                        <span>Semantics (Embedding)</span>
                        <strong style={{ color: '#60a5fa' }}>
                          {((selectedNode.candidateData.scores.semantics || 0) * 100).toFixed(1)}%
                        </strong>
                      </div>
                      <div className="flex-between" style={{ fontSize: '0.75rem' }}>
                        <span>Facts Overlap</span>
                        <strong style={{ color: '#34d399' }}>
                          {((selectedNode.candidateData.scores.facts || 0) * 100).toFixed(1)}%
                        </strong>
                      </div>
                      <div className="flex-between" style={{ fontSize: '0.75rem' }}>
                        <span>Keywords Match</span>
                        <strong style={{ color: '#fbbf24' }}>
                          {((selectedNode.candidateData.scores.keywords || 0) * 100).toFixed(1)}%
                        </strong>
                      </div>
                      <div className="flex-between" style={{ fontSize: '0.75rem' }}>
                        <span>Invariants Match</span>
                        <strong style={{ color: '#c084fc' }}>
                          {((selectedNode.candidateData.scores.invariants || 0) * 100).toFixed(1)}%
                        </strong>
                      </div>
                    </div>
                  </div>
                )}
              </div>
            )}

            {/* Model Node Attributes */}
            {selectedNode.graphNodeData && (
              <div style={{ borderTop: '1px solid var(--border)', paddingTop: '0.75rem', marginTop: '0.75rem' }}>
                <div style={{ fontSize: '0.75rem', color: 'var(--text-muted)', fontWeight: 600, marginBottom: '0.35rem' }}>
                  Model Node Attributes:
                </div>
                {selectedNode.graphNodeData.facts && selectedNode.graphNodeData.facts.length > 0 && (
                  <div style={{ marginBottom: '0.5rem' }}>
                    <div style={{ fontSize: '0.7rem', color: 'var(--text-dim)' }}>Grounding Facts:</div>
                    {selectedNode.graphNodeData.facts.map((f, fi) => (
                      <div key={fi} style={{ fontSize: '0.75rem', color: 'var(--text-main)', marginTop: '0.2rem' }}>
                        • {f}
                      </div>
                    ))}
                  </div>
                )}

                {selectedNode.graphNodeData.invariants && selectedNode.graphNodeData.invariants.length > 0 && (
                  <div style={{ marginBottom: '0.5rem' }}>
                    <div style={{ fontSize: '0.7rem', color: 'var(--text-dim)' }}>Model Invariants:</div>
                    {selectedNode.graphNodeData.invariants.map((inv, ii) => (
                      <div key={ii} style={{ fontSize: '0.75rem', color: '#c084fc', marginTop: '0.2rem' }}>
                        • {inv}
                      </div>
                    ))}
                  </div>
                )}

                {selectedNode.graphNodeData.keywords && selectedNode.graphNodeData.keywords.length > 0 && (
                  <div>
                    <div style={{ fontSize: '0.7rem', color: 'var(--text-dim)', marginBottom: '0.2rem' }}>Model Keywords:</div>
                    <div style={{ display: 'flex', flexWrap: 'wrap', gap: '0.25rem' }}>
                      {selectedNode.graphNodeData.keywords.map((k, ki) => (
                        <span key={ki} className="tag-pill" style={{ fontSize: '0.7rem' }}>
                          {k}
                        </span>
                      ))}
                    </div>
                  </div>
                )}
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  )
}
