import { ArrowLeft, ArrowRight, Pause, Play, RotateCcw } from 'lucide-react'
import type { CSSProperties } from 'react'
import type { Tour } from './tour'

/** Play, speed, and one step back or on. */
export function TourButtons({ tour, play = 'Play', keys = false }: { tour: Tour; play?: string; keys?: boolean }) {
  const { at, last, playing, over, speed } = tour
  return (
    <>
      <button className="button small" title={keys ? 'Space' : undefined} onClick={tour.toggle}>
        {playing ? <Pause aria-hidden="true" /> : over ? <RotateCcw aria-hidden="true" /> : <Play aria-hidden="true" />}
        {playing ? 'Pause' : over ? 'Play again' : play}
      </button>
      <button className="button small story-speed" title="Speed" aria-label={`Speed ${speed}×, change`} onClick={tour.faster}>{speed}×</button>
      <span className="row">
        <button className="icon-button" aria-label="Previous step" disabled={at === 0} onClick={() => tour.go(at - 1)}><ArrowLeft aria-hidden="true" /></button>
        <span className="muted num">{at + 1} of {last + 1}</span>
        <button className="icon-button" aria-label="Next step" disabled={at === last} onClick={() => tour.go(at + 1)}><ArrowRight aria-hidden="true" /></button>
      </span>
    </>
  )
}

/** One bar for each step, which fills while the step is on show. */
export function TourBar({ tour, steps, label }: { tour: Tour; steps: { title: string; colour: string }[]; label: string }) {
  return (
    <ol className="story-bar" ref={tour.bar} aria-label={label}>
      {steps.map((step, i) => (
        <li key={i} style={{ '--c': step.colour } as CSSProperties} data-now={i === tour.at} data-done={i < tour.at}>
          <button aria-label={`Step ${i + 1}: ${step.title}`} aria-current={i === tour.at ? 'step' : undefined} onClick={() => tour.go(i)}><span><i /></span></button>
          <span className="story-tip" aria-hidden="true">{i + 1}. {step.title}</span>
        </li>
      ))}
    </ol>
  )
}
