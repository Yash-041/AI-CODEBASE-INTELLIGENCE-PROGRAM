import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Sparkle } from 'lucide-react'
import { Link } from 'react-router-dom'
import { api, type AiAbout, type AiAnswer } from './api'
import { fileName, pieces, placeText, plural, sourceLink } from './format'
import { Pieces } from './Rich'
import { BusyButton, Failure } from './ui'
import { aiQuery } from './workspace'

/** What the model wrote, each statement with the lines that it rests on. */
export function AiText({ answer, stream = false, note = true }: { answer: AiAnswer; stream?: boolean; note?: boolean }) {
  return (
    <div className="ai-text">
      {answer.sections.map((section, i) => (
        <section key={i}>
          {section.title && <h3>{section.title}</h3>}
          <ul className="claims">
            {section.claims.map((claim, k) => (
              <li key={k}>
                <span className="rich"><Pieces line={pieces(claim.text)} from={k * 8} stream={stream} /></span>
                <span className="cites">
                  {claim.general && <span className="muted">General knowledge, not from this code</span>}
                  {claim.sources.filter((s) => s.file_id).map((s, n) => (
                    <Link key={n} className="mono" to={sourceLink(s)} title={`${s.path}${placeText(s)}`}>{fileName(s.path!)}{placeText(s)}</Link>
                  ))}
                  {!claim.general && claim.sources.every((s) => !s.file_id) && <span className="muted">From the figures of the scan</span>}
                </span>
              </li>
            ))}
          </ul>
        </section>
      ))}
      {answer.caveats.length > 0 && (
        <section>
          <h3>Not certain</h3>
          <ul className="notes">{answer.caveats.map((c, i) => <li key={i}><Pieces line={pieces(c)} /></li>)}</ul>
        </section>
      )}
      {note && <p className="muted ai-note">
        Written by {answer.model}. Every link leads to a line it was shown, but it can still misread code.
        {answer.dropped > 0 && ` ${plural(answer.dropped, 'statement')} without support in the code ${answer.dropped === 1 ? 'was' : 'were'} left out.`}
      </p>}
    </div>
  )
}

/** A button that has a file, function, route or change explained. An explanation written before is shown at once. */
export function AiExplanation({ nodeId, about, label }: { nodeId: string; about: AiAbout; label: string }) {
  const client = useQueryClient()
  const ai = useQuery(aiQuery)
  const key = ['explanation', nodeId, about]
  const kept = useQuery({
    queryKey: key, queryFn: async () => (await api.explanation(nodeId, about)) || false, staleTime: Infinity, enabled: !!ai.data?.enabled,
  })
  const write = useMutation({
    mutationFn: () => api.explain(nodeId, about),
    onSuccess: (answer) => client.setQueryData(key, answer),
  })
  if (!ai.data?.enabled || kept.isPending) return null
  const answer = kept.data
  if (answer)
    return (
      <div className="ai fresh" aria-live="polite">
        {answer.found ? <AiText answer={answer} /> : <p className="muted">The AI could not explain this from the code it was shown.</p>}
      </div>
    )
  return (
    <div className="ai">
      <BusyButton className="small" busy={write.isPending} onClick={() => write.mutate()}><Sparkle aria-hidden="true" />{label}</BusyButton>
      {write.error ? <Failure error={write.error} /> : <p className="muted">Sends this code and what is linked to it to {ai.data.host}.</p>}
    </div>
  )
}
