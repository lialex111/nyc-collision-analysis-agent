export type Citation = { step_id: string; tool: string; source: string }
export type ChartData = {
  type: 'line' | 'bar'
  x_key: string
  series: string[]
  data: Record<string, string | number | null>[]
}

export type ChatEvent =
  | { type: 'token'; text: string; turn: number }
  | { type: 'tool_call'; step_id: string; tool: string; arguments: unknown }
  | { type: 'tool_result'; step_id: string; result: unknown; is_error: boolean }
  | { type: 'citations'; citations: Citation[] }
  | { type: 'final'; answer: string | null; chart_data: ChartData | null; stop_reason: string; trace_id: string | null }
  | { type: 'error'; message: string }

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function parseChart(value: unknown): ChartData | undefined {
  if (!isRecord(value) || (value.type !== 'line' && value.type !== 'bar') ||
      typeof value.x_key !== 'string' || value.x_key.length === 0 || value.x_key.length > 100 ||
      !Array.isArray(value.series) || value.series.length < 1 || value.series.length > 8 ||
      !Array.isArray(value.data) || value.data.length < 1 || value.data.length > 100) {
    return undefined
  }
  const series: string[] = []
  for (const key of value.series) {
    if (typeof key !== 'string' || key.length === 0 || key.length > 100 ||
        key === value.x_key || series.includes(key)) return undefined
    series.push(key)
  }
  const keys = [value.x_key, ...series]
  const data: ChartData['data'] = []
  for (const item of value.data) {
    if (!isRecord(item) || Object.keys(item).length !== keys.length) return undefined
    let row: ChartData['data'][number] = {}
    for (const key of keys) {
      const cell = item[key]
      if (key === value.x_key) {
        if (typeof cell !== 'string' && (typeof cell !== 'number' || !Number.isFinite(cell))) return undefined
        if (typeof cell === 'string' && cell.length > 200) return undefined
      } else if (cell !== null && (typeof cell !== 'number' || !Number.isFinite(cell))) {
        return undefined
      }
      row = { ...row, [key]: cell }
    }
    data.push(row)
  }
  return { type: value.type, x_key: value.x_key, series, data }
}

function parseEvent(raw: string): ChatEvent | undefined {
  let eventName = 'message'
  const data: string[] = []
  for (const line of raw.split(/\r?\n/)) {
    if (line.startsWith(':')) continue
    const separator = line.indexOf(':')
    const field = separator < 0 ? line : line.slice(0, separator)
    const value = separator < 0 ? '' : line.slice(separator + 1).replace(/^ /, '')
    if (field === 'event') eventName = value
    if (field === 'data') data.push(value)
  }
  if (!data.length) return undefined

  const value: unknown = JSON.parse(data.join('\n'))
  if (!isRecord(value) || value.type !== eventName) {
    throw new Error('Invalid event from the server.')
  }
  switch (value.type) {
    case 'token':
      if (typeof value.text === 'string' && typeof value.turn === 'number') {
        return { type: 'token', text: value.text, turn: value.turn }
      }
      break
    case 'tool_call':
      if (typeof value.step_id === 'string' && typeof value.tool === 'string' && 'arguments' in value) {
        return { type: 'tool_call', step_id: value.step_id, tool: value.tool, arguments: value.arguments }
      }
      break
    case 'tool_result':
      if (typeof value.step_id === 'string' && typeof value.is_error === 'boolean' && 'result' in value) {
        return { type: 'tool_result', step_id: value.step_id, result: value.result, is_error: value.is_error }
      }
      break
    case 'citations':
      if (Array.isArray(value.citations)) {
        const citations: Citation[] = []
        for (const item of value.citations) {
          if (!isRecord(item) || typeof item.step_id !== 'string' ||
              typeof item.tool !== 'string' || typeof item.source !== 'string') {
            throw new Error('Invalid citations from the server.')
          }
          citations.push({ step_id: item.step_id, tool: item.tool, source: item.source })
        }
        return { type: 'citations', citations }
      }
      break
    case 'final': {
      const chart = value.chart_data === null ? null : parseChart(value.chart_data)
      if ((value.answer === null || typeof value.answer === 'string') &&
          chart !== undefined && typeof value.stop_reason === 'string' &&
          (value.trace_id === null || typeof value.trace_id === 'string')) {
        return {
          type: 'final',
          answer: value.answer,
          chart_data: chart,
          stop_reason: value.stop_reason,
          trace_id: value.trace_id,
        }
      }
      break
    }
    case 'error':
      if (typeof value.message === 'string') return { type: 'error', message: value.message }
      break
  }
  throw new Error('Invalid event from the server.')
}

export async function readChatStream(
  apiUrl: string,
  question: string,
  onEvent: (event: ChatEvent) => void,
  signal: AbortSignal,
): Promise<void> {
  const response = await fetch(`${apiUrl.replace(/\/$/, '')}/chat/stream`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ question }),
    signal,
  })
  if (response.status === 429) throw new Error('Daily limit reached. Try again after midnight UTC.')
  if (!response.ok) throw new Error(`Request failed (HTTP ${response.status}).`)
  if (!response.body) throw new Error('The server did not return a stream.')

  const reader = response.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  let ended = false
  const dispatch = (raw: string) => {
    const event = parseEvent(raw)
    if (!event) return
    if (ended) throw new Error('Received an event after the stream ended.')
    onEvent(event)
    if (event.type === 'final' || event.type === 'error') ended = true
  }

  try {
    while (true) {
      const { done, value } = await reader.read()
      if (done) break
      buffer += decoder.decode(value, { stream: true })
      const events = buffer.split(/\r?\n\r?\n/)
      buffer = events.pop() ?? ''
      for (const event of events) dispatch(event)
    }
    buffer += decoder.decode()
    if (buffer.trim()) dispatch(buffer)
    if (!ended) throw new Error('The stream ended before the answer was complete.')
  } finally {
    reader.releaseLock()
  }
}
