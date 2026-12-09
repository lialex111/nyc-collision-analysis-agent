import type { Step } from './TraceStep'
import { ToolGlyph } from './ToolGlyph'
import { SparkIcon } from './icons'
import { TOOL_LABELS, formatDuration } from './toolLabels'

type RunStripProps = {
  steps: Step[]
  running: boolean
  answerMs: number | null
  answering: boolean
  onSelectStep: (stepId: string) => void
  onSelectAnswer: () => void
}

/** A compact, horizontal view of the run: one node per tool call, then the answer. */
export function RunStrip({ steps, running, answerMs, answering, onSelectStep, onSelectAnswer }: RunStripProps) {
  const answerState = answerMs !== null ? 'done' : answering ? 'running' : 'pending'
  return (
    <ol className="run-strip" aria-label="Run summary">
      {steps.map((step, index) => {
        const state = !step.done ? 'running' : step.isError ? 'error' : 'done'
        const label = TOOL_LABELS[step.tool]?.short ?? step.tool
        return (
          <li key={step.id} className="run-item">
            <button
              type="button"
              className={`run-node is-${state}`}
              onClick={() => onSelectStep(step.id)}
              aria-label={`Step ${index + 1}: ${label}. Show details.`}
            >
              <span className="run-icon"><ToolGlyph tool={step.tool} size={14} /></span>
              <span className="run-label">{label}</span>
              <span className="run-time">
                {state === 'error' ? 'failed' : step.durationMs !== undefined ? formatDuration(step.durationMs) : '…'}
              </span>
            </button>
          </li>
        )
      })}
      <li className="run-item">
        <button
          type="button"
          className={`run-node is-answer is-${answerState}`}
          onClick={onSelectAnswer}
          aria-label="Answer. Show the answer."
        >
          <span className="run-icon"><SparkIcon size={14} /></span>
          <span className="run-label">Answer</span>
          <span className="run-time">
            {answerMs !== null ? formatDuration(answerMs) : running ? '…' : '–'}
          </span>
        </button>
      </li>
    </ol>
  )
}
