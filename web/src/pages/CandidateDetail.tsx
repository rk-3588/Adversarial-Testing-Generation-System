import { useEffect, useState } from 'react'
import { ArrowLeft, Braces, CheckCircle2, Code2, Copy, FlaskConical, ScanSearch } from 'lucide-react'
import { Link, useParams } from 'react-router-dom'
import { api, ProblemEvidence } from '../api'
import { Empty, EvidenceMatrix, PageHeader } from '../components'

type CandidateDetailData = { id: string; kind: string; path: string; data: any; evaluations: (ProblemEvidence & { run_id: string })[] }

export default function CandidateDetail() {
  const { candidateId } = useParams()
  const [item, setItem] = useState<CandidateDetailData>()
  const [copied, setCopied] = useState(false)
  useEffect(() => { api<CandidateDetailData>(`/candidates/${encodeURIComponent(candidateId!)}`).then(setItem) }, [candidateId])
  if (!item) return <div className="content"><div className="skeleton"/></div>
  const d = item.data
  const copy = async () => { await navigator.clipboard.writeText(d.reference_solution || ''); setCopied(true); setTimeout(() => setCopied(false), 1400) }

  return <div className="content candidate-detail-page"><Link to="/candidates" className="back-link"><ArrowLeft size={16}/>候选题库</Link><PageHeader eyebrow={`${item.kind.toUpperCase()} / PROBLEM DOSSIER`} title={d.title || item.id} description={item.id} action={<span className={`kind-label ${item.kind === 'reject' ? 'reject' : ''}`}>{item.kind === 'reject' ? '已退回' : item.kind === 'problems' ? '正式题' : '候选题'}</span>}/>
    <div className="problem-layout"><article className="panel statement-panel"><div className="panel-heading"><div><span className="section-kicker">SPECIFICATION</span><h2>题目定义</h2><p>{d.signature || '未提供函数签名'}</p></div><Code2 size={18}/></div><div className="statement">{d.statement || '该产物没有可展示的题面。'}</div><div className="subsection"><h3>攻击目标</h3><div className="tag-line large">{(d.target_weaknesses || []).map((x: string) => <span key={x}>{x}</span>)}</div></div><div className="subsection"><h3>覆盖要求</h3><div className="coverage-list">{(d.coverage_requirements || []).map((x: string) => <div key={x}><CheckCircle2 size={15}/>{x}</div>)}</div></div></article>
      <aside className="problem-side"><section className="panel test-panel"><div className="panel-heading"><div><span className="section-kicker">TEST SET</span><h2>测试构成</h2></div><Braces size={18}/></div><div className="test-count"><strong>{(d.public_tests || []).length + (d.hidden_tests || []).length}</strong><span>条验证用例</span></div><div className="mini-stats"><div><b>{(d.public_tests || []).length}</b><span>公开</span></div><div><b>{(d.hidden_tests || []).length}</b><span>隐藏</span></div></div></section><section className="panel code-panel"><div className="panel-heading"><div><span className="section-kicker">REFERENCE</span><h2>参考实现</h2></div><button className="icon-button" onClick={copy} title="复制参考实现" aria-label="复制参考实现"><Copy size={16}/></button></div><pre>{d.reference_solution || '--'}</pre>{copied && <div className="copy-toast">已复制参考实现</div>}</section></aside></div>

    <section className="panel candidate-evidence"><div className="panel-heading"><div><span className="section-kicker">EVALUATION HISTORY</span><h2>关联评测证据</h2><p>回答“哪些模型做错了，以及这道题为什么晋级或未晋级”</p></div><ScanSearch size={18}/></div>{item.evaluations.length ? <><div className="evaluation-runs">{item.evaluations.map(evaluation => <Link to={`/runs/${encodeURIComponent(evaluation.run_id)}`} key={evaluation.run_id}><FlaskConical size={15}/><span>{evaluation.run_id}</span><b>{evaluation.submission_ready ? '满足晋级' : `攻击分 ${Number(evaluation.attack_score || 0).toFixed(2)}`}</b></Link>)}</div><EvidenceMatrix compact problems={item.evaluations.map(evaluation => ({ ...evaluation, problem: evaluation.run_id }))}/></> : <Empty text="这道题尚未出现在分析报告中"/>}</section>
  </div>
}
