import { lazy, Suspense, useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { LangfuseBrowserClient } from '@langfuse/browser'
import { readChatStream } from './chatStream'
import type { ChartData, ChatEvent, Citation } from './chatStream'
import MarkdownAnswer from './MarkdownAnswer'
import './App.css'

const Chart = lazy(() => import('./Chart'))

type Step = {
  id: string
  tool: string
  arguments: unknown
  result?: unknown
  isError?: boolean
  done: boolean
}

function display(value: unknown): string {
  if (typeof value === 'string') return value
  return JSON.stringify(value, null, 2) ?? String(value)
}

function toolInput(step: Step): string {
  if (typeof step.arguments === 'object' && step.arguments !== null) {
    const args = Object.entries(step.arguments)
    const source = args.find(([key]) => key === 'query' || key === 'code')
    if (source && typeof source[1] === 'string') return source[1]
  }
  return display(step.arguments)
}

function resultPreview(result: unknown) {
  if (typeof result === 'object' && result !== null && 'output' in result &&
      typeof result.output === 'string') {
    return result.output
  }
  return display(result)
}

const API_URL = import.meta.env.VITE_API_URL || 'http://localhost:8000'
const langfusePublicKey = import.meta.env.VITE_LANGFUSE_PUBLIC_KEY
const langfuse = langfusePublicKey
  ? new LangfuseBrowserClient({
      publicKey: langfusePublicKey,
      baseUrl: import.meta.env.VITE_LANGFUSE_BASE_URL || 'https://cloud.langfuse.com',
    })
  : null

function App() {
  const [question, setQuestion] = useState('')
  const [submitted, setSubmitted] = useState('')
  const [answer, setAnswer] = useState('')
  const [steps, setSteps] = useState<Step[]>([])
  const [citations, setCitations] = useState<Citation[]>([])
  const [chart, setChart] = useState<ChartData | null>(null)
  const [traceId, setTraceId] = useState<string | null>(null)
  const [running, setRunning] = useState(false)
  const [error, setError] = useState('')
  const [feedbackValue, setFeedbackValue] = useState<number | null>(null)
  const [feedbackComment, setFeedbackComment] = useState('')
  const [feedbackState, setFeedbackState] = useState<'idle' | 'sending' | 'sent' | 'error'>('idle')
  const controller = useRef<AbortController | null>(null)
  const turn = useRef(0)

  useEffect(() => () => controller.current?.abort(), [])

  function onEvent(event: ChatEvent) {
    switch (event.type) {
      case 'token':
        if (turn.current !== event.turn) {
          turn.current = event.turn
          setAnswer(event.text)
        } else {
          setAnswer((previous) => previous + event.text)
        }
        break
      case 'tool_call':
        setSteps((previous) => [
          ...previous,
          { id: event.step_id, tool: event.tool, arguments: event.arguments, done: false },
        ])
        break
      case 'tool_result':
        setSteps((previous) => previous.map((step) =>
          step.id === event.step_id
            ? { ...step, result: event.result, isError: event.is_error, done: true }
            : step,
        ))
        break
      case 'citations':
        setCitations(event.citations)
        break
      case 'final':
        if (event.answer !== null) setAnswer(event.answer)
        setChart(event.chart_data)
        setTraceId(event.trace_id)
        if (event.stop_reason !== 'completed') {
          setError(`The agent stopped: ${event.stop_reason.replaceAll('_', ' ')}.`)
        }
        break
      case 'error':
        setError(event.message)
        break
    }
  }

  async function submitFeedback() {
    if (!langfuse || !traceId || feedbackValue === null || feedbackState === 'sending') return
    setFeedbackState('sending')
    try {
      await langfuse.score({
        traceId,
        id: `user-feedback-${traceId}`,
        name: 'user-feedback',
        value: feedbackValue,
        dataType: 'BOOLEAN',
        comment: feedbackComment.trim() || undefined,
      })
      setFeedbackState('sent')
    } catch {
      setFeedbackState('error')
    }
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!question.trim() || controller.current) return
    const active = new AbortController()
    controller.current = active
    turn.current = 0
    setSubmitted(question.trim())
    setAnswer('')
    setSteps([])
    setCitations([])
    setChart(null)
    setTraceId(null)
    setError('')
    setFeedbackValue(null)
    setFeedbackComment('')
    setFeedbackState('idle')
    setRunning(true)
    try {
      await readChatStream(API_URL, question.trim(), onEvent, active.signal)
    } catch (reason) {
      if (active.signal.aborted) {
        setError('Response stopped.')
      } else {
        setError(reason instanceof Error ? reason.message : 'The request failed.')
      }
    } finally {
      if (controller.current === active) controller.current = null
      setRunning(false)
    }
  }

  return (
    <main>
      <header>
        <p className="eyebrow">NYC OPEN DATA · COLLISION ANALYSIS</p>
        <h1>Ask about NYC crashes</h1>
        <p>Explore a frozen snapshot of collisions, vehicles, and person records.</p>
      </header>

      <form onSubmit={submit}>
        <label htmlFor="question">Your question</label>
        <textarea
          id="question"
          value={question}
          onChange={(event) => setQuestion(event.target.value)}
          placeholder="For example: How many crashes were reported by borough?"
          maxLength={4000}
          rows={3}
        />
        <div className="actions">
          <button type="submit" disabled={running || !question.trim()}>Ask the agent</button>
          {running && <button type="button" className="secondary" onClick={() => controller.current?.abort()}>Stop</button>}
        </div>
      </form>

      {submitted && (
        <section className="response" aria-label="Agent response">
          <h2>{submitted}</h2>
          {(answer || running) && (
            <div className="answer" aria-live="polite">
              {answer ? <MarkdownAnswer text={answer} /> : 'Analyzing…'}
            </div>
          )}
          {error && <p className="error" role="alert">{error}</p>}
          {chart && <Suspense fallback={<p>Loading chart…</p>}><Chart chart={chart} /></Suspense>}
          {steps.length > 0 && (
            <section className="analysis-steps" aria-label="Analysis steps">
              <h3>Analysis steps</h3>
              {steps.map((step, index) => (
                <details className="step" key={step.id} open>
                  <summary>
                    <span>Step {index + 1}: {step.tool}</span>
                    <span className={step.isError ? 'step-error' : 'step-status'}>
                      {!step.done ? 'Running' : step.isError ? 'Error' : 'Complete'}
                    </span>
                  </summary>
                  <div className="step-content">
                    <h4>{step.tool === 'run_sql' ? 'SQL' : step.tool === 'run_python' ? 'Python' : 'Input'}</h4>
                    <pre>{toolInput(step)}</pre>
                    <h4>Result</h4>
                    <pre className={step.isError ? 'step-error' : ''}>
                      {step.done ? resultPreview(step.result) : 'Waiting for result…'}
                    </pre>
                  </div>
                </details>
              ))}
            </section>
          )}
          {citations.length > 0 && (
            <details className="citations">
              <summary>SQL and code used ({citations.length})</summary>
              {citations.map((citation) => (
                <div key={citation.step_id}>
                  <h4>{citation.tool}</h4>
                  <pre>{citation.source}</pre>
                </div>
              ))}
            </details>
          )}
          {traceId && langfuse && (
            <section className="feedback" aria-label="Answer feedback">
              {feedbackState === 'sent' ? (
                <p role="status">Feedback sent. Thank you.</p>
              ) : (
                <>
                  <h3>Was this answer helpful?</h3>
                  <div className="feedback-choices" role="group" aria-label="Rate this answer">
                    <button
                      type="button"
                      className={feedbackValue === 1 ? 'feedback-choice selected' : 'feedback-choice'}
                      aria-pressed={feedbackValue === 1}
                      disabled={feedbackState === 'sending'}
                      onClick={() => {
                        setFeedbackValue(1)
                        setFeedbackState('idle')
                      }}
                    >
                      👍 Helpful
                    </button>
                    <button
                      type="button"
                      className={feedbackValue === 0 ? 'feedback-choice selected' : 'feedback-choice'}
                      aria-pressed={feedbackValue === 0}
                      disabled={feedbackState === 'sending'}
                      onClick={() => {
                        setFeedbackValue(0)
                        setFeedbackState('idle')
                      }}
                    >
                      👎 Not helpful
                    </button>
                  </div>
                  <label htmlFor="feedback-comment">Comment (optional)</label>
                  <textarea
                    id="feedback-comment"
                    value={feedbackComment}
                    onChange={(event) => setFeedbackComment(event.target.value)}
                    maxLength={2000}
                    rows={2}
                  />
                  <button
                    type="button"
                    disabled={feedbackValue === null || feedbackState === 'sending'}
                    onClick={submitFeedback}
                  >
                    {feedbackState === 'sending' ? 'Sending…' : 'Send feedback'}
                  </button>
                  {feedbackState === 'error' && (
                    <p className="error" role="alert">Feedback could not be sent. Please try again.</p>
                  )}
                </>
              )}
            </section>
          )}
        </section>
      )}

      <details className="about">
        <summary>About the data</summary>
        <p>
          This frozen NYC Open Data snapshot covers crashes from December 5, 2023
          through December 2, 2026. Records may be incomplete or inconsistent.
          Person records include identifiers and crash date/time, not demographics
          or person-level injury details.
        </p>
      </details>
    </main>
  )
}

export default App
