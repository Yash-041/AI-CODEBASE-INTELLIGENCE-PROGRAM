import {
  Background, BackgroundVariant, BaseEdge, Controls, getSmoothStepPath, Handle, MarkerType, MiniMap, Position,
  ReactFlow, ReactFlowProvider, useReactFlow, type Edge, type EdgeProps, type Node, type NodeProps,
} from '@xyflow/react'
import '@xyflow/react/dist/style.css'
import { memo, useEffect, useMemo, useRef, useState } from 'react'
import type { MapEdge, MapNode } from './api'
import { boxClass, edgeId, kindText, LAYERS, linkLook, linkText, plural } from './format'
import { BoxFace } from './icons'
import { useMoved } from './useMoved'
import { draw, labeller, labelSpot, layout, roundedPath, SMALL, type Layout, type Line } from './mapLayout'

export type Selection = { node: string } | { source: string; target: string } | null

interface Props {
  nodes: MapNode[]
  edges: MapEdge[]
  selection: Selection
  lit: Set<string> | null // everything else is dimmed
  litEdges: Set<string> | null
  center: string | null
  moving: boolean // light runs along the lines
  onSelect: (selection: Selection) => void
  onToggle: (id: string) => void
}

type BoxData = { node: MapNode; dim: boolean; small: boolean; onToggle: (id: string) => void }

const Box = memo(function Box({ data, selected }: NodeProps<Node<BoxData>>) {
  const { node, dim, small, onToggle } = data
  return (
    <div className={`${boxClass(node, small)}${selected ? ' selected' : ''}${dim ? ' dim' : ''}`}>
      <Handle type="target" position={Position.Left} isConnectable={false} />
      <BoxFace node={node} small={small} />
      {node.can_open && (
        <button
          className="nodrag"
          aria-label={`${node.open ? 'Close' : 'Open'} ${node.label}`}
          aria-expanded={node.open}
          onClick={(event) => {
            event.stopPropagation()
            onToggle(node.id)
          }}
        >
          {node.open ? '−' : '+'}
        </button>
      )}
      <Handle type="source" position={Position.Right} isConnectable={false} />
    </div>
  )
})

// Without a path the line finds its own way, because one of its boxes has been moved. It then leaves and
// arrives where it did before, given from the middle of the side, and turns where few others do.
type LineData = { path?: string; label?: { x: number; y: number }; twoWay: boolean; from: number; to: number; turn: number }

const Arrow = memo(function Arrow(props: EdgeProps<Edge<LineData>>) {
  const { data, label, markerStart, markerEnd, interactionWidth } = props
  const [path, x, y] = getSmoothStepPath({
    ...props, borderRadius: 10, sourceY: props.sourceY + data!.from, targetY: props.targetY + data!.to,
    stepPosition: 0.25 + data!.turn * 0.5, offset: 16 + data!.turn * 48,
  })
  const way = data!.path ?? path
  return (
    <>
      {/* Light that runs from the source to the target, under the label */}
      <path className="pulse" d={way} />
      {data!.twoWay && <path className="pulse back" d={way} />}
      <BaseEdge
        path={way}
        markerStart={markerStart}
        markerEnd={markerEnd}
        interactionWidth={interactionWidth}
        label={label}
        labelX={data!.path ? data!.label?.x : x}
        labelY={data!.path ? data!.label?.y : y}
        labelBgPadding={[7, 3]}
        labelBgBorderRadius={9}
      />
    </>
  )
})
const EMPTY = { nodes: [], lines: [], boxes: new Map(), routes: new Map(), label: () => '' }
const nodeTypes = { box: Box }
const edgeTypes = { arrow: Arrow }

export function ArchitectureCanvas(props: Props) {
  return (
    <ReactFlowProvider>
      <Canvas {...props} />
    </ReactFlowProvider>
  )
}

function Canvas({ nodes: wantedNodes, edges: wantedEdges, selection, lit, litEdges, center, moving, onSelect, onToggle }: Props) {
  const flow = useReactFlow()
  const [hovered, setHovered] = useState<{ node: MapNode; x: number; y: number } | null>(null)
  const [hoveredEdge, setHoveredEdge] = useState<{ id: string; x: number; y: number } | null>(null)
  // The last finished drawing stays on screen while the next one is worked out.
  const [drawn, setDrawn] = useState<Layout & { nodes: MapNode[]; lines: Line[]; label: (e: MapEdge) => string }>(EMPTY)
  const [error, setError] = useState('')
  useEffect(() => {
    let current = true
    const lines = draw(wantedNodes, wantedEdges)
    const label = labeller(lines)
    layout(wantedNodes, lines, label).then(
      (result) => {
        if (!current) return
        setError('')
        setDrawn({ ...result, nodes: wantedNodes, lines, label })
      },
      (reason) => {
        console.error(reason)
        if (current) setError('The map could not be drawn. The list view still works.')
      },
    )
    return () => {
      current = false
    }
  }, [wantedNodes, wantedEdges])
  const { nodes, lines, label, boxes, routes } = drawn
  const { moved, onNodesChange } = useMoved(boxes)
  const selectedNode = selection && 'node' in selection ? selection.node : null
  const selectedEdge = selection && 'source' in selection ? edgeId(selection) : null

  const flowNodes = useMemo<Node<BoxData>[]>(() => {
    const present = new Set(nodes.map((n) => n.id))
    return nodes.map((node) => {
      const { x, y, width, height } = boxes.get(node.id)!
      return {
        id: node.id,
        type: 'box',
        position: moved[node.id] ?? { x, y },
        parentId: node.parent && present.has(node.parent) ? node.parent : undefined,
        width,
        height,
        measured: { width, height }, // sizes come from the layout, so dragging need not wait for a measurement
        // Links run above open groups but below the boxes in them.
        zIndex: node.open ? 0 : 1000,
        // The space inside an open group belongs to the map: dragging it moves the view. The title moves the group.
        style: node.open ? { pointerEvents: 'none' } : undefined,
        selected: node.id === selectedNode,
        ariaLabel: `${node.label}, ${kindText(node)}${node.layer ? `, ${LAYERS[node.layer]}` : ''}`,
        data: { node, small: height === SMALL.height, dim: lit !== null && !lit.has(node.id), onToggle },
      }
    })
  }, [nodes, boxes, moved, selectedNode, lit, onToggle])
  // A box takes the boxes inside it along.
  const displaced = useMemo(() => {
    const byId = new Map(nodes.map((n) => [n.id, n]))
    const result = new Set<string>()
    if (Object.keys(moved).length)
      for (const n of nodes)
        for (let at: MapNode | undefined = n; at; at = at.parent ? byId.get(at.parent) : undefined)
          if (moved[at.id]) result.add(n.id)
    return result
  }, [nodes, moved])

  // The middle of each box as first drawn, from the top of the map.
  const middles = useMemo(() => {
    const byId = new Map(nodes.map((n) => [n.id, n]))
    const top = (n: MapNode): number => {
      const parent = n.parent ? byId.get(n.parent) : undefined
      return boxes.get(n.id)!.y + (parent ? top(parent) : 0)
    }
    return new Map(nodes.map((n) => [n.id, top(n) + boxes.get(n.id)!.height / 2]))
  }, [nodes, boxes])

  const flowEdges = useMemo<Edge<LineData>[]>(
    () =>
      lines.flatMap(({ id, edges, twoWay, hue }, i) => {
        const [e] = edges
        const route = routes.get(id)
        if (!route) return []
        const look = linkLook(e.types)
        const ids = edges.map(edgeId)
        const active = ids.includes(selectedEdge ?? '') || id === hoveredEdge?.id
        const bright = active || ids.some((i) => litEdges?.has(i))
        const marker = {
          type: MarkerType.ArrowClosed, width: 16, height: 16, markerUnits: 'userSpaceOnUse',
          color: `var(--hue-${hue})`,
        }
        return [{
          id,
          type: 'arrow',
          source: e.source,
          target: e.target,
          className: `link link-${look} hue-${hue}${litEdges && !bright ? ' dim' : ''}${bright ? ' bright' : ''}`,
          data: {
            path: edges.some((one) => displaced.has(one.source) || displaced.has(one.target)) ? undefined : roundedPath(route.points),
            label: labelSpot(route),
            twoWay,
            from: route.points[0].y - middles.get(e.source)!,
            to: route.points.at(-1)!.y - middles.get(e.target)!,
            turn: (i % 7) / 6,
          },
          label: label(e) || undefined,
          markerStart: twoWay ? marker : undefined,
          markerEnd: marker,
          interactionWidth: 16,
          zIndex: active ? -498 : bright ? -499 : -500, // the library adds the level of the boxes
          ariaLabel: `Link: ${edges.map((one) => linkText(one.types)).join('; ')}`,
        }]
      }),
    [lines, label, routes, middles, displaced, selectedEdge, hoveredEdge, litEdges],
  )

  const name = (id: string) => nodes.find((n) => n.id === id)?.label
  const selectLine = (id: string) => {
    const line = lines.find((l) => l.id === id)
    if (!line) return false
    const { source, target } = line.edges.find((e) => e.source === selectedNode) ?? line.edges[0]
    onSelect({ source, target })
    return true
  }
  const hoveredLine = hoveredEdge && lines.find((l) => l.id === hoveredEdge.id)

  // Frame the map when boxes appear or disappear, but not on selection.
  const picked = useRef(selectedNode)
  useEffect(() => {
    picked.current = selectedNode
  }, [selectedNode])
  useEffect(() => {
    if (nodes.length === 0) return
    const frame = requestAnimationFrame(() => {
      setHovered(null)
      const opened = nodes.find((n) => n.id === picked.current && n.open)?.id
      const target = center && boxes.has(center) ? center : opened
      flow.fitView({
        padding: target && target === center ? 1.5 : '32px',
        maxZoom: 1.15,
        duration: 300,
        nodes: target ? [{ id: target }] : undefined,
      })
    })
    return () => cancelAnimationFrame(frame)
  }, [flow, nodes, boxes, center])

  return (
    <div
      className={moving ? 'canvas moving' : 'canvas'}
      onKeyDown={(event) => {
        const { id } = (event.target as HTMLElement).dataset
        if (!id || (event.key !== 'Enter' && event.key !== ' ')) return
        if (boxes.has(id)) onSelect({ node: id })
        else if (!selectLine(id)) return
        event.preventDefault()
      }}
    >
      <ReactFlow
        nodes={flowNodes}
        edges={flowEdges}
        nodeTypes={nodeTypes}
        edgeTypes={edgeTypes}
        minZoom={0.05}
        onNodesChange={onNodesChange}
        nodesConnectable={false}
        zoomOnDoubleClick={false}
        elevateNodesOnSelect={false}
        onNodeClick={(_, node) => onSelect({ node: node.id })}
        onNodeDoubleClick={(_, node) => {
          if ((node.data as BoxData).node.can_open) onToggle(node.id)
        }}
        onEdgeClick={(_, e) => selectLine(e.id)}
        onPaneClick={() => onSelect(null)}
        onNodeMouseEnter={(event, node) => {
          if ((node.data as BoxData).node.open) return // it would cover the title
          const area = event.currentTarget.closest('.canvas')!.getBoundingClientRect()
          const box = event.currentTarget.getBoundingClientRect()
          setHovered({
            node: (node.data as BoxData).node, x: box.left - area.left, y: box.top - area.top,
          })
        }}
        onNodeMouseLeave={() => setHovered(null)}
        onMoveStart={() => {
          setHovered(null)
          setHoveredEdge(null)
        }}
        onEdgeMouseEnter={(event, e) => {
          const area = event.currentTarget.closest('.canvas')!.getBoundingClientRect()
          setHoveredEdge({ id: e.id, x: event.clientX - area.left, y: event.clientY - area.top - 8 })
        }}
        onEdgeMouseLeave={() => setHoveredEdge(null)}
      >
        <Background variant={BackgroundVariant.Dots} gap={24} size={1} />
        <Controls showInteractive={false} />
        {nodes.length > 25 && (
          <MiniMap pannable zoomable style={{ width: 130, height: 90 }} nodeClassName={(n) => `layer-${(n.data as BoxData).node.layer ?? 'mixed'}`} />
        )}
      </ReactFlow>
      {error && <p className="error notice" role="alert">{error}</p>}
      {hoveredEdge && hoveredLine && (
        <div className="tooltip" style={{ left: Math.max(4, hoveredEdge.x), top: hoveredEdge.y }}>
          {hoveredLine.edges.map((e) => (
            <div key={edgeId(e)}>
              <strong>{name(e.source)} → {name(e.target)}</strong>{' '}
              <span className="muted">{linkText(e.types)}</span>
            </div>
          ))}
        </div>
      )}
      {hovered && (
        <div
          className="tooltip"
          style={{ left: Math.max(4, hovered.x), top: Math.max(0, hovered.y) }}
        >
          <strong>{hovered.node.label}</strong> <span className="muted">{kindText(hovered.node)}</span>
          {hovered.node.path && <div><code>{hovered.node.path}</code></div>}
          {hovered.node.files > 0 && (
            <div className="muted">
              {[
                hovered.node.layer && LAYERS[hovered.node.layer],
                plural(hovered.node.lines, 'line'),
                plural(hovered.node.symbols, 'definition'),
                hovered.node.routes && plural(hovered.node.routes, 'route'),
              ].filter(Boolean).join(' · ')}
            </div>
          )}
        </div>
      )}
    </div>
  )
}
