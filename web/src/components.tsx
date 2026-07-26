import { ArrowUpRight, Check, CheckCircle2, CircleAlert, Clock3, LoaderCircle, Minus, ServerCrash, X, XCircle } from 'lucide-react'
import { Link } from 'react-router-dom'
import { formatTime, ProblemEvidence, ProviderResult, RunSummary } from './api'

export function PageHeader({ eyebrow, title, description, action }: { eyebrow: string; title: string; description?: string; action?: React.ReactNode }) {
  return <div className="page-header"><div className="page-heading"><div className="eyebrow">{eyebrow}</div><h1>{title}</h1>{description && <p>{description}</p>}</div>{action}</div>
}

export function StatusPill({ status }: { status: string }) {
  const running = status === 'running'
  const good = status === 'completed' || status === 'ok'
  return <span className={`status-pill ${running ? 'running' : good ? 'good' : 'muted'}`}>
    {running ? <LoaderCircle size={13}/> : good ? <CheckCircle2 size={13}/> : <CircleAlert size={13}/>} {running ? '执行中' : good ? '已完成' : status === 'partial' ? '局部产物' : '有警告'}
  </span>
}

export function Reading({ index, label, value, detail, tone = '' }: { index: string; label: string; value: string | number; detail: string; tone?: string }) {
  return <div className={`reading ${tone}`}><div className="reading-index">{index}</div><div className="reading-label">{label}</div><div className="reading-value">{value}</div><div className="reading-detail">{detail}</div></div>
}

export function RunRow({ run }: { run: RunSummary }) {
  return <Link className="run-row" to={`/runs/${encodeURIComponent(run.run_id)}`}><div className="run-main"><div className="run-index">{String(run.idea_event_count).padStart(2, '0')}</div><div><strong>{run.run_id}</strong><span>{formatTime(run.created_at)} · {run.idea_event_count} 个 idea</span></div></div><div className="run-count"><strong>{run.candidate_count}</strong><span>候选</span></div><StatusPill status={run.status}/><ArrowUpRight size={17} className="row-arrow"/></Link>
}

function verdict(result?: ProviderResult) {
  if (!result) return { key: 'none', label: '无记录', icon: <Minus size={13}/> }
  if (result.failure_type === 'passed') return { key: 'pass', label: '通过', icon: <Check size={13}/> }
  if (result.failure_type === 'wrong_output') return { key: 'semantic', label: '语义失败', icon: <X size={13}/> }
  const labels: Record<string, string> = { solve_timeout: '求解超时', response_truncated: '响应截断', infrastructure_error: '服务异常', runtime_error: '运行错误', extraction_error: '提取失败', forbidden_pattern: '违反约束' }
  return { key: 'infra', label: labels[result.failure_type || ''] || '其他异常', icon: <ServerCrash size={13}/> }
}

export function EvidenceMatrix({ problems, compact = false }: { problems: ProblemEvidence[]; compact?: boolean }) {
  const models = Array.from(new Set(problems.flatMap(problem => (problem.providers || []).map(provider => provider.label))))
  if (!problems.length || !models.length) return <Empty text="还没有可比较的模型评测证据"/>
  return <div className={`evidence-matrix ${compact ? 'compact' : ''}`}>
    <div className="matrix-grid" style={{ gridTemplateColumns: `minmax(210px, 1.5fr) repeat(${models.length}, minmax(92px, 1fr))` }}>
      <div className="matrix-corner"><span>题目 / 模型</span><small>{problems.length} × {models.length}</small></div>
      {models.map(model => <div className="matrix-model" key={model} title={model}>{model}</div>)}
      {problems.map(problem => <div className="matrix-row" key={problem.problem} style={{ display: 'contents' }}>
        <div className="matrix-problem">{compact ? <strong>{problem.problem}</strong> : <Link to={`/candidates/${encodeURIComponent(problem.problem)}`}>{problem.problem}</Link>}<span>攻击分 {Number(problem.attack_score || 0).toFixed(2)}</span></div>
        {models.map(model => { const result = problem.providers?.find(provider => provider.label === model); const state = verdict(result); return <div className={`matrix-cell ${state.key}`} key={model} title={result?.reason || state.label}>{state.icon}<span>{state.label}</span></div> })}
      </div>)}
    </div>
    <div className="matrix-legend"><span><i className="pass"/>通过</span><span><i className="semantic"/>语义失败</span><span><i className="infra"/>运行或服务异常</span><span><i className="none"/>无记录</span></div>
  </div>
}

export function Empty({ text, action }: { text: string; action?: React.ReactNode }) { return <div className="empty"><XCircle size={20}/><span>{text}</span>{action}</div> }
