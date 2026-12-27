import { useEffect, useRef, useState, type CSSProperties, type ReactNode } from 'react'
import type { FlowScene, SceneItem } from './flowScene'
import { calm } from './tour'

export type Figure = Omit<SceneItem, 'label'> & { says: string; tip: string; text: ReactNode; onPick: () => void }

/** Models with their connections, and a button of the page under each. `whole` shows all of them as equals. */
export function Scene({ figures, label, whole = false }: { figures: Figure[]; label: string; whole?: boolean }) {
  const canvas = useRef<HTMLCanvasElement>(null)
  const labels = useRef(new Map<string, HTMLElement>())
  const [scene, setScene] = useState<FlowScene | null>(null)
  const [flat, setFlat] = useState(false)

  useEffect(() => {
    let made: FlowScene | undefined
    let gone = false
    // The names are painted on the models, so their font has to be there first.
    Promise.all([import('./flowScene'), document.fonts.load('600 40px "Geist Variable"')]).then(([{ FlowScene }]) => {
      if (gone) return
      made = new FlowScene(canvas.current!, calm(), whole)
      setScene(made)
    }).catch(() => !gone && setFlat(true)) // no WebGL: the labels are a plain list
    return () => {
      gone = true
      made?.destroy()
      setScene(null)
    }
  }, [whole])
  const shown = JSON.stringify(figures.map(({ key, model, name, number, colour, parent, role }) => ({ key, model, name, number, colour, parent, role })))
  useEffect(() => {
    scene?.show((JSON.parse(shown) as Omit<SceneItem, 'label'>[]).map((item) => ({ ...item, label: labels.current.get(item.key)! })))
  }, [scene, shown])

  return (
    <div className="scene" data-flat={flat} data-ready={scene !== null}>
      <canvas ref={canvas} aria-hidden="true" />
      <ol aria-label={label}>
        {figures.map((f) => (
          <li key={f.key}>
            <button
              ref={(el) => { if (el) labels.current.set(f.key, el); else labels.current.delete(f.key) }}
              data-role={f.role} aria-current={f.role === 'now' ? 'step' : undefined} style={{ '--c': f.colour } as CSSProperties}
              aria-label={f.says} title={f.tip} onClick={f.onPick}
            >
              <span className="scene-space" />
              {f.role === 'past' && !flat && !whole
                ? <span className="scene-tag">{f.number && <b className="num">{f.number} </b>}{f.name}</span>
                : <span className="scene-text">{f.text}</span>}
            </button>
          </li>
        ))}
      </ol>
    </div>
  )
}
