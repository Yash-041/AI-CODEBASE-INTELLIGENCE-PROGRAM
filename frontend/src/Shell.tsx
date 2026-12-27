import {
  FolderGit2, GitBranch, GitCommitHorizontal, Menu as MenuIcon, Moon, PanelLeft, Search, Settings, Sun, X,
} from 'lucide-react'
import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Link, NavLink, useLocation } from 'react-router-dom'
import { CommandPalette } from './CommandPalette'
import { when } from './format'
import { Mark, Status } from './icons'
import { ScanForm } from './ScanForm'
import { SECTIONS } from './sections'
import { setTheme, useResolvedTheme } from './theme'
import { Menu } from './ui'
import { forget, lastView, remember, repositoriesQuery, useViewKeeper, useWorkspace } from './workspace'
import { Splitter } from './Splitter'
import { usePane } from './usePane'


export function ThemeButton() {
  const theme = useResolvedTheme()
  const next = theme === 'dark' ? 'light' : 'dark'
  return (
    <button
      className="icon-button swap" data-on={theme === 'light'} aria-label={`Use the ${next} theme`}
      data-tip={`Use the ${next} theme`} onClick={(event) => setTheme(next, event.currentTarget)}
    >
      <Moon aria-hidden="true" />
      <Sun aria-hidden="true" />
    </button>
  )
}

export function Shell({ children }: { children: ReactNode }) {
  const work = useWorkspace()
  const { pathname, search } = useLocation()
  const side = usePane('sidebar', 'left', { least: 180, base: '--sidebar' })
  const narrow = !side.open
  const [drawer, setDrawer] = useState(false)
  const [palette, setPalette] = useState(false)

  useEffect(() => {
    if (work.repo) remember(work.repo.id)
    else if (work.remembered && work.error) forget(work.id) // deleted since
  }, [work.repo, work.remembered, work.error, work.id])
  useEffect(() => {
    const keys = (event: KeyboardEvent) => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'k') {
        event.preventDefault()
        setPalette((open) => !open)
      }
      if (event.key === 'Escape') setDrawer(false)
    }
    addEventListener('keydown', keys)
    return () => removeEventListener('keydown', keys)
  }, [])

  const here = pathname.startsWith('/files/') ? 'code' : (pathname.split('/')[3] ?? '')
  const inRepo = !work.remembered
  useViewKeeper(work, here)
  // The section on screen keeps its view too, except that Code explorer leads from a file to the start.
  const link = (key: string) => (!inRepo || here !== key ? lastView(work, key) : key === 'code' ? work.to(key) : pathname + search)

  const nav = useRef<HTMLElement>(null)
  const mark = useRef<HTMLSpanElement>(null)
  useLayoutEffect(() => {
    const place = (slide: boolean) => {
      const { style } = mark.current!
      const active = nav.current!.querySelector<HTMLElement>('[aria-current]')
      style.transition = slide && !mark.current!.hidden ? '' : 'none'
      mark.current!.hidden = !active
      if (active) style.transform = `translateY(${active.offsetTop}px)`
    }
    place(mark.current!.style.transform !== '')
    let first = true
    const watch = new ResizeObserver(() => {
      if (!first) place(false) // the labels went or came back
      first = false
    })
    watch.observe(nav.current!)
    return () => watch.disconnect()
  }, [pathname, inRepo, work.repo])
  return (
    <div className="shell" style={side.frame.style} data-narrow={narrow}>
      <a className="skip" href="#main">Skip to content</a>
      <div className="scrim" data-open={drawer} onClick={() => setDrawer(false)} />
      <aside className="sidebar" data-open={drawer} onClick={(event) => (event.target as Element).closest('a') && setDrawer(false)}>
        <div className="brand">
          <Link to="/" aria-label="CODEREVEAL, start page"><Mark /><span>CODEREVEAL</span></Link>
          <button className="icon-button only-small" aria-label="Close the menu" onClick={() => setDrawer(false)}>
            <X aria-hidden="true" />
          </button>
        </div>
        <nav aria-label="Main" ref={nav}>
          <span className="nav-mark" ref={mark} aria-hidden="true" />
          <NavLink className="nav-item" to="/repositories" end data-tip="Repositories">
            <FolderGit2 aria-hidden="true" /><span>Repositories</span>
          </NavLink>
          <p className="nav-label">{work.repo ? work.repo.name : 'Repository'}</p>
          {SECTIONS.map(({ key, text, icon: Icon }) =>
            work.repo ? (
              <Link
                key={key} className="nav-item" to={link(key)} data-tip={text}
                aria-current={inRepo && here === key ? 'page' : undefined}
              >
                <Icon aria-hidden="true" /><span>{text}</span>
              </Link>
            ) : (
              <span key={key} className="nav-item" aria-disabled="true" data-tip={text}>
                <Icon aria-hidden="true" /><span>{text}</span>
              </span>
            ),
          )}
        </nav>
        <div className="sidebar-foot">
          <NavLink className="nav-item" to="/settings" data-tip="Settings">
            <Settings aria-hidden="true" /><span>Settings</span>
          </NavLink>
          <button
            className="nav-item only-large" aria-pressed={narrow} data-tip="Widen the sidebar"
            onClick={() => side.toggle(narrow)}
          >
            <PanelLeft aria-hidden="true" /><span>Narrow the sidebar</span>
          </button>
        </div>
      </aside>

      <Splitter pane={side} label="the sidebar" most={420} button={false} />
      <header className="topbar">
        <button className="icon-button only-small" aria-label="Open the menu" onClick={() => setDrawer(true)}>
          <MenuIcon aria-hidden="true" />
        </button>
        <RepositoryMenu work={work} />
        {work.repo && inRepo && <ScanMenu work={work} />}
        {work.repo && inRepo && (work.run ?? work.current) && (
          <a
            className="commit mono" target="_blank" rel="noreferrer"
            href={`https://github.com/${work.repo.owner}/${work.repo.name}/commit/${(work.run ?? work.current)!.commit_sha}`}
            data-tip="See the commit on GitHub"
          >
            <GitCommitHorizontal aria-hidden="true" />{(work.run ?? work.current)!.commit_sha.slice(0, 7)}
          </a>
        )}
        <span className="grow" />
        <button className="search-button" onClick={() => setPalette(true)} aria-label="Search">
          <Search aria-hidden="true" /><span>Search</span><kbd>Ctrl K</kbd>
        </button>
        <ThemeButton />
      </header>
      <main id="main" key={here + (pathname.split('/')[1] ?? '')} tabIndex={-1}>{children}</main>
      <CommandPalette open={palette} onClose={() => setPalette(false)} work={work} />
    </div>
  )
}

type Work = ReturnType<typeof useWorkspace>

function RepositoryMenu({ work }: { work: Work }) {
  const all = useQuery(repositoriesQuery)
  return (
    <Menu
      label="Change repository" className="repo-menu"
      trigger={
        work.repo
          ? <span className="crumb"><span className="owner">{work.repo.owner}/</span>{work.repo.name}</span>
          : <span className="crumb">Choose a repository</span>
      }
    >
      {(close) => (
        <>
          <ul className="menu-list">
            {all.data?.map((repo) => (
              <li key={repo.id}>
                <Link to={`/repositories/${repo.id}`} onClick={close} aria-current={repo.id === work.id || undefined}>
                  <span className="mono"><span className="owner">{repo.owner}/</span>{repo.name}</span>
                </Link>
              </li>
            ))}
            {all.data?.length === 0 && <li className="muted pad">No repositories yet</li>}
          </ul>
          <Link className="menu-foot" to="/" onClick={close}>Connect another repository</Link>
        </>
      )}
    </Menu>
  )
}

/** The branch and scan on screen, older scans, and a form for a new one. */
function ScanMenu({ work }: { work: Work }) {
  const shown = work.run ?? work.current
  return (
    <Menu
      label="Branch and scans" className="scan-menu"
      trigger={<><GitBranch aria-hidden="true" /><span className="crumb">{shown?.ref ?? work.repo!.default_branch}</span></>}
    >
      {(close) => (
        <>
          <div className="pad"><ScanForm repo={work.repo!} onStart={close} /></div>
          {!!work.runs?.length && (
            <>
              <p className="nav-label">Scans</p>
              <ul className="menu-list">
                {work.runs.slice(0, 20).map((run) => (
                  <li key={run.id}>
                    <Link
                      to={`/repositories/${work.id}?run=${run.id}`} onClick={close}
                      aria-current={run.id === shown?.id || undefined}
                    >
                      <span><span className="mono">{run.ref} {run.commit_sha.slice(0, 7)}</span>
                        <span className="muted block">{when(run.created_at)}</span></span>
                      <Status run={run} />
                    </Link>
                  </li>
                ))}
              </ul>
              <p className="menu-foot muted">Older scans of a branch are deleted when a new one finishes</p>
            </>
          )}
        </>
      )}
    </Menu>
  )
}
