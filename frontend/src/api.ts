export type Repo = { id: string; name: string; full_name: string; default_branch: string }
export type Runtime = { mode: 'offline' | 'model'; model: string }
export type Thread = { id: string; title: string; message_count: number }
export type Tool = { tool_name: string; status: string; error?: string }
export type Message = {
  id: string
  role: 'user' | 'assistant'
  content: string
  route?: string
  tool_calls?: Tool[]
  citations?: Array<{ title?: string; id?: string; type?: string }>
}
export type Final = Omit<Message, 'content' | 'id' | 'role'> & { answer: string; message_id: string }
export type Rating = 'helpful' | 'unhelpful'
export type Feedback = { assistant_message_id: string; rating: Rating }
export type Kind = 'pull-requests' | 'issues' | 'workflow-runs'
export type Entry = {
  id: string
  number?: number
  title?: string
  name?: string
  body?: string
  author?: string
  state?: string
  conclusion?: string
  status?: string
  logs_text?: string
  labels?: string[]
  files?: { filename: string; additions: number; deletions: number; patch?: string }[]
}

export function reason(err: unknown) {
  return err instanceof Error ? err.message : '暂时无法连接服务'
}
async function request(
  path: string,
  body?: unknown,
  signal?: AbortSignal,
  method = body ? 'POST' : 'GET',
) {
  const res = await fetch('/api/' + path, {
    method,
    signal: signal ?? AbortSignal.timeout(30000),
    headers: body ? { 'Content-Type': 'application/json' } : {},
    body: JSON.stringify(body),
    cache: 'no-store',
  })
  if (!res.ok) {
    const error = await res.json().catch(() => null)
    throw new Error(
      typeof error?.detail === 'string' ? error.detail : '请求失败（' + res.status + '），请重试',
    )
  }
  return res
}
export async function api<T>(
  path: string,
  body?: unknown,
  signal?: AbortSignal,
  method?: string,
): Promise<T> {
  return (await request(path, body, signal, method)).json()
}

// A network chunk may split a UTF-8 character, a line, or several SSE events.
export async function readEvents<T>(
  stream: ReadableStream<Uint8Array>,
  onEvent: (event: string, data: Record<string, unknown>) => void,
): Promise<T> {
  const reader = stream.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  try {
    for (;;) {
      const { value, done } = await reader.read()
      buffer += decoder.decode(value, { stream: !done })
      const frames = buffer.split(/\r?\n\r?\n/)
      buffer = frames.pop()!
      if (done && buffer.trim()) frames.push(buffer)
      for (const frame of frames) {
        const lines = frame.split(/\r?\n/)
        const type = lines
          .find((l) => l.startsWith('event:'))
          ?.slice(6)
          .trim()
        const raw = lines
          .filter((l) => l.startsWith('data:'))
          .map((l) => l.slice(5).trimStart())
          .join('\n')
        if (!type || !raw) continue
        const data = JSON.parse(raw)
        if (type === 'error') throw new Error(data.message || '分析出错')
        if (type === 'final') return data
        onEvent(type, data)
      }
      if (done) throw new Error('连接提前结束，尚未收到最终结果')
    }
  } finally {
    await reader.cancel().catch(() => {})
    reader.releaseLock()
  }
}
export async function stream<T>(
  path: string,
  body: unknown,
  abort: AbortSignal,
  onEvent: (type: string, data: Record<string, unknown>) => void,
) {
  const res = await request(path, body, AbortSignal.any([abort, AbortSignal.timeout(180000)]), 'POST')
  if (!res.body || !res.headers.get('content-type')?.includes('text/event-stream'))
    throw new Error('服务未返回事件流')
  return readEvents<T>(res.body, onEvent)
}
