import { useEffect, useRef, useState } from 'react'
import { highlight, type CodeLanguage } from './highlight'
import { AlertIcon, CheckIcon, ChevronIcon, CopyIcon } from './icons'
import { ToolGlyph } from './ToolGlyph'
import { TOOL_LABELS } from './toolLabels'

export type Step = {
  id: string
  tool: string
  arguments: unknown
  result?: unknown
  isError?: boolean
  done: boolean
  startedAt: number
  durationMs?: number
}

const PREVIEW_ROWS = 8

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function display(value: unknown): string {
  if (typeof value === 'string') return value
  return JSON.stringify(value, null, 2) ?? String(value)
}

function stepInput(step: Step): { label: string; language: CodeLanguage; code: string } | null {
  if (isRecord(step.arguments)) {
    if (typeof step.arguments.query === 'string') {
      return { label: 'SQL', language: 'sql', code: step.arguments.query }
    }
    if (typeof step.arguments.code === 'string') {
      return { label: 'Python', language: 'python', code: step.arguments.code }
    }
    if (['describe_table', 'list_tables', 'create_chart'].includes(step.tool)) return null
    if (Object.keys(step.arguments).length === 0) return null
  }
  return { label: 'Input', language: 'text', code: display(step.arguments) }
}

function errorMessage(result: unknown): string {
  if (isRecord(result) && typeof result.error === 'string') return result.error
  return display(result)
}

function plural(count: number, noun: string): string {
  return `${count.toLocaleString()} ${noun}${count === 1 ? '' : 's'}`
}

function summary(step: Step): string | null {
  const { result, tool } = step
  if (!step.done) return null
  if (step.isError) return 'Error'
  if (tool === 'run_sql' && isRecord(result) && Array.isArray(result.rows)) {
    return `${plural(result.rows.length, 'row')}${result.truncated ? ' (capped)' : ''}`
  }
  if (tool === 'list_tables' && Array.isArray(result)) return plural(result.length, 'view')
  if (tool === 'describe_table' && isRecord(result) && Array.isArray(result.columns)) {
    return `${String(result.table)} · ${plural(result.columns.length, 'column')}`
  }
  if (tool === 'run_python' && isRecord(result) && typeof result.data_rows === 'number') {
    return `on ${plural(result.data_rows, 'row')}`
  }
  if (tool === 'create_chart' && isRecord(result) && Array.isArray(result.data)) {
    return `${String(result.type)} · ${plural(result.data.length, 'point')}`
  }
  return null
}

function CopyButton({ text }: { text: string }) {
  const [copied, setCopied] = useState(false)
  return (
    <button
      type="button"
      className="copy-button"
      aria-label={copied ? 'Copied' : 'Copy to clipboard'}
      onClick={async () => {
        try {
          await navigator.clipboard.writeText(text)
          setCopied(true)
          setTimeout(() => setCopied(false), 1500)
        } catch {
          // Clipboard access can be denied; there is nothing useful to show.
        }
      }}
    >
      {copied ? <CheckIcon size={14} /> : <CopyIcon size={14} />}
      {copied ? 'Copied' : 'Copy'}
    </button>
  )
}

export function CodeBlock({ label, language, code }: { label: string; language: CodeLanguage; code: string }) {
  return (
    <div className="code-wrap">
      <div className="code-label">
        <span>{label}</span>
        <CopyButton text={code} />
      </div>
      <pre className="code-block">{highlight(code, language)}</pre>
    </div>
  )
}

function Cell({ value }: { value: unknown }) {
  if (value === null || value === undefined) return <td className="is-null">—</td>
  const numeric = typeof value === 'number' || (typeof value === 'string' && /^-?\d+(\.\d+)?$/.test(value))
  return (
    <td className={numeric ? 'is-number' : undefined}>
      {typeof value === 'number' ? value.toLocaleString() : typeof value === 'string' ? value : display(value)}
    </td>
  )
}

function ResultTable({ columns, rows, truncated }: { columns: string[]; rows: unknown[][]; truncated: boolean }) {
  const shown = rows.slice(0, PREVIEW_ROWS)
  return (
    <>
      <div className="result-table">
        <table>
          <thead>
            <tr>{columns.map((column) => <th key={column} scope="col">{column}</th>)}</tr>
          </thead>
          <tbody>
            {shown.map((row, index) => (
              <tr key={index}>{row.map((value, cell) => <Cell key={cell} value={value} />)}</tr>
            ))}
          </tbody>
        </table>
      </div>
      {(rows.length > shown.length || truncated) && (
        <p className="result-note">
          Showing {shown.length} of {rows.length.toLocaleString()} rows
          {truncated ? '; the query hit the 100-row cap' : ''}.
        </p>
      )}
      {rows.length === 0 && <p className="result-note">The query returned no rows.</p>}
    </>
  )
}

function ResultPreview({ step }: { step: Step }) {
  const { result, tool } = step
  if (!step.done) {
    return <div className="result-pending"><span className="spinner" /> Waiting for the result…</div>
  }
  if (step.isError) {
    return (
      <div className="result-error" role="status">
        <AlertIcon size={15} /> <span>{errorMessage(result)}</span>
      </div>
    )
  }
  if (tool === 'run_sql' && isRecord(result) && Array.isArray(result.columns) && Array.isArray(result.rows)) {
    return (
      <ResultTable
        columns={result.columns.map(String)}
        rows={result.rows.filter(Array.isArray) as unknown[][]}
        truncated={result.truncated === true}
      />
    )
  }
  if (tool === 'list_tables' && Array.isArray(result)) {
    return (
      <div className="chip-list">
        {result.map((name) => <code key={String(name)} className="chip">{String(name)}</code>)}
      </div>
    )
  }
  if (tool === 'describe_table' && isRecord(result) && Array.isArray(result.columns)) {
    const columns = result.columns.filter(isRecord)
    return (
      <div className="result-table">
        <table>
          <thead>
            <tr><th scope="col">Column</th><th scope="col">Type</th><th scope="col">Sample</th></tr>
          </thead>
          <tbody>
            {columns.map((column) => (
              <tr key={String(column.name)}>
                <td><code>{String(column.name)}</code></td>
                <td className="is-muted">{String(column.type)}</td>
                <td className="is-muted">
                  {Array.isArray(column.sample_values) && column.sample_values.length
                    ? column.sample_values.slice(0, 2).map(String).join(', ')
                    : '—'}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    )
  }
  if (tool === 'run_python' && isRecord(result) && typeof result.output === 'string') {
    return <pre className="code-block is-output">{result.output}</pre>
  }
  if (tool === 'create_chart') {
    return <p className="result-note">The chart is shown with the answer.</p>
  }
  return <pre className="code-block is-output">{display(result)}</pre>
}

export type FocusRequest = { stepId: string; nonce: number }

type TraceStepProps = {
  step: Step
  index: number
  /** Open unless the user has toggled it: running steps, errors, and the latest data step. */
  autoOpen: boolean
  /** Set when the run strip asks to reveal a step; a new nonce repeats the request. */
  focusRequest: FocusRequest | null
}

export function TraceStep({ step, index, autoOpen, focusRequest }: TraceStepProps) {
  const labels = TOOL_LABELS[step.tool]
  const input = stepInput(step)
  // The user's last toggle, and the focus request that was current when they made it.
  const [toggle, setToggle] = useState<{ open: boolean; atNonce: number } | null>(null)
  const focusedHere = focusRequest?.stepId === step.id
  const revealed = focusedHere && focusRequest.nonce > (toggle?.atNonce ?? 0)
  const isOpen = revealed || (toggle?.open ?? autoOpen)
  const element = useRef<HTMLLIElement | null>(null)

  useEffect(() => {
    if (!focusedHere) return
    element.current?.scrollIntoView({ behavior: 'smooth', block: 'nearest' })
    element.current?.querySelector<HTMLButtonElement>('.trace-head')?.focus({ preventScroll: true })
  }, [focusedHere, focusRequest?.nonce])
  const state = !step.done ? 'running' : step.isError ? 'error' : 'done'
  const detail = summary(step)

  return (
    <li ref={element} className={`trace-step is-${state}`}>
      <div className="trace-marker" aria-hidden="true">
        <ToolGlyph tool={step.tool} />
      </div>
      <div className="trace-body">
        <button
          type="button"
          className="trace-head"
          aria-expanded={isOpen}
          onClick={() => setToggle({ open: !isOpen, atNonce: focusRequest?.nonce ?? 0 })}
        >
          <span className="trace-index">{index + 1}</span>
          <span className="trace-title">
            {step.done ? labels?.done ?? step.tool : `${labels?.running ?? step.tool}…`}
          </span>
          {detail && <span className={`trace-detail${step.isError ? ' is-error' : ''}`}>{detail}</span>}
          {!step.done && <span className="spinner" aria-label="Running" />}
          <span className={`trace-chevron${isOpen ? ' is-open' : ''}`}><ChevronIcon size={14} /></span>
        </button>
        {isOpen && (
          <div className="trace-content">
            {input && <CodeBlock label={input.label} language={input.language} code={input.code} />}
            <ResultPreview step={step} />
          </div>
        )}
      </div>
    </li>
  )
}
