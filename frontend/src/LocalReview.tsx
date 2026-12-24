import { useEffect, useRef, useState } from 'react'
import { ArrowLeft, Check, ChevronRight, Download, FileUp, GitCompare, RotateCw } from 'lucide-react'
import { reason } from './api'
import './review.css'

type Change = { path: string; status: 'A' | 'M' | 'T' | 'D'; added: number | null; deleted: number | null }
type State = 'pending' | 'checked' | 'followup'
type Decision = { state: State; note: string }
type Report = {
  snapshot: { format: string; base: string; head: string; files: Change[]; excluded: number }
  policy: string
  fingerprint: string
  tasks: { id: string; title: string; advice: string; evidence: number[] }[]
  checks: Record<string, Decision>
}
const MAX = 2 * 1024 * 1024
const labels = { pending: '待核对', checked: '已核对', followup: '需跟进' }
const kinds = { A: '新增', M: '修改', D: '删除', T: '改型' }

export function LocalReview() {
  const input = useRef<HTMLInputElement>(null)
  const [report, setReport] = useState<Report>()
  const [selected, select] = useState(0)
  const [error, fail] = useState('')
  const [busy, wait] = useState(false)
  const [query, filter] = useState('')
  const [dirty, mark] = useState(false)
  useEffect(() => {
    if (!dirty) return
    function warn(e: BeforeUnloadEvent) {
      e.preventDefault()
      e.returnValue = true
    }
    window.addEventListener('beforeunload', warn)
    return () => window.removeEventListener('beforeunload', warn)
  }, [dirty])
  async function load(file: File) {
    if (dirty && !confirm('尚有未导出的人工记录。放弃记录并导入新快照？')) return
    fail('')
    wait(true)
    try {
      if (file.size > MAX) throw new Error('文件超过 2 MiB。请缩小比较范围。')
      const response = await fetch('/api/local-reviews', {
        method: 'POST',
        body: file,
        headers: { 'Content-Type': 'application/json' },
        signal: AbortSignal.timeout(15000),
      })
      const data = await response.json()
      if (!response.ok) throw new Error(data.detail || '无法载入变更清单')
      setReport(data)
      select(0)
      filter('')
      mark(false)
    } catch (e) {
      fail(reason(e))
    } finally {
      wait(false)
    }
  }
  const task = report?.tasks[selected]
  const decision = task && report?.checks[task.id]
  function edit(change: Partial<Decision>) {
    if (!report || !task || !decision) return
    setReport({ ...report, checks: { ...report.checks, [task.id]: { ...decision, ...change } } })
    mark(true)
  }
  function save() {
    if (!report) return
    const { snapshot, checks, policy, fingerprint } = report
    const file = new Blob(
      [JSON.stringify({ format: 'devflow.review/v1', snapshot, checks, policy, fingerprint })],
      { type: 'application/json' },
    )
    if (file.size > MAX) {
      fail('记录连同快照超过 2 MiB，请精简备注或缩小范围。')
      return
    }
    const link = document.createElement('a')
    link.download = 'review-' + snapshot.base.slice(0, 8) + '-' + snapshot.head.slice(0, 8) + '.json'
    link.href = URL.createObjectURL(file)
    link.click()
    setTimeout(() => URL.revokeObjectURL(link.href), 30000)
    mark(false)
    fail('')
  }
  const files = report?.snapshot.files || []
  const sum = (key: 'added' | 'deleted') => files.reduce((total, row) => total + (row[key] || 0), 0)
  const count = (state: State) => Object.values(report?.checks || {}).filter((c) => c.state === state).length
  const visible =
    task?.evidence
      .map((i) => files[i])
      .filter((f) => f.path.toLowerCase().includes(query.trim().toLowerCase())) || []
  return (
    <div className="rv">
      <div className="rvbar">
        <button
          onClick={() => {
            if (!dirty || confirm('离开将丢失未导出的人工记录，确定离开？')) {
              mark(false)
              location.hash = ''
            }
          }}
        >
          <ArrowLeft size={16} /> DevFlow 工作台
        </button>
        <span>仅本机 · 不调用模型</span>
      </div>
      <div className="rvbody">
        <div className="rvhead">
          <div>
            <h1>本地变更复核</h1>
            <p>从两次 Git 提交生成核对清单，按证据逐项记录。</p>
          </div>
          <div className="rvactions">
            <input
              ref={input}
              hidden
              type="file"
              aria-label="选择 Git 快照"
              accept=".json,application/json"
              onChange={(e) => {
                const file = e.target.files?.[0]
                e.target.value = ''
                if (file) void load(file)
              }}
            />
            <button className="rvbtn" disabled={busy} onClick={() => input.current?.click()}>
              <FileUp size={16} />
              {busy ? '解析中…' : report ? '更换快照' : '导入快照或复核记录'}
            </button>
            {report && (
              <button className="rvbtn rvmain" disabled={busy} onClick={save}>
                <Download size={16} />
                导出复核记录
              </button>
            )}
          </div>
        </div>
        {error && <p role="alert">{error}</p>}
        {!report && (
          <section className="rvguide">
            <GitCompare size={34} />
            <h2>用自己的仓库开始</h2>
            <p>在 DevFlow 项目根目录运行，替换命令中的仓库路径。默认比较 HEAD 与它的第一个父提交。</p>
            <pre>python scripts/export_review.py --repo "D:\work\my-project" --out review.json</pre>
            <p>
              也可追加 <code>--base v1.0 --head main</code>。仅比较已提交内容，不读取工作区改动。
            </p>
            <p>
              检查生成的 JSON
              后再导入。文件包含提交标识、相对路径、状态、增删行数，不包含源码或作者。请勿导入含敏感信息的文件。
            </p>
          </section>
        )}
        {report && task && decision && (
          <>
            <div className="rvstats">
              <code title={report.snapshot.base + ' → ' + report.snapshot.head}>
                {report.snapshot.base.slice(0, 12)} → {report.snapshot.head.slice(0, 12)}
              </code>
              <strong>{files.length} 个文件</strong>
              <b className="rvplus">+{sum('added')}</b>
              <b className="rvminus">−{sum('deleted')}</b>
              <span>{report.snapshot.excluded} 个路径已隐藏 · 行数不含二进制</span>
            </div>
            <div className="rvgrid">
              <section className="rvlist">
                <div>
                  <h2>复核进度</h2>
                  <p>
                    {count('checked')} / {report.tasks.length} 已核对 · {count('followup')} 需跟进
                  </p>
                  <progress value={count('checked')} max={report.tasks.length} aria-label="复核进度" />
                </div>
                {report.tasks.map((t, i) => (
                  <button
                    key={t.id}
                    aria-pressed={i === selected}
                    onClick={() => {
                      select(i)
                      filter('')
                    }}
                  >
                    <span className={'rvstate ' + report.checks[t.id].state}>
                      {report.checks[t.id].state === 'checked' ? (
                        <Check size={14} />
                      ) : report.checks[t.id].state === 'followup' ? (
                        <RotateCw size={13} />
                      ) : (
                        i + 1
                      )}
                    </span>
                    <span>
                      {t.title}
                      <small>
                        {labels[report.checks[t.id].state]} · {t.evidence.length} 条证据
                      </small>
                    </span>
                    <ChevronRight size={14} />
                  </button>
                ))}
              </section>
              <section className="rvdetail">
                <h2>{task.title}</h2>
                <p>{task.advice}</p>
                {task.evidence.length > 0 && (
                  <>
                    <input
                      type="search"
                      aria-label="筛选证据"
                      placeholder="按路径筛选证据"
                      value={query}
                      onChange={(e) => filter(e.target.value)}
                    />
                    <div className="rvfiles" key={task.id}>
                      {!visible.length && <p>当前筛选没有匹配项</p>}
                      {visible.map((f) => (
                        <div key={f.path}>
                          <small>{kinds[f.status]}</small>
                          <code>{f.path}</code>
                          {f.added === null ? (
                            <small>二进制</small>
                          ) : (
                            <span>
                              <b className="rvplus">+{f.added}</b> <b className="rvminus">−{f.deleted}</b>
                            </span>
                          )}
                        </div>
                      ))}
                    </div>
                  </>
                )}
                <label>
                  人工复核备注
                  <textarea
                    maxLength={600}
                    rows={3}
                    disabled={busy}
                    value={decision.note}
                    onChange={(e) => edit({ note: e.target.value })}
                    placeholder="记录验证命令、结果、待办或负责人…"
                  />
                </label>
                <div className="rvactions">
                  {(Object.keys(labels) as State[]).map((key) => (
                    <button
                      className="rvbtn"
                      key={key}
                      aria-pressed={decision.state === key}
                      disabled={busy}
                      onClick={() => edit({ state: key })}
                    >
                      {labels[key]}
                    </button>
                  ))}
                </div>
              </section>
            </div>
            <p className="rvfoot" role="status">
              {dirty ? '有未导出的记录。' : ''} 仅做路径与规模分流，不判断代码正确性或允许合并。导出 JSON
              后可重新载入，服务端不保存。规则 {report.policy} · 快照 {report.fingerprint.slice(0, 12)}
            </p>
          </>
        )}
      </div>
    </div>
  )
}
