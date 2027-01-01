import 'pretendard/dist/web/variable/pretendardvariable-dynamic-subset.css'
import { lazy, StrictMode, Suspense } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter, Link, Route, Routes } from 'react-router'
import Analytics from './pages/Analytics'
import Benchmarks from './pages/Benchmarks'
import Calendar from './pages/Calendar'
import Costs from './pages/Costs'
import Home from './pages/Home'
import InboxPage from './pages/Inbox'
import Mcp from './pages/Mcp'
import NewProject from './pages/NewProject'
import Project from './pages/Project'
import Projects from './pages/Projects'
import Settings from './pages/Settings'
import { More, Shell } from './shell'
import Status from './pages/Status'
import './styles.css'
import { Empty, ToastProvider } from './ui'

// 모의 외주 화면은 쓸 때만 내려받는다.
const Lab = lazy(() => import('./pages/Lab'))
const LabNew = lazy(() => import('./pages/LabNew'))

createRoot(document.getElementById('root')!).render(
  <StrictMode><ToastProvider><BrowserRouter><Routes>
    <Route element={<Shell />}>
      <Route index element={<Home />} />
      <Route path="inbox" element={<InboxPage />} />
      <Route path="calendar" element={<Calendar />} />
      <Route path="projects" element={<Projects />} />
      <Route path="projects/new" element={<NewProject />} />
      <Route path="projects/:id" element={<Project />} />
      <Route path="lab" element={<Suspense><Lab /></Suspense>} />
      <Route path="lab/new" element={<Suspense><LabNew /></Suspense>} />
      <Route path="benchmarks" element={<Benchmarks />} />
      <Route path="analytics" element={<Analytics />} />
      <Route path="costs" element={<Costs />} />
      <Route path="mcp" element={<Mcp />} />
      <Route path="status" element={<Status />} />
      <Route path="settings" element={<Settings />} />
      <Route path="more" element={<More />} />
      <Route path="*" element={<Empty action={<Link className="btn" to="/">홈으로</Link>}>없는 화면입니다.</Empty>} />
    </Route>
  </Routes></BrowserRouter></ToastProvider></StrictMode>,
)
