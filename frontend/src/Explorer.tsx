import { useState, useEffect, useRef } from 'react'
import {
  ArrowLeft,
  ArrowUpRight,
  GitPullRequest,
  CircleDot,
  Workflow,
  Sparkles,
  CircleCheck,
} from 'lucide-react'
import { stream, reason, type Entry, type Kind } from './api'

export const categories: Record<Kind, { name: string; icon: typeof GitPullRequest; tag: string }> = {
  'pull-requests': { name: '代码评审', icon: GitPullRequest, tag: 'Pull Requests' },
  issues: { name: '问题跟踪', icon: CircleDot, tag: 'Issues' },
  'workflow-runs': { name: '持续集成', icon: Workflow, tag: 'CI Runs' },
}
export const kinds = Object.keys(categories) as Kind[]
const captions: Record<string, string> = {
  failure_summary: '诊断摘要',
  blocking_reason: '阻塞依据',
  fix_steps: '修复步骤',
  debug_steps: '调试步骤',
  summary: '分析摘要',
  merge_recommendation: '合入建议',
  recommendation_reason: '判断依据',
  risk_points: '风险点',
  blocking_issues: '阻塞项',
  key_changes: '关键变更',
  test_suggestions: '测试建议',
  conclusion: '结论',
  conclusion_reason: '结论依据',
  priority: '优先级',
  category: '分类',
  suggested_owner: '建议负责人',
  action_items: '下一步',
  checklist: '排查清单',
  root_cause: '根因',
  failure_type: '失败类型',
  is_merge_blocking: '是否阻塞合并',
  fix_suggestions: '修复建议',
  confidence: '置信度',
  first_error: '首个错误',
  related_files: '相关文件',
  possible_causes: '可能原因',
  solution: '建议方案',
}
function Analysis({ path }: { path: string }) {
  const [trace, record] = useState<string[]>([])
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [result, finish] = useState<Record<string, unknown>>()
  const active = useRef<AbortController | null>(null)
  useEffect(() => () => active.current?.abort(), [])
  async function analyze() {
    const abort = new AbortController()
    active.current = abort
    setBusy(true)
    record([])
    finish(undefined)
    setError('')
    try {
      const data = await stream<{ result: Record<string, unknown> }>(
        path + '/analyze/stream',
        undefined,
        abort.signal,
        (type, data) => {
          if (type === 'trace') record((old) => [...old, String(data.title)])
        },
      )
      finish(data.result)
    } catch (e) {
      setError(abort.signal.aborted ? '已停止接收' : reason(e))
    } finally {
      setBusy(false)
    }
  }
  return (
    <>
      <button className="primary" onClick={() => (busy ? active.current?.abort() : analyze())}>
        <Sparkles size={16} />
        {busy ? '停止接收' : result ? '重新分析' : '开始分析'}
      </button>
      {error && <p role="alert">{error}</p>}
      {!!trace.length && (
        <details open={busy}>
          <summary>执行记录 · {trace.length}</summary>
          {trace.map((t, i) => (
            <p key={i}>{t}</p>
          ))}
        </details>
      )}
      {result && (
        <section className="report">
          <h3>
            <CircleCheck size={18} />
            分析结果
          </h3>
          {Object.entries(captions).map(([key, label]) => {
            const v = result[key]
            if (v == null || v === '' || (Array.isArray(v) && v.length === 0)) return null
            return (
              <div key={key}>
                <h4>{label}</h4>
                {Array.isArray(v) ? (
                  <ul>
                    {v.map((s, i) => (
                      <li key={i}>{typeof s === 'object' ? JSON.stringify(s) : String(s)}</li>
                    ))}
                  </ul>
                ) : typeof v === 'boolean' ? (
                  v ? (
                    '是'
                  ) : (
                    '否'
                  )
                ) : (
                  String(v)
                )}
              </div>
            )
          })}
          <details>
            <summary>完整结构化结果</summary>
            <pre>{JSON.stringify(result, null, 2)}</pre>
          </details>
        </section>
      )}
    </>
  )
}
export function Explorer({
  kind,
  items,
  ask,
}: {
  kind: Kind
  items: Entry[]
  ask: (value: string) => void
}) {
  const [selected, select] = useState<Entry>()
  const meta = categories[kind]
  const label = (v: Entry) => (v.number ? '#' + v.number + ' ' + v.title : v.name)
  return (
    <div className="explore">
      {selected ? (
        <>
          <button className="back" onClick={() => select(undefined)}>
            <ArrowLeft size={16} />
            返回{meta.name}
          </button>
          <h1>{label(selected)}</h1>
          <p>{selected.body}</p>
          {selected.logs_text && <pre>{selected.logs_text}</pre>}
          {selected.files?.map((f) => (
            <details key={f.filename}>
              <summary>
                {f.filename}{' '}
                <span>
                  +{f.additions} −{f.deletions}
                </span>
              </summary>
              <pre>{f.patch || '没有差异内容'}</pre>
            </details>
          ))}
          <button
            className="askChat"
            onClick={() => ask('分析 ' + meta.tag + ' ' + label(selected) + '，有哪些需要关注的地方？')}
          >
            带入对话
            <ArrowUpRight size={16} />
          </button>
          <Analysis path={kind + '/' + selected.id} />
        </>
      ) : (
        <>
          <h1>
            {meta.name} <small>{items.length}</small>
          </h1>
          <p>{meta.tag} · 选择一项查看详情与分析</p>
          {!items.length && <p>当前仓库没有记录。</p>}
          {items.map((v) => (
            <button key={v.id} className="entry" onClick={() => select(v)}>
              <meta.icon size={19} />
              <b>{label(v)}</b>
              <span className={v.conclusion || ''}>{v.conclusion || v.state || v.status}</span>
              <ArrowUpRight size={16} />
            </button>
          ))}
        </>
      )}
    </div>
  )
}
