import { useEffect, useMemo, useState } from 'react'
import { ArrowDownWideNarrow, Search } from 'lucide-react'
import { Link } from 'react-router-dom'
import { api, CandidateSummary } from '../api'
import { Empty, PageHeader } from '../components'

export default function Candidates() {
  const [items, setItems] = useState<CandidateSummary[]>([])
  const [query, setQuery] = useState('')
  const [rejects, setRejects] = useState(true)
  const [oldest, setOldest] = useState(false)
  useEffect(() => { api<{ items: CandidateSummary[] }>('/candidates?limit=500').then(x => setItems(x.items)) }, [])
  const shown = useMemo(() => items.filter(item => (rejects || item.kind !== 'reject') && `${item.id} ${item.title} ${item.weaknesses.join(' ')}`.toLowerCase().includes(query.toLowerCase())).sort((a, b) => oldest ? (a.updated_at || 0) - (b.updated_at || 0) : (b.updated_at || 0) - (a.updated_at || 0)), [items, query, rejects, oldest])
  return <div className="content candidates-page"><PageHeader eyebrow="SPECIMEN LIBRARY / 题库" title="候选题证据库" description="按攻击目标检索题目，并进入详情审阅关联模型结果。"/><div className="toolbar"><label className="search"><Search size={17}/><input value={query} onChange={event => setQuery(event.target.value)} placeholder="搜索题目、弱点或 ID"/></label><label className="check"><input type="checkbox" checked={rejects} onChange={event => setRejects(event.target.checked)}/><span>显示退回题目</span></label><button className="button ghost" onClick={() => setOldest(value => !value)}><ArrowDownWideNarrow size={16}/>{oldest ? '最早更新' : '最近更新'}</button></div><section className="panel table-panel"><div className="table-wrap"><table><thead><tr><th>题目档案</th><th>归类</th><th>攻击目标</th><th>测试</th><th>证据文件</th></tr></thead><tbody>{shown.map(item => <tr key={`${item.kind}-${item.id}`}><td><Link className="table-title" to={`/candidates/${encodeURIComponent(item.id)}`}>{item.title}<span>{item.id}</span></Link></td><td><span className={`kind-label ${item.kind === 'reject' ? 'reject' : ''}`}>{item.kind === 'reject' ? '已退回' : item.kind === 'problem' ? '正式题' : '候选题'}</span></td><td><div className="tag-line">{item.weaknesses.slice(0, 3).map(x => <span key={x}>{x}</span>)}</div></td><td><span className="case-count">{item.tests}</span></td><td><code>{item.path}</code></td></tr>)}</tbody></table>{!shown.length && <Empty text="没有匹配的题目，请调整搜索或筛选条件"/>}</div></section></div>
}
