import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readEvents } from '../frontend/src/api.ts'
function chunks(s) {
  return new ReadableStream({
    start(c) {
      for (const b of new TextEncoder().encode(s)) c.enqueue(new Uint8Array([b]))
      c.close()
    },
  })
}
test('split UTF8, CRLF, keepalive, multi-line data, final', async () => {
  const events = []
  const stream = chunks(
    ':ok\r\n\r\nevent: delta\r\ndata: {"content":\r\ndata: "测试✨"}\r\n\r\nevent: final\ndata: {"answer":"完整"}\n\n',
  )
  const final = await readEvents(stream, (type, data) => events.push([type, data]))
  assert.deepEqual(events, [['delta', { content: '测试✨' }]])
  assert.equal(final.answer, '完整')
})
test('never treat a truncated stream as complete', async () => {
  await assert.rejects(
    readEvents(chunks('event: delta\ndata: {}\n\n'), () => {}),
    /提前结束/,
  )
  await assert.rejects(
    readEvents(chunks('event: error\ndata: {"message":"无记录"}\n\n'), () => {}),
    /无记录/,
  )
})
