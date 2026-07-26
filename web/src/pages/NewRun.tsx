import { FormEvent, useState } from 'react'
import { ArrowRight, Info, Play, ShieldAlert } from 'lucide-react'
import { useNavigate } from 'react-router-dom'
import { api } from '../api'
import { PageHeader } from '../components'

export default function NewRun() {
  const navigate = useNavigate()
  const [form, setForm] = useState({ run_id: '', ideas: 'ideas/seed_ideas.jsonl', cycles: 1, attempts: 2, max_valid: 3, evaluate: false, analyze: false })
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const update = (key: string, value: unknown) => setForm({ ...form, [key]: value })
  const submit = (event: FormEvent) => {
    event.preventDefault(); setBusy(true); setError('')
    api<{ run_id: string }>('/runs', { method: 'POST', body: JSON.stringify(form) }).then(result => navigate(`/runs/${result.run_id}`)).catch(reason => { setError(reason.message); setBusy(false) })
  }
  return <div className="content new-run-page"><PageHeader eyebrow="NEW EXPERIMENT / 新建" title="启动对抗实验" description="选择 idea 文件和评测范围，建立一份新的实验档案。"/><form className="new-run-layout" onSubmit={submit}>
    <section className="panel form-panel"><div className="form-section"><h2>实验身份</h2><label>运行 ID <span>可选</span><input value={form.run_id} onChange={event => update('run_id', event.target.value)} placeholder="例如 teacher_review_001"/></label><label>Ideas 文件<input value={form.ideas} onChange={event => update('ideas', event.target.value)}/><small>填写项目目录内的 JSONL 文件路径。</small></label></div>
      <div className="form-section"><h2>生成参数</h2><div className="input-grid"><label>循环次数<input type="number" min="1" max="10" value={form.cycles} onChange={event => update('cycles', Number(event.target.value))}/></label><label>每个 idea 尝试<input type="number" min="1" max="10" value={form.attempts} onChange={event => update('attempts', Number(event.target.value))}/></label><label>最多有效题目<input type="number" min="1" max="50" value={form.max_valid} onChange={event => update('max_valid', Number(event.target.value))}/></label></div></div>
      <div className="form-section"><h2>后续阶段</h2><label className="toggle"><input type="checkbox" checked={form.evaluate} onChange={event => update('evaluate', event.target.checked)}/><span><b>运行多模型评测</b><small>会调用外部模型并产生 API 消耗</small></span></label><label className="toggle"><input type="checkbox" checked={form.analyze} onChange={event => update('analyze', event.target.checked)}/><span><b>生成分析报告</b><small>建议与评测同时开启</small></span></label></div>
      {error && <div className="alert"><ShieldAlert size={17}/>实验未启动，请检查文件路径和当前运行状态。</div>}<button className="button primary submit" disabled={busy}><Play size={17}/>{busy ? '正在启动…' : '启动实验'}<ArrowRight size={16}/></button></section>
    <aside className="panel run-notice"><div className="notice-icon"><Info size={20}/></div><h2>实验记录</h2><p>每个生成方向会独立记录候选题、验证结论和耗时，完成评测后追加模型证据。</p><div className="notice-rule"/><h3>执行边界</h3><ul><li>同一时刻只执行一个实验</li><li>评测会产生外部模型调用</li><li>停止实验不会删除已有档案</li></ul></aside>
  </form></div>
}
