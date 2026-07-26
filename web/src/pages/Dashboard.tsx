import { useEffect, useMemo, useState } from 'react'
import { ArrowRight, RefreshCw, ScanSearch } from 'lucide-react'
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { Link } from 'react-router-dom'
import { api, CandidateSummary, RunSummary } from '../api'
import { Empty, PageHeader, Reading, RunRow } from '../components'

type ModelSignal = { model: string; passed: number; semantic: number; other: number; total: number }
type DashboardData = {
  runs: RunSummary[]
  recent_candidates: CandidateSummary[]
  stats: { runs: number; running: number; candidates: number; submission_ready: number }
  evidence: { run_id?: string; problems: number; models: ModelSignal[]; failure_types: { type: string; count: number }[]; leaders: { problem: string; attack_score: number; submission_ready: boolean }[] }
}

const modelShort = (value: string) => value.replace('-flash', '').replace('-code', '')

export default function Dashboard() {
  const [data, setData] = useState<DashboardData>()
  const [error, setError] = useState('')
  const load = () => api<DashboardData>('/dashboard').then(value => { setData(value); setError('') }).catch(e => setError(e.message))
  useEffect(() => { load() }, [])
  const semanticTotal = useMemo(() => data?.evidence.models.reduce((sum, model) => sum + model.semantic, 0) || 0, [data])

  return <div className="content dashboard-page">
    <PageHeader eyebrow="EVIDENCE DESK / 总览" title="对抗实验态势" description="从生成方向到模型失效证据，集中审阅每轮实验。" action={<button className="button secondary" onClick={load}><RefreshCw size={16}/>重新读取</button>}/>
    {error ? <div className="alert"><ScanSearch size={18}/><span>数据服务不可用。请确认 API 已启动后重新读取。</span></div> : <>
      <section className="reading-strip" aria-label="工作区核心读数">
        <Reading index="01" label="实验档案" value={data?.stats.runs ?? '--'} detail={`${data?.stats.running ?? 0} 个正在执行`} />
        <Reading index="02" label="候选题目" value={data?.stats.candidates ?? '--'} detail="已进入候选与正式题库" />
        <Reading index="03" label="可提交" value={data?.stats.submission_ready ?? '--'} detail="满足严格晋级条件" tone="positive" />
        <Reading index="04" label="语义失效" value={semanticTotal} detail={`来自 ${data?.evidence.run_id || '暂无评测'}`} tone="signal" />
      </section>

      <section className="evidence-board">
        <div className="board-heading"><div><span className="section-kicker">LATEST EVALUATION</span><h2>模型证据剖面</h2><p>{data?.evidence.run_id ? `最近分析：${data.evidence.run_id} · ${data.evidence.problems} 道题` : '还没有可用的 analysis.json'}</p></div><div className="board-key"><span><i className="key-pass"/>通过</span><span><i className="key-semantic"/>语义失败</span><span><i className="key-other"/>其他异常</span></div></div>
        <div className="chart-area">{data?.evidence.models.length ? <ResponsiveContainer width="100%" height="100%"><BarChart data={data.evidence.models} margin={{ top: 10, right: 10, left: -22, bottom: 0 }} barGap={2}><CartesianGrid vertical={false} stroke="#dce3e5" strokeDasharray="2 4"/><XAxis dataKey="model" tickFormatter={modelShort} tick={{ fontSize: 10, fill: '#53636d', fontFamily: 'IBM Plex Mono' }} axisLine={false} tickLine={false}/><YAxis allowDecimals={false} tick={{ fontSize: 9, fill: '#7d8a91' }} axisLine={false} tickLine={false}/><Tooltip contentStyle={{ borderRadius: 4, border: '1px solid #cfd8dc', fontSize: 11 }} cursor={{ fill: '#edf2f3' }}/><Bar dataKey="passed" stackId="evidence" fill="#16806b" radius={[2,2,0,0]}/><Bar dataKey="semantic" stackId="evidence" fill="#d85a3b"/><Bar dataKey="other" stackId="evidence" fill="#8a99a2"/></BarChart></ResponsiveContainer> : <Empty text="完成一次带分析的评测后，这里会出现模型证据图"/>}</div>
        <div className="leader-rail"><div className="leader-title">攻击分靠前</div>{data?.evidence.leaders.slice(0,3).map((item, index) => <Link key={item.problem} to={`/candidates/${encodeURIComponent(item.problem)}`}><span>{String(index + 1).padStart(2, '0')}</span><strong>{item.problem}</strong><b>{Number(item.attack_score || 0).toFixed(2)}</b></Link>)}</div>
      </section>

      <div className="dashboard-grid">
        <section className="panel runs-panel"><div className="panel-heading"><div><span className="section-kicker">RUN ARCHIVE</span><h2>最近运行</h2></div><Link to="/runs" className="text-link">全部档案 <ArrowRight size={15}/></Link></div><div className="run-list">{data?.runs.length ? data.runs.slice(0, 6).map(run => <RunRow key={run.run_id} run={run}/>) : <Empty text="还没有运行档案"/>}</div></section>
        <section className="panel candidate-rail"><div className="panel-heading"><div><span className="section-kicker">NEW SPECIMENS</span><h2>最新题目</h2></div><Link to="/candidates" className="text-link">进入题库 <ArrowRight size={15}/></Link></div><div className="candidate-list">{data?.recent_candidates.slice(0,5).map((item, index) => <Link to={`/candidates/${encodeURIComponent(item.id)}`} key={item.id}><span className="specimen-no">P-{String(index + 1).padStart(2, '0')}</span><div><strong>{item.title}</strong><small>{item.weaknesses.slice(0,2).join(' · ') || '尚未标注目标弱点'}</small></div><span className={`kind-mark ${item.kind}`}>{item.kind === 'reject' ? '退回' : '候选'}</span></Link>)}</div></section>
      </div>
    </>}
  </div>
}
