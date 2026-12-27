import { useQuery } from '@tanstack/react-query'
import { ArrowRight, Radar } from 'lucide-react'
import { Fragment, lazy, Suspense, useState, type CSSProperties, type FormEvent } from 'react'
import { Link } from 'react-router-dom'
import type { Architecture, Impact } from './api'
import { Mark } from './icons'
import { impactSummary } from './impact'
import { seen } from './motion'
import { Reveal } from './Reveal'
import sample from './sample.json'
import { ThemeButton } from './Shell'
import { useResolvedTheme } from './theme'
import { BusyButton, Skeleton } from './ui'
import { repositoriesQuery, useConnect } from './workspace'

const DotGrid = lazy(() => import('./vendor/DotGrid'))
const MapPreview = lazy(() => import('./MapPreview'))
const ImpactGraph = lazy(() => import('./ImpactGraph'))
const TITLE = 'Understand any codebase. Visually.'
const EXAMPLES = ['fastapi/full-stack-fastapi-template', 'expressjs/express']

export function LandingPage() {
  const theme = useResolvedTheme()
  const [url, setUrl] = useState('')
  const connect = useConnect()
  const repositories = useQuery(repositoriesQuery)
  const impact = sample.impact as unknown as Impact
  const submit = (event: FormEvent) => {
    event.preventDefault()
    connect.mutate(url)
  }
  return (
    <div className="landing">
      <title>CODEREVEAL</title>
      <header className="landing-top">
        <Link className="landing-name" to="/"><Mark />CODEREVEAL</Link>
        <nav aria-label="Main">
          {!!repositories.data?.length && <Link className="button" to="/repositories">Your repositories</Link>}
          <ThemeButton />
        </nav>
      </header>

      <section className="hero">
        <div className="hero-dots" aria-hidden="true">
          <Suspense>
            <DotGrid
              key={theme} dotSize={2} gap={22} glow={0} swell={0.6} proximity={130} strength={0.5} fade={0.35} clickShock={false}
              baseColor={theme === 'dark' ? '#2b2e38' : '#cfd1d9'} activeColor={theme === 'dark' ? '#8b7cf0' : '#5a43d3'}
            />
          </Suspense>
        </div>
        <div className="hero-text">
          <h1 aria-label={TITLE}>
            {TITLE.split(' ').map((word, i) => (
              <Fragment key={word}><span aria-hidden="true" style={{ '--at': i } as CSSProperties}>{word}</span>{' '}</Fragment>
            ))}
          </h1>
          <p>
            Paste a public GitHub repository. You get a map of how it is wired, the path each request takes,
            and what breaks if you change a function.
          </p>
          <form onSubmit={submit} className="connect">
            <input
              className="mono" aria-label="GitHub repository" placeholder="https://github.com/owner/repo" required autoFocus
              value={url} onChange={(event) => setUrl(event.target.value)}
              aria-invalid={!!connect.error || undefined} aria-describedby="connect-note"
            />
            <BusyButton className="primary" busy={connect.isPending}>Analyze repository</BusyButton>
          </form>
          <div id="connect-note" className="connect-note">
            {connect.error ? (
              <p key={connect.failureReason?.message} className="error shake" role="alert">{connect.error.message}</p>
            ) : (
              <p className="muted">
                Try{' '}
                {EXAMPLES.map((name, i) => (
                  <span key={name}>
                    {i > 0 && ' or '}
                    <button className="link mono" disabled={connect.isPending} onClick={() => {
                      setUrl(`https://github.com/${name}`)
                      connect.mutate(`https://github.com/${name}`)
                    }}>{name}</button>
                  </span>
                ))}
              </p>
            )}
          </div>
        </div>
        <figure className="hero-map">
          <Reveal>
            <Suspense fallback={<div className="preview"><Skeleton rows={1} height={320} /></div>}>
              <MapPreview data={sample.architecture as unknown as Architecture} />
            </Suspense>
          </Reveal>
          <figcaption>
            A real scan of <span className="mono">{sample.repository}</span> at <span className="mono">{sample.commit.slice(0, 7)}</span>
          </figcaption>
        </figure>
      </section>

      <section className="landing-part wide cascade" ref={seen}>
        <div className="landing-copy">
          <h2>What happens if I change this?</h2>
          <p>
            Pick a file or function before you touch it. Every place that depends on it is laid out by distance,
            from the direct callers to the screen at the other end.
          </p>
          <p>{impactSummary(impact, impact.nodes).slice(0, 4).join(' ')}</p>
        </div>
        <div className="landing-graph">
          <Suspense fallback={<Skeleton rows={1} height={360} />}><ImpactGraph impact={impact} still /></Suspense>
        </div>
      </section>

      <section className="landing-part cascade" ref={seen}>
        <div className="landing-copy">
          <h2>Every answer has a line number</h2>
          <p>
            Links come from the code itself: imports, calls, routes, base classes. Each one opens the line that shows it.
            Where the source does not say, you see that too, not a guess.
          </p>
        </div>
        <dl className="landing-list cascade" ref={seen}>
          <div><dt>Reads in depth</dt><dd>Python, JavaScript and TypeScript, including React components</dd></div>
          <div><dt>Finds routes in</dt><dd>FastAPI, Flask, Django, Express, Fastify, Hono, Koa, NestJS and Next.js</dd></div>
          <div><dt>Never does</dt><dd>Run the repository’s code</dd></div>
          <div><dt>Hides</dt><dd>Passwords, keys and tokens that it recognizes. That is a safety net, not a guarantee</dd></div>
          <div><dt>Works with</dt><dd>Public repositories on github.com, up to 20,000 files</dd></div>
        </dl>
      </section>

      <footer className="landing-end">
        <Radar aria-hidden="true" />
        <p>Start with the repository you have to change next</p>
        <button className="button primary" onClick={() => {
          scrollTo({ top: 0, behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth' })
          document.querySelector<HTMLInputElement>('.connect input')?.focus({ preventScroll: true })
        }}>
          Analyze a repository <ArrowRight aria-hidden="true" />
        </button>
      </footer>
    </div>
  )
}
