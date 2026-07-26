import { lazy, Suspense, useEffect, useState } from 'react'
import { Activity, Beaker, BookOpen, ChevronRight, CircleGauge, FlaskConical, Menu, Plus, Server, X } from 'lucide-react'
import { NavLink, Route, Routes } from 'react-router-dom'
const Dashboard = lazy(() => import('./pages/Dashboard'))
const Runs = lazy(() => import('./pages/Runs'))
const RunDetail = lazy(() => import('./pages/RunDetail'))
const Candidates = lazy(() => import('./pages/Candidates'))
const CandidateDetail = lazy(() => import('./pages/CandidateDetail'))
const NewRun = lazy(() => import('./pages/NewRun'))

const navigation = [
  { to: '/', label: '实验总览', icon: CircleGauge },
  { to: '/runs', label: '运行中心', icon: Activity },
  { to: '/candidates', label: '候选题库', icon: BookOpen },
  { to: '/new', label: '新建实验', icon: Plus },
]

export default function App() {
  const [open, setOpen] = useState(false)
  const [online, setOnline] = useState(false)
  useEffect(() => { fetch('/api/health').then(r => setOnline(r.ok)).catch(() => setOnline(false)) }, [])
  return <div className="app-shell">
    <aside className={`sidebar ${open ? 'open' : ''}`}>
      <div className="brand"><div className="brand-mark"><FlaskConical size={19}/><span>7</span></div><div><strong>Problem Lab</strong><span>模型对抗证据台</span></div><button className="icon-button close-nav" onClick={() => setOpen(false)} aria-label="关闭导航"><X/></button></div>
      <div className="nav-caption">WORKSPACE / 01</div>
      <nav>{navigation.map(({to,label,icon:Icon}) => <NavLink key={to} to={to} end={to === '/'} onClick={() => setOpen(false)}><Icon size={18}/><span>{label}</span><ChevronRight className="nav-arrow" size={15}/></NavLink>)}</nav>
      <div className="sidebar-foot">
        <div className="server-status"><span className={`status-dot ${online ? 'live' : ''}`}/><div><strong>{online ? '服务运行中' : '服务不可用'}</strong><span>单用户工作区</span></div></div>
        <div className="foot-links"><Server size={16}/><span>文件证据源</span><code>FS:01</code></div>
      </div>
    </aside>
    {open && <div className="nav-backdrop" onClick={() => setOpen(false)}/>}
    <main className="main"><header className="mobile-header"><button className="icon-button" onClick={() => setOpen(true)} aria-label="打开导航"><Menu/></button><strong>Problem Lab</strong><Beaker size={19}/></header><Suspense fallback={<div className="route-loading"><span/>正在读取实验档案</div>}><Routes>
      <Route path="/" element={<Dashboard/>}/>
      <Route path="/runs" element={<Runs/>}/>
      <Route path="/runs/:runId" element={<RunDetail/>}/>
      <Route path="/candidates" element={<Candidates/>}/>
      <Route path="/candidates/:candidateId" element={<CandidateDetail/>}/>
      <Route path="/new" element={<NewRun/>}/>
    </Routes></Suspense></main>
  </div>
}
