import { useState } from 'react'
import { ArrowLeft } from 'lucide-react'
import snapshot from '../../eval/code_review/flash.json'
import './model-review.css'

type Row = (typeof snapshot.rows)[number]
function mismatch(r: Row) {
  return r.expected?.category !== r.model?.category || r.expected?.line !== r.model?.line
}
const pct = (n: number) => (100 * n).toFixed(1).replace(/\.0$/, '') + '%'
const labels: Record<string, string> = {
  units: '单位',
  boundary: '边界',
  nulls: '空值',
  ordering: '顺序',
  state: '状态',
  aggregation: '聚合',
}

export function ModelReview() {
  const { summary, rows } = snapshot
  const [only, filter] = useState(true)
  const shown = only ? rows.filter(mismatch) : rows
  const [id, select] = useState('')
  const row = shown.find((r) => r.id === id) ?? shown[0]
  function evidence(title: string, finding: Row['model']) {
    return (
      <div>
        <strong>{title}</strong>
        <p>
          {finding ? labels[finding.category] + ' · L' + finding.line + '　' + finding.reason : '未标记问题'}
        </p>
      </div>
    )
  }
  return (
    <div className="mlab">
      <div className="rvbar">
        <button onClick={() => (location.hash = '')}>
          <ArrowLeft size={16} />
          DevFlow 工作台
        </button>
        <span>历史实测 · 浏览本页不调用模型</span>
      </div>
      <div className="rvbody">
        <small>
          REVIEW LAB　/　{snapshot.split.toUpperCase()}　·　{snapshot.dataset.slice(0, 12)}
        </small>
        <h1>代码审查评测</h1>
        <p>
          同一组 {rows.length} 条合成变更，10 组正反例。比较新增行规则和 DeepSeek V4.1
          Flash；不代表真实仓库缺陷检出率。
        </p>
        <div className="mtable">
          <div>
            <b>审查方式</b>
            <b>有无问题</b>
            <b>严格匹配</b>
            <b>误报 / 漏报</b>
            <b>模型费估算</b>
          </div>
          {[summary.rule, summary.model].map((m, i) => (
            <div key={i}>
              <b>{i ? 'V4.1 Flash' : '新增行规则'}</b>
              <span>{pct(m.accuracy)}</span>
              <span>{pct(m.exact)}</span>
              <span>
                {m.fp} / {m.fn}
              </span>
              <span>{i ? '¥' + summary.cost_cny.toFixed(5) : '¥0'}</span>
            </div>
          ))}
        </div>
        <p>
          严格匹配同时核对类别和新增行号。输入 {summary.input_tokens} tokens（缓存命中 {summary.cache_hits}
          ），输出 {summary.output_tokens}，按高峰价估算，不是账单。
        </p>
        <div className="mtools">
          <h2>逐条复核</h2>
          <button
            onClick={() => {
              filter(!only)
              select('')
            }}
          >
            {only ? '查看全部样例' : '只看模型偏差'}
          </button>
        </div>
        <div className="mgrid">
          <div className="mlist">
            {shown.map((r) => (
              <button key={r.id} aria-pressed={row.id === r.id} onClick={() => select(r.id)}>
                <b>{r.path}</b>
                <small>
                  {r.id} · {mismatch(r) ? '需复核' : '匹配'}
                </small>
              </button>
            ))}
          </div>
          <div className="mcase">
            <h3>{row.path}</h3>
            <p>{row.requirement}</p>
            <pre>
              {row.diff.split('\n').map((s, i) => (
                <span className={s.startsWith('+') ? 'madd' : s.startsWith('-') ? 'mdel' : ''} key={i}>
                  {s + '\n'}
                </span>
              ))}
            </pre>
            {evidence('参考标注', row.expected)}
            {evidence('新增行规则', row.rule)}
            {evidence('V4.1 Flash', row.model)}
            <small>
              响应 {row.latency_ms} ms　·　输入 {row.input_tokens}　/　输出 {row.output_tokens} tokens
            </small>
          </div>
        </div>
      </div>
    </div>
  )
}
