import { lazy, Suspense } from 'react'
import { Link, Outlet, Route, Routes } from 'react-router-dom'
import { SearchX } from 'lucide-react'
import { LandingPage } from './LandingPage'
import { RepositoriesPage } from './RepositoriesPage'
import { OverviewPage } from './OverviewPage'
import { SettingsPage } from './SettingsPage'
import { Shell } from './Shell'
import { Empty, Skeleton } from './ui'

// Loaded on demand: the graph library and the code colours are larger than the rest of the app.
const ArchitecturePage = lazy(() => import('./ArchitecturePage'))
const CodePage = lazy(() => import('./CodePage'))
const FlowsPage = lazy(() => import('./FlowsPage'))
const ImpactPage = lazy(() => import('./ImpactPage'))
const AssistantPage = lazy(() => import('./AssistantPage'))

export function App() {
  return (
    <Routes>
      <Route path="/" element={<LandingPage />} />
      <Route
        element={
          <Shell>
            <Suspense fallback={<div className="page"><Skeleton rows={4} /></div>}><Outlet /></Suspense>
          </Shell>
        }
      >
        <Route path="/repositories" element={<RepositoriesPage />} />
        <Route path="/repositories/:id" element={<OverviewPage />} />
        <Route path="/repositories/:id/architecture" element={<ArchitecturePage />} />
        <Route path="/repositories/:id/code" element={<CodePage />} />
        <Route path="/repositories/:id/flows" element={<FlowsPage />} />
        <Route path="/repositories/:id/impact" element={<ImpactPage />} />
        <Route path="/repositories/:id/assistant" element={<AssistantPage />} />
        <Route path="/files/:id" element={<CodePage />} />
        <Route path="/settings" element={<SettingsPage />} />
        <Route
          path="*"
          element={
            <Empty
              icon={SearchX} title="Page not found"
              action={<Link className="button" to="/repositories">See your repositories</Link>}
            />
          }
        />
      </Route>
    </Routes>
  )
}
