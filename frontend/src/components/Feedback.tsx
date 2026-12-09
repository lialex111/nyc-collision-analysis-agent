import { useState } from 'react'
import type { LangfuseBrowserClient } from '@langfuse/browser'
import { CheckIcon, ThumbDownIcon, ThumbUpIcon } from './icons'

type FeedbackState = 'idle' | 'sending' | 'sent' | 'error'

export function Feedback({ langfuse, traceId }: { langfuse: LangfuseBrowserClient; traceId: string }) {
  const [value, setValue] = useState<number | null>(null)
  const [comment, setComment] = useState('')
  const [state, setState] = useState<FeedbackState>('idle')

  async function submit() {
    if (value === null || state === 'sending') return
    setState('sending')
    try {
      await langfuse.score({
        traceId,
        id: `user-feedback-${traceId}`,
        name: 'user-feedback',
        value,
        dataType: 'BOOLEAN',
        comment: comment.trim() || undefined,
      })
      setState('sent')
    } catch {
      setState('error')
    }
  }

  if (state === 'sent') {
    return (
      <section className="feedback is-sent" aria-label="Answer feedback">
        <CheckIcon size={16} />
        <p role="status">Feedback sent. Thank you.</p>
      </section>
    )
  }

  const choose = (next: number) => {
    setValue(next)
    setState('idle')
  }

  return (
    <section className="feedback" aria-label="Answer feedback">
      <div className="feedback-row">
        <h3>Was this answer helpful?</h3>
        <div className="feedback-choices" role="group" aria-label="Rate this answer">
          <button
            type="button"
            className="feedback-choice"
            aria-pressed={value === 1}
            disabled={state === 'sending'}
            onClick={() => choose(1)}
          >
            <ThumbUpIcon /> Helpful
          </button>
          <button
            type="button"
            className="feedback-choice"
            aria-pressed={value === 0}
            disabled={state === 'sending'}
            onClick={() => choose(0)}
          >
            <ThumbDownIcon /> Not helpful
          </button>
        </div>
      </div>
      {value !== null && (
        <div className="feedback-form">
          <label htmlFor="feedback-comment">Comment (optional)</label>
          <textarea
            id="feedback-comment"
            value={comment}
            onChange={(event) => setComment(event.target.value)}
            maxLength={2000}
            rows={2}
            placeholder="What was right or wrong about the answer?"
          />
          <button type="button" className="button-primary" disabled={state === 'sending'} onClick={submit}>
            {state === 'sending' ? 'Sending…' : 'Send feedback'}
          </button>
          {state === 'error' && (
            <p className="inline-error" role="alert">Feedback could not be sent. Please try again.</p>
          )}
        </div>
      )}
    </section>
  )
}
