import { lazy, Suspense, useEffect, useRef, useState } from 'react'
import type { FormEvent, KeyboardEvent } from 'react'
import { LangfuseBrowserClient } from '@langfuse/browser'
import { readChatStream } from './chatStream'
import type { ChartData, ChatEvent } from './chatStream'
import MarkdownAnswer from './MarkdownAnswer'
import { Feedback } from './components/Feedback'
import { TraceStep, type FocusRequest, type Step } from './components/TraceStep'
import { RunStrip } from './components/RunStrip'
import { runningLabel } from './components/toolLabels'
import { AlertIcon, ArrowUpIcon, CrosswalkMark, StopIcon } from './components/icons'
import './App.css'

const Chart = lazy(() => import('./Chart'))

const API_URL = import.meta.env.VITE_API_URL || 'http://localhost:8000'
const MAX_QUESTION_CHARS = 4000
const langfusePublicKey = import.meta.env.VITE_LANGFUSE_PUBLIC_KEY
const langfuse = langfusePublicKey
  ? new LangfuseBrowserClient({
      publicKey: langfusePublicKey,
      baseUrl: import.meta.env.VITE_LANGFUSE_BASE_URL || 'https://cloud.langfuse.com',
    })
  : null

const EXAMPLES = [
  'Which borough had the most pedestrian injuries in 2025?',
  'Line-chart monthly crashes in Brooklyn during 2025.',
  'What are the most common contributing factors for vehicles in Queens crashes in 2025?',
  'Compare cyclist injuries per 100 crashes across boroughs in 2024 and bar-chart the rates.',
]

const DATASETS = [
  { name: 'Crashes', id: 'h9gi-nx95' },
  { name: 'Vehicles', id: 'bm4k-52h4' },
  { name: 'Persons', id: 'f55k-p6yu' },
]

type Phase = 'running' | 'done' | 'stopped' | 'error'

function formatSeconds(ms: number): string {
  return `${(ms / 1000).toFixed(1)} s`
}

function App() {
  const [question, setQuestion] = useState('')
  const [submitted, setSubmitted] = useState('')
  const [answer, setAnswer] = useState('')
  const [steps, setSteps] = useState<Step[]>([])
  const [chart, setChart] = useState<ChartData | null>(null)
  const [traceId, setTraceId] = useState<string | null>(null)
  const [running, setRunning] = useState(false)
  const [phase, setPhase] = useState<Phase>('done')
  const [error, setError] = useState('')
  const [elapsedMs, setElapsedMs] = useState(0)
  const controller = useRef<AbortController | null>(null)
  const turn = useRef(0)
  const startedAt = useRef(0)
  const lastToolFinishedAt = useRef(0)
  const [answerMs, setAnswerMs] = useState<number | null>(null)
  const textarea = useRef<HTMLTextAreaElement | null>(null)
  const answerCard = useRef<HTMLElement | null>(null)
  const [focusRequest, setFocusRequest] = useState<FocusRequest | null>(null)

  useEffect(() => () => controller.current?.abort(), [])

  useEffect(() => {
    if (!running) return
    const timer = setInterval(() => setElapsedMs(performance.now() - startedAt.current), 100)
    return () => clearInterval(timer)
  }, [running])

  useEffect(() => {
    const element = textarea.current
    if (!element) return
    element.style.height = 'auto'
    element.style.height = `${Math.min(element.scrollHeight, 220)}px`
  }, [question])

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
          {
            id: event.step_id,
            tool: event.tool,
            arguments: event.arguments,
            done: false,
            startedAt: performance.now(),
          },
        ])
        break
      case 'tool_result': {
        const finishedAt = performance.now()
        lastToolFinishedAt.current = finishedAt
        setSteps((previous) => previous.map((step) =>
          step.id === event.step_id
            ? {
                ...step,
                result: event.result,
                isError: event.is_error,
                done: true,
                durationMs: finishedAt - step.startedAt,
              }
            : step,
        ))
        break
      }
      case 'citations':
        // The step list already shows every query and its source.
        break
      case 'final':
        if (event.answer !== null) setAnswer(event.answer)
        setAnswerMs(performance.now() - (lastToolFinishedAt.current || startedAt.current))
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

  async function ask(text: string) {
    const trimmed = text.trim()
    if (!trimmed || controller.current) return
    const active = new AbortController()
    controller.current = active
    turn.current = 0
    startedAt.current = performance.now()
    lastToolFinishedAt.current = 0
    setAnswerMs(null)
    setSubmitted(trimmed)
    setAnswer('')
    setSteps([])
    setFocusRequest(null)
    setChart(null)
    setTraceId(null)
    setError('')
    setElapsedMs(0)
    setPhase('running')
    setRunning(true)
    let outcome: Phase = 'done'
    try {
      await readChatStream(API_URL, trimmed, onEvent, active.signal)
    } catch (reason) {
      if (active.signal.aborted) {
        setError('Response stopped.')
        outcome = 'stopped'
      } else {
        setError(reason instanceof Error ? reason.message : 'The request failed.')
        outcome = 'error'
      }
    } finally {
      if (controller.current === active) controller.current = null
      setElapsedMs(performance.now() - startedAt.current)
      setPhase(outcome)
      setRunning(false)
    }
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    void ask(question)
  }

  function onKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault()
      void ask(question)
    }
  }

  function askExample(example: string) {
    setQuestion(example)
    void ask(example)
  }

  const activeStep = steps.find((step) => !step.done)
  const status = running
    ? activeStep
      ? `${runningLabel(activeStep.tool)}…`
      : answer
        ? 'Writing the answer…'
        : steps.length
          ? 'Reviewing results…'
          : 'Planning the analysis…'
    : phase === 'stopped'
      ? 'Stopped'
      : phase === 'error' || error
        ? 'Finished with an issue'
        : 'Answered'
  const hasAsked = submitted !== ''
  const lastDataIndex = steps.findLastIndex(
    (step) => step.done && !step.isError && (step.tool === 'run_sql' || step.tool === 'run_python'),
  )
  const autoOpen = (step: Step, index: number) =>
    !step.done || index === lastDataIndex || (step.isError === true && index > lastDataIndex)

  function revealStep(stepId: string) {
    setFocusRequest((previous) => ({ stepId, nonce: (previous?.nonce ?? 0) + 1 }))
  }

  function revealAnswer() {
    answerCard.current?.scrollIntoView({ behavior: 'smooth', block: 'nearest' })
  }

  return (
    <div className={`app${hasAsked ? ' has-asked' : ''}`}>
      <header className="topbar">
        <div className="brand">
          <CrosswalkMark />
          <span>NYC Collision Analyst</span>
        </div>
        <span className="snapshot-pill" title="Frozen NYC Open Data snapshot downloaded December 5, 2026">
          <span className="dot" aria-hidden="true" />
          Snapshot · Dec 2023 – Dec 2026
        </span>
      </header>

      <main className="main">
        {!hasAsked && (
          <section className="hero">
            <p className="eyebrow">NYC Open Data · AI analyst</p>
            <h1>
              Ask anything about <span className="gradient-text">three years</span> of{' '}
              <span className="gradient-text">NYC traffic crashes</span>.
            </h1>
            <p className="lede">
              The agent writes SQL against the collision records, runs Python when it needs to,
              draws charts, and shows every step so you can check its work.
            </p>
          </section>
        )}

        <form className={`composer${hasAsked ? ' is-compact' : ''}`} onSubmit={submit}>
          <label htmlFor="question" className="visually-hidden">Your question</label>
          <textarea
            id="question"
            ref={textarea}
            value={question}
            onChange={(event) => setQuestion(event.target.value)}
            onKeyDown={onKeyDown}
            placeholder="Ask about crashes, injuries, vehicles, boroughs, or trends…"
            maxLength={MAX_QUESTION_CHARS}
            rows={hasAsked ? 1 : 2}
            autoFocus
          />
          <div className="composer-footer">
            <span className="composer-hint">
              {question.length > MAX_QUESTION_CHARS - 500
                ? `${question.length.toLocaleString()} / ${MAX_QUESTION_CHARS.toLocaleString()}`
                : 'Enter to send · Shift + Enter for a new line'}
            </span>
            {running ? (
              <button type="button" className="button-stop" onClick={() => controller.current?.abort()}>
                <StopIcon size={14} /> Stop
              </button>
            ) : (
              <button type="submit" className="button-primary" disabled={!question.trim()}>
                Ask <ArrowUpIcon size={15} />
              </button>
            )}
          </div>
        </form>

        {!hasAsked && (
          <>
            <div className="examples" aria-label="Example questions">
              {EXAMPLES.map((example) => (
                <button key={example} type="button" className="example" onClick={() => askExample(example)}>
                  {example}
                </button>
              ))}
            </div>
            <p className="data-line">
              Data:{' '}
              {DATASETS.map((dataset, index) => (
                <span key={dataset.id}>
                  {index > 0 && ' · '}
                  <a href={`https://data.cityofnewyork.us/d/${dataset.id}`} target="_blank" rel="noreferrer">
                    {dataset.name}
                  </a>
                </span>
              ))}
              {' '}— NYC Open Data, Dec 2023 – Dec 2026
            </p>
          </>
        )}

        {hasAsked && (
          <section className="response" aria-label="Agent response">
            <header className="question-header">
              <p className="eyebrow">You asked</p>
              <h2>{submitted}</h2>
              <div className="run-meta">
                <span className={`status-chip is-${running ? 'running' : phase === 'done' && !error ? 'done' : 'issue'}`}>
                  {running && <span className="spinner" aria-hidden="true" />}
                  {status}
                </span>
                <span className="meta-item">{formatSeconds(elapsedMs)}</span>
              </div>
              <RunStrip
                steps={steps}
                running={running}
                answerMs={answerMs}
                answering={running && answer !== '' && !activeStep}
                onSelectStep={revealStep}
                onSelectAnswer={revealAnswer}
              />
            </header>

            <div className="response-grid">
              <div className="response-main">
                {error && (
                  <div className="banner" role="alert">
                    <AlertIcon size={16} /> {error}
                  </div>
                )}

                {(answer || running) && (
                  <article ref={answerCard} className="answer card" aria-live="polite" aria-busy={running}>
                    <p className="card-eyebrow">Answer</p>
                    {answer ? (
                      <div className="markdown">
                        <MarkdownAnswer text={answer} />
                        {running && <span className="caret" aria-hidden="true" />}
                      </div>
                    ) : (
                      <div className="answer-skeleton" aria-label="Analyzing">
                        <span /><span /><span />
                      </div>
                    )}
                  </article>
                )}

                {chart && (
                  <Suspense fallback={<div className="card chart-loading">Loading chart…</div>}>
                    <Chart chart={chart} />
                  </Suspense>
                )}

                {traceId && langfuse && <Feedback key={traceId} langfuse={langfuse} traceId={traceId} />}
              </div>

              <aside className="trace card" aria-label="Analysis steps">
                <div className="trace-header">
                  <h3>How the agent worked</h3>
                </div>
                {steps.length === 0 ? (
                  <p className="trace-empty">
                    {running ? 'Waiting for the first tool call…' : 'The agent answered without using any tools.'}
                  </p>
                ) : (
                  <ol className="trace-list">
                    {steps.map((step, index) => (
                      <TraceStep
                        key={step.id}
                        step={step}
                        index={index}
                        autoOpen={autoOpen(step, index)}
                        focusRequest={focusRequest}
                      />
                    ))}
                  </ol>
                )}
              </aside>
            </div>
          </section>
        )}
      </main>

      <footer className="footer">
        <details className="about">
          <summary>About the data</summary>
          <p>
            This frozen NYC Open Data snapshot covers crashes from December 5, 2023
            through December 2, 2026. Records may be incomplete or inconsistent.
            Person records include identifiers and crash date/time, not demographics
            or person-level injury details.
          </p>
        </details>
        <p>Answers are generated by an AI agent from query results and can be wrong. Check the SQL.</p>
      </footer>
    </div>
  )
}

export default App
