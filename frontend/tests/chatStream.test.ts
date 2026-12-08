import assert from 'node:assert/strict'
import { mock, test } from 'node:test'
import { readChatStream } from '../src/chatStream.ts'
import type { ChatEvent } from '../src/chatStream.ts'

function response(parts: Uint8Array[]) {
  return new Response(new ReadableStream({
    start(controller) {
      for (const part of parts) controller.enqueue(part)
      controller.close()
    },
  }), { status: 200 })
}

test('parses split UTF-8 SSE events and pairs tool events by step ID', async () => {
  const text = [
    'event: tool_call\ndata: {"type":"tool_call","step_id":"1","tool":"run_sql","arguments":{"query":"SELECT 1"}}\n\n',
    'event: tool_result\ndata: {"type":"tool_result","step_id":"1","result":{"rows":[[1]]},"is_error":false}\n\n',
    'event: token\ndata: {"type":"token","text":"café","turn":2}\n\n',
    'event: citations\ndata: {"type":"citations","citations":[]}\n\n',
    'event: final\ndata: {"type":"final","answer":"café","chart_data":null,"stop_reason":"completed","trace_id":"trace-123"}\n\n',
  ].join('')
  const bytes = new TextEncoder().encode(text)
  const parts = Array.from({ length: Math.ceil(bytes.length / 7) }, (_, index) =>
    bytes.slice(index * 7, index * 7 + 7),
  )
  const fetchMock = mock.method(globalThis, 'fetch', async () => response(parts))
  const events: ChatEvent[] = []
  try {
    await readChatStream('http://localhost:8000', 'Question?', (event) => events.push(event), new AbortController().signal)
    assert.deepEqual(events.map((event) => event.type), [
      'tool_call', 'tool_result', 'token', 'citations', 'final',
    ])
    assert.equal(events[0].type === 'tool_call' && events[0].step_id, '1')
    assert.equal(events[1].type === 'tool_result' && events[1].step_id, '1')
    assert.equal(events[2].type === 'token' && events[2].text, 'café')
    assert.equal(events[4].type === 'final' && events[4].trace_id, 'trace-123')
  } finally {
    fetchMock.mock.restore()
  }
})

test('reports an incomplete stream instead of treating it as success', async () => {
  const fetchMock = mock.method(globalThis, 'fetch', async () =>
    response([new TextEncoder().encode('event: token\ndata: {"type":"token","text":"partial","turn":1}\n\n')]),
  )
  try {
    await assert.rejects(
      readChatStream('http://localhost:8000', 'Question?', () => {}, new AbortController().signal),
      /before the answer was complete/,
    )
  } finally {
    fetchMock.mock.restore()
  }
})

test('reports when the daily request limit has been reached', async () => {
  const fetchMock = mock.method(globalThis, 'fetch', async () => new Response(null, { status: 429 }))
  try {
    await assert.rejects(
      readChatStream('http://localhost:8000', 'Question?', () => {}, new AbortController().signal),
      /Daily limit reached.*midnight UTC/,
    )
  } finally {
    fetchMock.mock.restore()
  }
})

test('rejects events with mismatched types', async () => {
  const fetchMock = mock.method(globalThis, 'fetch', async () =>
    response([new TextEncoder().encode('event: token\ndata: {"type":"final","text":"oops"}\n\n')]),
  )
  try {
    await assert.rejects(
      readChatStream('http://localhost:8000', 'Question?', () => {}, new AbortController().signal),
      /Invalid event/,
    )
  } finally {
    fetchMock.mock.restore()
  }
})

test('accepts valid chart data and rejects non-numeric series', async () => {
  const chart = { type: 'bar', x_key: 'borough', series: ['count'], data: [{ borough: 'Queens', count: 12 }] }
  const makeFinal = (chartData: unknown) => new TextEncoder().encode(
    `event: final\ndata: ${JSON.stringify({ type: 'final', answer: 'Done', chart_data: chartData, stop_reason: 'completed', trace_id: null })}\n\n`,
  )
  const fetchMock = mock.method(globalThis, 'fetch', async () => response([makeFinal(chart)]))
  const events: ChatEvent[] = []
  try {
    await readChatStream('http://localhost:8000', 'Question?', (event) => events.push(event), new AbortController().signal)
    assert.deepEqual(events[0].type === 'final' && events[0].chart_data, chart)
    fetchMock.mock.mockImplementation(async () =>
      response([makeFinal({ ...chart, data: [{ borough: 'Queens', count: '12' }] })]),
    )
    await assert.rejects(
      readChatStream('http://localhost:8000', 'Question?', () => {}, new AbortController().signal),
      /Invalid event/,
    )
  } finally {
    fetchMock.mock.restore()
  }
})
