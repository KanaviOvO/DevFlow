import { useEffect, useState, useRef } from 'react'
import { createRoot } from 'react-dom/client'
import Markdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import {
  ArrowUp,
  Check,
  ChevronDown,
  ChevronRight,
  CircleDot,
  Copy,
  GitBranch,
  GitCompare,
  GitPullRequest,
  Layers,
  Menu,
  MessageSquare,
  MessagesSquare,
  PanelLeft,
  Plus,
  RefreshCw,
  RotateCw,
  Sparkles,
  Square,
  ThumbsDown,
  ThumbsUp,
  Trash2,
  Workflow,
  X,
  BookOpen,
  Terminal,
  Command,
  BotMessageSquare,
} from 'lucide-react'
import {
  api,
  reason,
  stream,
  type Entry,
  type Feedback,
  type Final,
  type Kind,
  type Message,
  type Rating,
  type Repo,
  type Runtime,
  type Thread,
} from './api'
import { categories, Explorer, kinds } from './Explorer'
import { Mark, Bot } from './Mark'
import './style.css'
import { LocalReview } from './LocalReview'
import { ModelReview } from './ModelReview'

function Answer({
  msg,
  scope,
}: {
  msg: Message & { rating?: Rating }
  scope: { repo_id: string; conversation_id: string }
}) {
  const [rating, rate] = useState(msg.rating)
  const [sending, wait] = useState(false)
  const [error, fail] = useState('')
  const [copied, copy] = useState(false)
  useEffect(() => rate(msg.rating), [msg.rating])
  async function vote(next: Rating) {
    wait(true)
    fail('')
    try {
      const vote = await api<Feedback>('chat/feedback', {
        ...scope,
        assistant_message_id: msg.id,
        rating: next,
      })
      rate(vote.rating)
    } catch (e) {
      fail(reason(e))
    } finally {
      wait(false)
    }
  }
  async function clipboard() {
    try {
      await navigator.clipboard.writeText(msg.content)
      copy(true)
      setTimeout(() => copy(false), 2000)
    } catch {
      fail('复制失败，请选中文字后手动复制')
    }
  }
  return (
    <div className="answer">
      <h3>
        <Mark /> DevFlow {msg.route === 'error' && <small role="alert">请求失败</small>}
      </h3>
      {!!msg.tool_calls?.length && (
        <details>
          <summary>工具调用 · {msg.tool_calls.length}</summary>
          {msg.tool_calls.map((tool, i) => (
            <p key={i}>
              {tool.tool_name} · {tool.status} {tool.error}
            </p>
          ))}
        </details>
      )}
      <div className="markdown">
        <Markdown
          remarkPlugins={[remarkGfm]}
          skipHtml
          components={{
            img: () => null,
            a: (props) => (
              <a href={props.href} target="_blank" rel="noopener noreferrer">
                {props.children}
              </a>
            ),
          }}
        >
          {msg.content}
        </Markdown>
      </div>
      {!!msg.citations?.length && (
        <details className="sources">
          <summary>引用来源 · {msg.citations.length}</summary>
          {msg.citations.map((c, i) => (
            <p key={i}>
              {i + 1}. {String(c.title || c.id || '来源')} <small>{c.type}</small>
            </p>
          ))}
        </details>
      )}
      <div className="feedback">
        <button aria-label="复制回答" onClick={clipboard}>
          {copied ? <Check /> : <Copy />}
        </button>
        <button
          aria-label="有帮助"
          disabled={sending}
          aria-pressed={rating === 'helpful'}
          onClick={() => vote('helpful')}
        >
          <ThumbsUp />
        </button>
        <button
          aria-label="没帮助"
          disabled={sending}
          aria-pressed={rating === 'unhelpful'}
          onClick={() => vote('unhelpful')}
        >
          <ThumbsDown />
        </button>
        {rating && <small>反馈已记录</small>}
        {error && <span role="alert">{error}</span>}
      </div>
    </div>
  )
}

type Rated = Message & { rating?: Rating }
type Plan = { answer: string; plan: Record<string, unknown>; conversation_id: string }

function PlanDialog({
  value,
  cancel,
  confirm,
}: {
  value: Plan
  cancel: () => void
  confirm: () => void
}) {
  const ref = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    ref.current?.showModal()
  }, [])
  return (
    <dialog className="plan" ref={ref} onCancel={cancel} aria-labelledby="plan-title">
      <h2 id="plan-title">确认评审计划</h2>
      <div>{value.answer}</div>
      <footer>
        <button onClick={cancel}>返回修改</button>
        <button className="primary" onClick={confirm}>
          确认执行
        </button>
      </footer>
    </dialog>
  )
}
function Chat({
  repo,
  thread,
  runtime,
  locked,
  onLock,
  updated,
  draft,
  setDraft,
  list,
}: {
  repo: Repo
  thread: Thread
  runtime: Runtime
  locked: boolean
  onLock: (x: boolean) => void
  updated: () => void
  draft: string
  setDraft: (v: string) => void
  list: Record<Kind, Entry[]>
}) {
  const scope = { repo_id: repo.id, conversation_id: thread.id }
  const query = new URLSearchParams(scope)
  const [messages, setMessages] = useState<Rated[]>([])
  const [loading, load] = useState(true)
  const [initError, setInitError] = useState('')
  const [error, fail] = useState('')
  const [live, show] = useState('')
  const [step, setStep] = useState('')
  const [retry, reload] = useState(0)
  const [batch, setBatch] = useState(0)
  const [more, canPage] = useState(false)
  const [paging, page] = useState(false)
  const [suggestions, suggest] = useState<string[]>([])
  const [suggesting, request] = useState(false)
  const [planning, planMode] = useState(false)
  const [proposal, review] = useState<Plan>()
  const [preparing, prepare] = useState(false)
  const abort = useRef<AbortController | null>(null)
  const bottom = useRef<HTMLDivElement>(null)
  const field = useRef<HTMLTextAreaElement>(null)
  const chat = useRef<HTMLDivElement>(null)
  const stick = useRef(true)
  const empty = !messages.length
  const pr = list['pull-requests'][0]?.number
  const issue = list.issues.find((x) => x.state === 'open')?.number
  const defaults = [
    pr ? '评审 PR #' + pr + ' 的改动与风险' : '评审最新的 PR',
    '定位最近一次 CI 失败的原因',
    issue ? '分析 Issue #' + issue + ' 的优先级' : '梳理未关闭的 Issue',
    '总结当前仓库的健康状况',
  ]
  const icons = [GitPullRequest, Workflow, CircleDot, Layers]
  async function refresh() {
    request(true)
    fail('')
    try {
      const result = await api<{ suggestions: string[] }>('chat/recommendations', {
        repo_id: repo.id,
        exclude: suggestions.length ? suggestions : defaults,
        limit: 4,
      })
      suggest(result.suggestions)
    } catch (e) {
      fail(reason(e))
    } finally {
      request(false)
    }
  }
  async function history(before: string | undefined, signal?: AbortSignal) {
    const args = new URLSearchParams(scope)
    args.set('limit', '40')
    if (before) args.set('before_message_id', before)
    const [timeline, ratings] = await Promise.all([
      api<Message[]>('chat/history?' + args, undefined, signal),
      api<Feedback[]>('chat/feedback?' + query + '&limit=500', undefined, signal),
    ])
    if (signal?.aborted) return
    const items = timeline.map((m) => ({
      ...m,
      rating: ratings.find((r) => r.assistant_message_id === m.id)?.rating,
    }))
    canPage(items.length === 40)
    setMessages((old) => (before ? [...items, ...old] : items))
  }
  useEffect(() => {
    const controller = new AbortController()
    setInitError('')
    load(true)
    history(undefined, controller.signal)
      .catch((e) => {
        if (!controller.signal.aborted) setInitError(reason(e))
      })
      .finally(() => {
        if (!controller.signal.aborted) load(false)
      })
    return () => {
      controller.abort()
      abort.current?.abort()
    }
  }, [retry])
  useEffect(() => {
    if (stick.current) bottom.current?.scrollIntoView({ block: 'end' })
  }, [loading, messages, live, step])
  useEffect(() => {
    if (field.current) {
      field.current.style.height = 'auto'
      field.current.style.height = Math.min(field.current.scrollHeight, 150) + 'px'
    }
  }, [draft, empty, loading])
  async function older() {
    page(true)
    const el = chat.current!,
      old = el.scrollHeight
    stick.current = false
    try {
      await history(messages[0].id)
      requestAnimationFrame(() => {
        el.scrollTop += el.scrollHeight - old
      })
    } catch (e) {
      fail(reason(e))
    } finally {
      page(false)
    }
  }
  async function submit() {
    if (!planning) return send(draft)
    if (!draft.trim() || locked || paging || preparing) return
    prepare(true)
    onLock(true)
    fail('')
    const controller = new AbortController()
    abort.current = controller
    try {
      const value = await api<Plan>(
        'chat/plan',
        { ...scope, message: draft.trim() },
        AbortSignal.any([controller.signal, AbortSignal.timeout(90000)]),
      )
      if (value.conversation_id !== thread.id) throw new Error('会话已变化，请刷新后重试')
      review(value)
    } catch (e) {
      fail(controller.signal.aborted ? '已停止规划' : reason(e))
    } finally {
      abort.current = null
      onLock(false)
      prepare(false)
    }
  }
  async function send(value: string, plan?: Plan) {
    const text = value.trim()
    if (!text || locked || paging || abort.current) return
    const controller = new AbortController()
    abort.current = controller
    onLock(true)
    fail('')
    show('')
    setDraft('')
    setStep('正在读取仓库上下文…')
    stick.current = true
    setMessages((old) => [...old, { role: 'user', id: 'local-' + batch, content: text }])
    setBatch((n) => n + 1)
    try {
      const result = await stream<Final>(
        plan ? 'chat/plan/execute/stream' : 'chat/stream',
        { ...scope, message: text, workflow_spec: plan?.plan },
        controller.signal,
        (type, event) => {
          if (type === 'tool_use') setStep('正在调用 ' + String(event.tool_name || '工具'))
          if (type === 'tool_result') setStep('正在整理证据…')
          if (type === 'delta') show((s) => s + String(event.content || ''))
        },
      )
      setMessages((old) => [
        ...old,
        { ...result, id: result.message_id, content: result.answer, role: 'assistant' },
      ])
    } catch (e) {
      fail(controller.signal.aborted ? '已停止接收，后端可能仍在处理。' : reason(e))
      setDraft(text)
      await history(undefined).catch(() => {})
    } finally {
      show('')
      setStep('')
      abort.current = null
      onLock(false)
      updated()
      requestAnimationFrame(() => field.current?.focus())
    }
  }
  if (loading) return <div className="center">正在读取会话…</div>
  if (initError)
    return (
      <div className="center" role="alert">
        {initError}
        <button onClick={() => reload(retry + 1)}>重试</button>
      </div>
    )
  const composer = (
    <div className="composerWrap">
      {proposal && (
        <PlanDialog
          value={proposal}
          cancel={() => review(undefined)}
          confirm={() => {
            review(undefined)
            planMode(false)
            void send(draft, proposal)
          }}
        />
      )}
      {error && (
        <div role="alert">
          {error}
          <button onClick={() => reload(retry + 1)}>重新同步</button>
        </div>
      )}
      <form
        className="composer"
        onSubmit={(e) => {
          e.preventDefault()
          void submit()
        }}
      >
        <textarea
          ref={field}
          rows={2}
          readOnly={preparing}
          maxLength={6000}
          value={draft}
          placeholder={
            planning
              ? '例如：审查 PR #8 和 CI，判断是否可以合入…'
              : '询问代码、PR、Issue 或 CI 运行情况…'
          }
          aria-label="输入问题"
          onChange={(e) => setDraft(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
              e.preventDefault()
              void submit()
            }
          }}
        />
        <div className="bar">
          <span className="chip">
            <GitBranch size={15} />
            {repo.default_branch || repo.name}
          </span>
          <span className="divider" />
          <span className="mode">
            <Sparkles size={15} />
            {runtime.model || '本地证据'}
          </span>
          <button
            type="button"
            className="plan-toggle"
            aria-pressed={planning}
            disabled={locked}
            onClick={() => planMode(!planning)}
            title="先生成可审阅的任务列表，确认后再执行"
          >
            <Workflow size={15} />
            {preparing ? '正在规划…' : planning ? '先规划再执行' : '多智能体评审'}
          </button>
          <div className="grow" />
          {locked ? (
            <button
              type="button"
              key="stop"
              className="send"
              aria-label="停止接收"
              onClick={() => abort.current?.abort()}
            >
              <Square size={15} fill="currentColor" />
            </button>
          ) : (
            <button key="send" className="send" disabled={!draft.trim() || paging} aria-label="发送">
              <ArrowUp size={21} />
            </button>
          )}
        </div>
      </form>
    </div>
  )
  if (empty)
    return (
      <div className="intro">
        <div className="landing">
          <Bot />
          <h1>今天想从哪里开始？</h1>
          <p>我可以帮你评审代码、排查构建失败，或梳理仓库里的问题。</p>
          {composer}
          <div className="suggestHead">
            <span>试试这样问</span>
            <button disabled={suggesting} onClick={refresh}>
              <RefreshCw size={14} />
              换一批
            </button>
          </div>
          <div className="suggestions">
            {(suggestions.length ? suggestions : defaults).map((label, i) => {
              const Icon = icons[i % 4]
              return (
                <button
                  key={i}
                  disabled={locked}
                  onClick={() => {
                    setDraft(label)
                    field.current?.focus()
                  }}
                >
                  <span>
                    <Icon size={17} />
                  </span>
                  {label}
                  <ChevronRight size={16} />
                </button>
              )
            })}
          </div>
        </div>
      </div>
    )
  return (
    <>
      <div
        className="timeline"
        ref={chat}
        onScroll={(e) => {
          const t = e.currentTarget
          stick.current = t.scrollHeight - t.scrollTop - t.clientHeight < 110
        }}
      >
        <div className="flow">
          {more && (
            <button disabled={paging} onClick={older}>
              加载更早的消息
            </button>
          )}
          {messages.map((m) =>
            m.role === 'user' ? (
              <div className="user" key={m.id}>
                {m.content}
              </div>
            ) : (
              <Answer key={m.id} msg={m} scope={scope} />
            ),
          )}
          {locked && (
            <div className="answer live" role="status">
              <h3>
                <Mark />
                DevFlow
              </h3>
              {live || step}
            </div>
          )}
          <div ref={bottom} />
        </div>
      </div>
      <div className="dock">
        {composer}
        <small>Enter 发送 · Shift + Enter 换行</small>
      </div>
    </>
  )
}

function Workspace({
  repo,
  repos,
  runtime,
  choose,
}: {
  repo: Repo
  repos: Repo[]
  runtime: Runtime
  choose: (id: string) => void
}) {
  const [threads, setThreads] = useState<Thread[]>([])
  const [id, select] = useState('')
  const [view, switchTo] = useState<Kind | 'chat'>('chat')
  const [list, setList] = useState<Record<Kind, Entry[]>>({
    'pull-requests': [],
    issues: [],
    'workflow-runs': [],
  })
  const [draft, setDraft] = useState('')
  const [locked, lock] = useState(false)
  const [menu, toggle] = useState(false)
  const [small, collapse] = useState(false)
  const [error, fail] = useState('')
  const [pending, setPending] = useState(false)
  const path = 'repos/' + repo.id
  const url = path + '/conversations'
  const key = 'devflow.thread.' + repo.id
  const active = threads.find((t) => t.id === id)
  const disabled = locked || pending
  async function sync(prefer?: string) {
    const rows = await api<Thread[]>(url)
    setThreads(rows)
    select(rows.find((t) => t.id === prefer)?.id || rows[0]?.id || '')
  }
  async function init() {
    fail('')
    setPending(true)
    try {
      await sync(sessionStorage.getItem(key) || '')
      const [prs, issues, runs] = await Promise.all(kinds.map((k) => api<Entry[]>(path + '/' + k)))
      setList({ 'pull-requests': prs, issues, 'workflow-runs': runs })
    } catch (e) {
      fail(reason(e))
    } finally {
      setPending(false)
    }
  }
  useEffect(() => {
    void init()
  }, [])
  useEffect(() => {
    if (id) sessionStorage.setItem(key, id)
  }, [id])
  function jump(next: string) {
    if (next !== id) setDraft('')
    select(next)
    switchTo('chat')
    toggle(false)
  }
  async function add() {
    setPending(true)
    fail('')
    try {
      const t = await api<Thread>(url, {})
      setThreads((old) => [t, ...old])
      jump(t.id)
    } catch (e) {
      fail(reason(e))
    } finally {
      setPending(false)
    }
  }
  async function remove(t: Thread) {
    if (!confirm('删除「' + t.title + '」和其中的消息？此操作无法撤销。')) return
    setPending(true)
    fail('')
    try {
      const result = await api<{ active_conversation_id: string; conversations: Thread[] }>(
        url + '/' + t.id,
        undefined,
        undefined,
        'DELETE',
      )
      setThreads(result.conversations)
      if (t.id === id) jump(result.active_conversation_id)
    } catch (e) {
      fail(reason(e))
    } finally {
      setPending(false)
    }
  }
  return (
    <div className={'app ' + (menu ? 'mobileOpen ' : '') + (small ? 'closed' : '')}>
      {menu && <button className="shade" aria-label="关闭菜单" onClick={() => toggle(false)} />}
      <aside className="side">
        <div className="brand">
          <Mark />
          DevFlow
          <div className="grow" />
          <button aria-label="折叠侧栏" className="desktop" onClick={() => collapse(true)}>
            <PanelLeft size={17} />
          </button>
          <button className="mobile" aria-label="关闭侧栏" onClick={() => toggle(false)}>
            <X size={18} />
          </button>
        </div>
        <div className="repo">
          <span>
            <Command size={18} />
          </span>
          <b>{repo.name}</b>
          <ChevronDown size={16} />
          <select
            disabled={disabled}
            value={repo.id}
            aria-label="切换仓库"
            onChange={(e) => choose(e.target.value)}
          >
            {repos.map((r) => (
              <option key={r.id} value={r.id}>
                {r.full_name}
              </option>
            ))}
          </select>
        </div>
        <button className="primary" disabled={disabled} onClick={add}>
          <Plus size={19} />
          新建对话
        </button>
        <nav>
          <button className={view === 'chat' ? 'active' : ''} onClick={() => jump(id)}>
            <MessagesSquare />
            智能对话
          </button>
          <button disabled={disabled} onClick={() => { location.hash = 'local-review' }}>
            <GitCompare />
            本地变更复核
          </button>
          <button disabled={disabled} onClick={() => { location.hash = 'model-review' }}>
            <Layers />
            审查评测
          </button>
          {kinds.map((kind) => {
            const meta = categories[kind]
            return (
              <button
                disabled={disabled}
                className={view === kind ? 'active' : ''}
                key={kind}
                onClick={() => {
                  switchTo(kind)
                  toggle(false)
                }}
              >
                <meta.icon />
                {meta.name}
                <span className="grow" />
                <small>{list[kind].length}</small>
              </button>
            )
          })}
        </nav>
        <div className="recent">
          <span>历史对话</span>
          <button onClick={init} disabled={disabled} aria-label="刷新仓库">
            <RotateCw size={14} />
          </button>
        </div>
        <div className="threads">
          {threads.map((t) => (
            <div key={t.id} className={t.id === id && view === 'chat' ? 'current' : ''}>
              <button title={t.title} disabled={disabled} onClick={() => jump(t.id)}>
                <MessageSquare size={15} />
                <span>{t.title}</span>
              </button>
              <button
                className="remove"
                disabled={disabled}
                aria-label={'删除 ' + t.title}
                onClick={() => remove(t)}
              >
                <Trash2 size={14} />
              </button>
            </div>
          ))}
        </div>
        <div className="sideBottom">
          <BotMessageSquare size={19} />
          <div>
            <b>DevFlow Agent</b>
            <small>{runtime.model || '离线模式 · 本地数据'}</small>
          </div>
        </div>
      </aside>
      <main>
        <header>
          {small && (
            <button className="desktop" aria-label="展开侧栏" onClick={() => collapse(false)}>
              <PanelLeft size={18} />
            </button>
          )}
          <button className="mobile" aria-label="打开菜单" onClick={() => toggle(true)}>
            <Menu size={20} />
          </button>
          <span className="crumb">{repo.name}</span>
          <ChevronRight className="crumb" size={14} />
          <b>{view === 'chat' ? '智能对话' : categories[view].name}</b>
          <div className="grow" />
          <span className="status">
            <i />
            {runtime.mode === 'offline' ? '离线模式' : '模型模式'}
          </span>
          <a href="/docs" aria-label="接口文档" title="接口文档" target="_blank" rel="noreferrer">
            <BookOpen size={18} />
          </a>
        </header>
        {error && (
          <div role="alert">
            {error}
            <button onClick={init}>重试</button>
          </div>
        )}
        {view === 'chat' ? (
          active ? (
            <Chat
              key={id}
              repo={repo}
              thread={active}
              runtime={runtime}
              locked={locked}
              onLock={lock}
              draft={draft}
              setDraft={setDraft}
              list={list}
              updated={() => {
                void sync(id).catch((e) => fail(reason(e)))
              }}
            />
          ) : (
            <div className="center">{pending ? '正在打开工作区…' : '请新建对话'}</div>
          )
        ) : (
          <Explorer
            key={view}
            kind={view}
            items={list[view]}
            ask={(value) => {
              setDraft(value)
              switchTo('chat')
            }}
          />
        )}
      </main>
    </div>
  )
}

function App() {
  const [runtime, setRuntime] = useState<Runtime>()
  const [repos, setRepos] = useState<Repo[]>([])
  const [id, select] = useState(sessionStorage.getItem('devflow.repo') || '')
  const [error, fail] = useState('')
  useEffect(() => {
    Promise.all([api<Repo[]>('repos'), api<Runtime>('runtime')])
      .then(([items, env]) => {
        setRepos(items)
        setRuntime(env)
        if (!items.length) fail('未找到仓库，请用启动脚本载入演示数据。')
      })
      .catch((e) => fail(reason(e)))
  }, [])
  const repo = repos.find((r) => r.id === id) || repos[0]
  if (!repo || !runtime)
    return (
      <div className="center">
        <Terminal />
        {error || '正在连接 DevFlow…'}
        {error && <button onClick={() => location.reload()}>重新连接</button>}
      </div>
    )
  return (
    <Workspace
      key={repo.id}
      repo={repo}
      repos={repos}
      runtime={runtime}
      choose={(id) => {
        sessionStorage.setItem('devflow.repo', id)
        select(id)
      }}
    />
  )
}
function Router() {
  const [hash, setHash] = useState(location.hash)
  useEffect(() => {
    const sync = () => setHash(location.hash)
    window.addEventListener('hashchange', sync)
    return () => window.removeEventListener('hashchange', sync)
  }, [])
  if (hash === '#model-review') return <ModelReview />
  return hash === '#local-review' ? <LocalReview /> : <App />
}
createRoot(document.getElementById('root')!).render(<Router />)
