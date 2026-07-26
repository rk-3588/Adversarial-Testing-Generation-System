import { useEffect, useState } from 'react'
import { ArrowLeft, Ban, Check, Clock3, FileText, RefreshCw, ScanSearch } from 'lucide-react'
import { Link, useParams } from 'react-router-dom'
import { api, formatTime, ProblemEvidence } from '../api'
import { Empty, EvidenceMatrix, PageHeader, StatusPill } from '../components'

type Detail = { run_id: string; status: string; running: boolean; manifest: Record<string, any>; state: Record<string, any>; idea_events: any[]; stage_events: any[]; analysis_detail?: { problems?: ProblemEvidence[]; submission_ready_count?: number; total_problems?: number; total_provider_labels?: number; target_models?: string[] } }

export default function RunDetail() {
  const { runId } = useParams()
  const [run, setRun] = useState<Detail>()
  const [error, setError] = useState('')
  const load = () => api<Detail>(`/runs/${encodeURIComponent(runId!)}`).then(setRun).catch(e => setError(e.message))
  useEffect(() => { load() }, [runId])
  useEffect(() => { if (!run?.running) return; const es = new EventSource(`/api/runs/${encodeURIComponent(runId!)}/stream`); es.onmessage = () => load(); return () => es.close() }, [run?.running, runId])
  const cancel = () => api(`/runs/${runId}/cancel`, { method: 'POST' }).then(load)

  return <div className="content run-detail-page"><Link to="/runs" className="back-link"><ArrowLeft size={16}/>运行档案</Link>{error ? <div className="alert">无法读取该运行。请确认档案仍在 runs 目录中。</div> : run && <>
    <PageHeader eyebrow={`RUN DOSSIER / ${run.run_id}`} title={run.run_id} description={`${formatTime(run.manifest.created_at)} · 生成模型 ${run.manifest.generator_model || '未记录'}`} action={<div className="header-actions"><StatusPill status={run.status}/>{run.running ? <button className="button danger" onClick={cancel}><Ban size={16}/>停止实验</button> : <button className="button secondary" onClick={load}><RefreshCw size={16}/>重新读取</button>}</div>}/>
    <section className="run-meta" aria-label="运行参数"><div><span>IDEA SOURCE</span><strong>{run.manifest.ideas || '--'}</strong></div><div><span>循环 / 尝试</span><strong>{run.manifest.cycles ?? '--'} / {run.manifest.attempts ?? '--'}</strong></div><div><span>目标模型</span><strong>{String(run.manifest.target_models || '').split(',').filter(Boolean).length || '--'}</strong></div><div><span>IDEA 记录</span><strong>{run.idea_events.length}</strong></div></section>

    <div className="detail-grid"><section className="panel timeline-panel"><div className="panel-heading"><div><span className="section-kicker">IDEA LEDGER</span><h2>生成方向记录</h2><p>每条记录对应一个生成方向及其验证结论</p></div><Clock3 size={18}/></div><div className="timeline">{run.idea_events.length ? run.idea_events.map((event, i) => <div className="timeline-item" key={`${event.time}-${i}`}><div className={`timeline-node ${event.status === 'ok' ? 'success' : ''}`}>{event.status === 'ok' ? <Check size={14}/> : <FileText size={14}/>}</div><div className="timeline-body"><div className="timeline-top"><strong>{event.idea_id || '未命名方向'}</strong><span>{formatTime(event.time)}</span></div><p>{event.direction || event.summary?.valid_problem_ids?.join(', ') || event.status}</p><div className="event-tags"><span>{event.status === 'ok' ? '已验证' : event.status}</span>{event.summary?.valid_count !== undefined && <span>{event.summary.valid_count} 个有效题</span>}{event.elapsed_sec && <span>{event.elapsed_sec}s</span>}</div></div></div>) : <Empty text="该运行没有 idea 级事件"/>}</div></section>
      <aside className="panel analysis-panel"><div className="panel-heading"><div><span className="section-kicker">VERDICT</span><h2>判定摘要</h2></div><ScanSearch size={18}/></div>{run.analysis_detail ? <><div className="analysis-score"><strong>{run.analysis_detail.submission_ready_count ?? 0}</strong><span>满足晋级条件</span></div><div className="analysis-list"><div><span>已分析题目</span><b>{run.analysis_detail.total_problems ?? 0}</b></div><div><span>模型结果</span><b>{run.analysis_detail.total_provider_labels ?? '--'}</b></div><div><span>目标模型</span><b>{run.analysis_detail.target_models?.length ?? '--'}</b></div></div></> : <Empty text="尚未生成分析证据"/>}</aside></div>

    <section className="panel matrix-panel"><div className="panel-heading"><div><span className="section-kicker">MODEL × PROBLEM</span><h2>模型证据矩阵</h2><p>语义失败才构成有效对抗证据，运行或服务异常单独标记</p></div></div><EvidenceMatrix problems={run.analysis_detail?.problems || []}/></section>
  </>}</div>
}
