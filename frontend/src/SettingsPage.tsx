import { useQuery } from '@tanstack/react-query'
import { setTheme, useTheme } from './theme'
import { Tabs } from './ui'
import { aiQuery } from './workspace'

const KEYS = [
  ['Ctrl K', 'Search files, functions, routes and pages'],
  ['Esc', 'Close a menu, dialog or selection'],
  ['Shift click', 'Mark a range of lines in the code explorer'],
  ['← →', 'Walk through the steps of an execution flow'],
]

export function SettingsPage() {
  const theme = useTheme()
  const ai = useQuery(aiQuery).data
  return (
    <div className="page settings">
      <title>Settings</title>
      <header className="page-head"><h1>Settings</h1></header>
      <section>
        <div><h2>Theme</h2><p className="muted">Kept in this browser</p></div>
        <Tabs
          label="Theme" value={theme} onChange={(to) => setTheme(to, document.activeElement)}
          items={[{ value: 'dark', text: 'Dark' }, { value: 'light', text: 'Light' }, { value: 'system', text: 'Same as the system' }]}
        />
      </section>
      <section>
        <div><h2>Shortcuts</h2></div>
        <dl className="keys">{KEYS.map(([key, text]) => <div key={key}><dt><kbd>{key}</kbd></dt><dd>{text}</dd></div>)}</dl>
      </section>
      <section>
        <div><h2>AI model</h2>{ai?.enabled && <p className="muted mono">{ai.model}</p>}</div>
        <p className="dim">
          {ai?.enabled
            ? `Asked only when you press an AI button, or ask the assistant with AI turned on. Your question and up to about 300 lines of matching code are then sent to ${ai.host}. Answers are kept here and deleted with the repository.`
            : ai && 'None is connected, and no code is sent to an AI service. To connect one, set GROQ_API_KEY in the .env file and restart the server.'}
        </p>
      </section>
      <section>
        <div><h2>Limits of a scan</h2><p className="muted">Set on the server</p></div>
        <p className="dim">
          Public repositories on github.com. By default 1 MB for each file, 200 MB of source, 20,000 files and 10 minutes.
          Values that look like credentials are hidden before anything is stored.
        </p>
      </section>
      <section>
        <div><h2>Accounts</h2></div>
        <p className="dim">There is no sign-in yet. Everyone who can open this app sees the same repositories, so keep it on your own computer.</p>
      </section>
    </div>
  )
}
