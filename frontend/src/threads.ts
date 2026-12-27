import type { AiAnswer, NamedBox } from './api'
import type { Block } from './ask'
import { useKept } from './kept'

/** An answer as text, to be sent along with the next question. */
export const aiPlain = (answer: AiAnswer) =>
  answer.sections.flatMap((s) => s.claims).map((c) => `- ${c.text}`).join('\n')

export type Answer = AiAnswer & { boxes?: NamedBox[] } // the boxes of the map that it is about
/** `at` is what was on show when the question was asked, and `about` says so in words. */
interface Turn<At> { id: number; at: At; about: string; question: string; answer?: Answer; error?: string }
export interface Chat<At> {
  turns: Turn<At>[]
  busy: boolean
  send: (question: string, at: At, about: string) => Promise<Answer | undefined>
}

/** A question in the Assistant. `doing` is null once it is answered or stopped. */
export interface Talk { id: number; question: string; ai?: AiAnswer; blocks: Block[]; doing: string | null; follow: string[]; error?: string }
export const talkKey = (runId: string) => `assistant ${runId}`
/** The question as the address of a flow has it. */
export const flowQuestion = (question: string) => question.trim().slice(0, 500)
const same = (question: string) => flowQuestion(question).toLowerCase().replace(/[\s?.!]+/g, ' ').trim()
/** What the Assistant answered to the same question. */
export const useTalkAbout = (runId: string, question: string) =>
  useKept<Talk[]>(talkKey(runId), () => [])[0].findLast((t) => t.ai && same(t.question) === same(question))?.ai

/** Questions next to a diagram. Each one goes with what is on show and the last two answers. */
export function useChat<At>(
  key: string, ask: (question: string, at: At, history: { question: string; answer: string }[]) => Promise<Answer>,
): Chat<At> {
  const [turns, save] = useKept<Turn<At>[]>(`chat ${key}`, () => [])
  const last = turns.at(-1)
  const busy = !!last && !last.answer && !last.error
  const send = async (text: string, at: At, about: string) => {
    const question = text.trim().slice(0, 1000)
    if (question.length < 2 || busy) return
    const id = Date.now()
    const history = turns.filter((t) => t.answer?.found).slice(-2)
      .map((t) => ({ question: `(about ${t.about}) ${t.question}`.slice(0, 1000), answer: aiPlain(t.answer!).slice(0, 1500) }))
    save((old) => [...old.filter((t) => !t.error), { id, at, about, question }])
    const done: { answer?: Answer; error?: string } = await ask(question, at, history)
      .then((answer) => ({ answer }), (error: Error) => ({ error: error.message }))
    save((old) => old.map((t) => (t.id === id ? { ...t, ...done } : t)))
    return done.answer
  }
  return { turns, busy, send }
}
