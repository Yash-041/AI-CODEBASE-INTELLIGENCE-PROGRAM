export type Tone = 'source' | 'direct' | 'indirect' | 'uncertain' | 'plain' | 'outside'
export const STEP = { width: 220, height: 52 }

export interface Step {
  id: string
  x: number
  y: number
  kind: string
  name: string
  note: string
  tone: Tone
  badge?: string // a short word at the end, such as "test"
  order?: number // its turn to appear
  open?: boolean // set when it has more to show
}
export interface Wire { source: string; target: string; tone: Tone; label?: string }
/** A numbered column title above the steps. */
export interface Heading { id: string; x: number; y: number; mark: string; text: string; tone: Tone }
