import { useEffect, useMemo, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import type { Architecture } from './api'
import { boxClass, linkLook } from './format'
import { BoxFace } from './icons'
import { draw, filter, labeller, labelSpot, layout, roundedPath, SMALL } from './mapLayout'

const READABLE = 0.5 // below this scale the preview scrolls sideways instead of shrinking
const HIDDEN = new Set(['tests']) // as on the map itself

/** The first view of the map as a still picture. The map page has the usable one. */
export default function MapPreview({ data, to }: { data: Architecture; to?: string }) {
  const { nodes, edges } = useMemo(() => filter(data, HIDDEN), [data])
  const [picture, setPicture] = useState<Awaited<ReturnType<typeof place>> | null>(null)
  const [failed, setFailed] = useState(false)
  const frame = useRef<HTMLDivElement>(null)
  const [space, setSpace] = useState({ width: 0, height: 0 })

  useEffect(() => {
    let current = true
    place(nodes, edges).then(
      (result) => current && setPicture(result),
      (reason) => {
        console.error(reason)
        if (current) setFailed(true)
      },
    )
    return () => {
      current = false
    }
  }, [nodes, edges])

  useEffect(() => {
    const observer = new ResizeObserver(([entry]) => setSpace(entry.contentRect))
    observer.observe(frame.current!)
    return () => observer.disconnect()
  }, [])

  const scale = picture
    ? Math.min(1, space.height / picture.height, Math.max(READABLE, space.width / picture.width))
    : 1
  return (
    <div className="preview" ref={frame} aria-hidden="true">
      {/* The button above goes to the same place, so this one is only for the mouse. */}
      {to && <Link className="cover" to={to} tabIndex={-1} aria-hidden="true" />}
      {failed && <span className="muted">The preview could not be drawn. The map has a list view.</span>}
      {!picture && !failed && <span className="muted">Drawing the map…</span>}
      {picture && space.width > 0 && (
        <div className="picture" style={{ width: picture.width * scale, height: picture.height * scale }}>
          <div style={{ width: picture.width, height: picture.height, transform: `scale(${scale})` }}>
            {picture.boxes.filter((b) => b.node.open).map(drawBox)}
            <svg width={picture.width} height={picture.height}>
              <defs>
                {['REQUESTS', 'CONNECTS', 'code', 'IMPORTS'].map((look) => (
                  <marker
                    key={look} id={`tip-${look}`} className={`link-${look}`} viewBox="0 0 10 10" refX="9" refY="5"
                    markerWidth="9" markerHeight="9" markerUnits="userSpaceOnUse" orient="auto-start-reverse"
                  >
                    <path d="M0 0 10 5 0 10z" fill="var(--link)" />
                  </marker>
                ))}
              </defs>
              {picture.lines.map(({ id, look, path, twoWay }) => (
                <path
                  key={id} className={`wire link-${look}`} d={path}
                  markerEnd={`url(#tip-${look})`} markerStart={twoWay ? `url(#tip-${look})` : undefined}
                />
              ))}
            </svg>
            {picture.boxes.filter((b) => !b.node.open).map(drawBox)}
            {picture.lines.filter((line) => line.text).map(({ id, look, text, spot }) => (
              <div key={id} className={`wire-label link-${look}`} style={{ left: spot.x, top: spot.y }}>{text}</div>
            ))}
          </div>
        </div>
      )}
    </div>
  )
}

type Placed = Awaited<ReturnType<typeof place>>['boxes'][number]

const drawBox = ({ node, x, y, width, height }: Placed) => (
  <div key={node.id} className="placed" style={{ left: x, top: y, width, height }}>
    <div className={boxClass(node, height === SMALL.height)}>
      <BoxFace node={node} small={height === SMALL.height} />
    </div>
  </div>
)

async function place(nodes: Architecture['nodes'], edges: Architecture['edges']) {
  const drawing = draw(nodes, edges)
  const label = labeller(drawing.lines)
  const { boxes, routes } = await layout(nodes, drawing, label)
  const at = new Map<string, { x: number; y: number }>()
  const placed = nodes.map((node) => {
    const box = boxes.get(node.id)!
    const parent = (node.parent && at.get(node.parent)) || { x: 0, y: 0 }
    const spot = { x: parent.x + box.x, y: parent.y + box.y }
    at.set(node.id, spot)
    return { node, ...box, ...spot }
  })
  return {
    boxes: placed,
    lines: drawing.lines.flatMap(({ id, edges: links, twoWay }) => {
      const route = routes.get(id)
      if (!route) return []
      const look = linkLook(links[0].types)
      return [{
        id, twoWay, look, path: roundedPath(route.points), text: label(links[0]), spot: labelSpot(route),
      }]
    }),
    width: Math.max(...placed.map((b) => b.x + b.width)) + 12,
    height: Math.max(...placed.map((b) => b.y + b.height)) + 12,
  }
}
