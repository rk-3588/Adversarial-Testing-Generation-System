import { useEffect, useMemo, useState } from 'react'
import { RefreshCw, Search } from 'lucide-react'
import { api, RunSummary } from '../api'
import { Empty, PageHeader, RunRow } from '../components'

export default function Runs() {
  const [items, setItems] = useState<RunSummary[]>([])
  const [filter, setFilter] = useState('all')
  const [query, setQuery] = useState('')
  const load = () => api<{ items: RunSummary[] }>('/runs').then(x => setItems(x.items))
  useEffect(() => { load() }, [])
  const shown = useMemo(() => items.filter(run => (filter === 'all' || (filter === 'running' ? run.running : run.status === 'completed')) && run.run_id.toLowerCase().includes(query.toLowerCase())), [items, filter, query])
  return <div className="content runs-page"><PageHeader eyebrow="RUN ARCHIVE / 运行" title="实验运行档案" description="按 idea 事件审阅每次生成，定位对应的模型评测证据。" action={<button className="button secondary" onClick={load}><RefreshCw size={16}/>重新读取</button>}/><div className="toolbar"><div className="segmented"><button className={filter === 'all' ? 'active' : ''} onClick={() => setFilter('all')}>全部 <small>{items.length}</small></button><button className={filter === 'running' ? 'active' : ''} onClick={() => setFilter('running')}>执行中</button><button className={filter === 'completed' ? 'active' : ''} onClick={() => setFilter('completed')}>已完成</button></div><label className="search compact"><Search size={16}/><input value={query} onChange={event => setQuery(event.target.value)} placeholder="查找运行 ID"/></label></div><section className="panel archive-panel"><div className="archive-head"><span>运行标识</span><span>候选</span><span>状态</span><span/></div><div className="run-list">{shown.length ? shown.map(run => <RunRow run={run} key={run.run_id}/>) : <Empty text="没有符合当前条件的运行"/>}</div></section></div>
}
