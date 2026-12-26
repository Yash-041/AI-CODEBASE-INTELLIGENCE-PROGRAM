import {
  Background, BackgroundVariant, BaseEdge, Controls, getBezierPath, Handle, Position, ReactFlow, ReactFlowProvider,
  useReactFlow, type Edge, type EdgeProps, type Node, type NodeProps,
} from '@xyflow/react'
import '@xyflow/react/dist/style.css'
import { memo, useEffect, useMemo, useRef } from 'react'
import { STEP, type Heading, type Step, type Wire } from './graph'
import { KindIcon } from './icons'
import { useMoved } from './useMoved'

interface Props {
  steps: Step[]
  wires: Wire[]
  headings?: Heading[]
  selected: string | null
  lit: Set<string> | null // everything else is dimmed
  label: string
  onSelect: (id: string | null) => void
  onToggle?: (id: string) => void
  still?: boolean // no zooming with the wheel, for a graph inside a longer page
}

type StepData = Step & { dim: boolean; onToggle?: (id: string) => void } & Record<string, unknown>
const StepBox = memo(function StepBox({ data, selected }: NodeProps<Node<StepData>>) {
  return (
    <div
      className={`step tone-${data.tone}${selected ? ' selected' : ''}${data.dim ? ' dim' : ''}`}
      style={{ animationDelay: `${Math.min(data.order ?? 0, 8) * 40}ms` }}
    >
      <Handle type="target" position={Position.Left} isConnectable={false} />
      <KindIcon kind={data.kind} />
      <span className="step-text">
        <strong title={data.name}>{data.name}</strong>
        <span>{data.badge && <b className="step-badge">{data.badge}</b>}{data.note}</span>
      </span>
      {data.open !== undefined && (
        <button
          className="nodrag" aria-label={`${data.open ? 'Close' : 'Follow'} ${data.name}`} aria-expanded={data.open}
          onClick={(event) => {
            event.stopPropagation()
            data.onToggle?.(data.id)
          }}
        >
          {data.open ? '−' : '+'}
        </button>
      )}
      <Handle type="source" position={Position.Right} isConnectable={false} />
    </div>
  )
})
const HeadingBox = memo(function HeadingBox({ data }: NodeProps<Node<Heading & Record<string, unknown>>>) {
  return (
    <div className={`hop tone-${data.tone}`}>
      <span>{data.mark}</span>{data.text}
      <Handle type="target" position={Position.Left} isConnectable={false} />
      <Handle type="source" position={Position.Right} isConnectable={false} />
    </div>
  )
})
const Curve = memo(function Curve({ sourceX, sourceY, targetX, targetY, label }: EdgeProps) {
  const [path, labelX, labelY] = getBezierPath({
    sourceX, sourceY, targetX, targetY, sourcePosition: Position.Right, targetPosition: Position.Left, curvature: 0.35,
  })
  return <BaseEdge path={path} label={label} labelX={labelX} labelY={labelY} labelBgPadding={[6, 2]} labelBgBorderRadius={6} />
})
const nodeTypes = { step: StepBox, heading: HeadingBox }
const edgeTypes = { curve: Curve }
const READABLE = 0.85
const calm = () => matchMedia('(prefers-reduced-motion: reduce)').matches

export function GraphCanvas(props: Props) {
  return <ReactFlowProvider><Canvas {...props} /></ReactFlowProvider>
}

function Canvas({ steps, wires, headings, selected, lit, label, onSelect, onToggle, still }: Props) {
  const flow = useReactFlow()
  const shape = steps.map((s) => s.id).join()
  const { moved, onNodesChange } = useMoved(shape)

  const nodes = useMemo<Node[]>(
    () => [
      ...(headings ?? []).map((h) => ({
        id: h.id, type: 'heading', position: { x: h.x, y: h.y }, width: STEP.width, height: 28, data: { ...h },
        selectable: false, draggable: false, focusable: false,
      })),
      ...steps.map((s) => ({
        id: s.id, type: 'step', position: moved[s.id] ?? { x: s.x, y: s.y }, ...STEP, measured: STEP, selected: s.id === selected,
        ariaLabel: `${s.name}, ${s.note}${s.badge ? `, ${s.badge}` : ''}`,
        data: { ...s, dim: !!lit && !lit.has(s.id), onToggle },
      })),
    ],
    [steps, headings, selected, lit, onToggle, moved],
  )
  const edges = useMemo<Edge[]>(
    () => [
      ...(headings ?? []).slice(1).map((h, i) => ({
        id: `to ${h.id}`, source: headings![i].id, target: h.id, type: 'straight', className: 'hop-line', focusable: false,
      })),
      ...wires.map((w) => {
        const bright = !!lit && lit.has(w.source) && lit.has(w.target)
        return {
          id: `${w.source} > ${w.target}`, source: w.source, target: w.target, type: 'curve', label: w.label, focusable: false,
          className: `curve tone-${w.tone}${lit ? (bright ? ' bright' : ' dim') : ''}`,
        }
      }),
    ],
    [wires, headings, lit],
  )

  const frame = useRef<HTMLDivElement>(null)
  const latest = useRef({ steps, headings })
  useEffect(() => void (latest.current = { steps, headings }), [steps, headings])

  // Shows everything when that stays readable. Otherwise it keeps the text at a readable size and begins at the source.
  useEffect(() => {
    const start = requestAnimationFrame(() => {
      const { steps, headings = [] } = latest.current
      const { width, height } = frame.current!.getBoundingClientRect()
      if (!steps.length || !width || !height) return
      const spots = [...steps, ...headings]
      const left = Math.min(...spots.map((s) => s.x))
      const top = Math.min(...spots.map((s) => s.y))
      const wide = Math.max(...spots.map((s) => s.x)) + STEP.width - left
      const tall = Math.max(...steps.map((s) => s.y)) + STEP.height - top
      const zoom = Math.max(still && width > 700 ? 0.3 : READABLE, Math.min(1, (width - 48) / wide, (height - 48) / tall))
      const source = steps.find((s) => s.tone === 'source') ?? steps[0]
      const x = wide * zoom <= width - 40 ? (width - wide * zoom) / 2 - left * zoom : (source.x > left ? 88 : 24) - source.x * zoom
      const y = tall * zoom <= height - 40
        ? (height - tall * zoom) / 2 - top * zoom
        : Math.min(24 - top * zoom, height / 2 - source.y * zoom)
      flow.setViewport({ x, y, zoom }, { duration: calm() ? 0 : 300 })
    })
    return () => cancelAnimationFrame(start)
  }, [flow, shape, still])

  // A step chosen in the list or with the arrow keys comes into view
  useEffect(() => {
    const step = latest.current.steps.find((s) => s.id === selected)
    if (!step || !frame.current) return
    const box = frame.current.getBoundingClientRect()
    const { x, y, zoom } = flow.getViewport()
    const at = { x: step.x * zoom + x, y: step.y * zoom + y }
    const seen = at.x >= 0 && at.y >= 0 && at.x + STEP.width * zoom <= box.width && at.y + STEP.height * zoom <= box.height
    if (!seen) flow.setCenter(step.x + STEP.width / 2, step.y + STEP.height / 2, { zoom, duration: calm() ? 0 : 300 })
  }, [flow, selected])

  return (
    <div
      ref={frame} className="graph" role="group" aria-label={label}
      onKeyDown={(event) => {
        const { id } = (event.target as HTMLElement).dataset
        if (!id || (event.key !== 'Enter' && event.key !== ' ')) return
        event.preventDefault()
        onSelect(id)
      }}
    >
      <ReactFlow
        nodes={nodes} edges={edges} nodeTypes={nodeTypes} edgeTypes={edgeTypes}
        minZoom={0.15} maxZoom={1.6} nodesConnectable={false} zoomOnDoubleClick={false}
        zoomOnScroll={!still} preventScrolling={!still}
        onNodesChange={onNodesChange}
        onNodeClick={(_, node) => node.type === 'step' && onSelect(node.id)}
        onNodeDoubleClick={(_, node) => (node.data as Partial<StepData>).open !== undefined && onToggle?.(node.id)}
        onPaneClick={() => onSelect(null)}
      >
        <Background variant={BackgroundVariant.Dots} gap={20} size={1} />
        <Controls showInteractive={false} />
      </ReactFlow>
    </div>
  )
}
