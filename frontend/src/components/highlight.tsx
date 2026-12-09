import type { ReactNode } from 'react'

/**
 * A tiny, dependency-free highlighter for the SQL and Python the agent writes.
 * It only adds colour; it never changes the text, so copy and display stay exact.
 */

export type CodeLanguage = 'sql' | 'python' | 'text'

const SQL_KEYWORDS = new Set(
  ('select from where group by order having limit offset as and or not null is in on join left right ' +
    'inner outer full cross with distinct case when then else end asc desc union all between like ilike ' +
    'over partition filter true false interval exists any some lateral using natural nulls first last')
    .split(' '),
)

const PYTHON_KEYWORDS = new Set(
  ('import from as def return for in if elif else while with try except finally class lambda and or ' +
    'not is None True False pass break continue yield raise global nonlocal assert del async await')
    .split(' '),
)

const PATTERNS: Record<Exclude<CodeLanguage, 'text'>, RegExp> = {
  sql: /(--[^\n]*|'(?:[^']|'')*'|\b\d+(?:\.\d+)?\b|\b[A-Za-z_][A-Za-z0-9_]*\b)/g,
  python: /(#[^\n]*|"""[\s\S]*?"""|'''[\s\S]*?'''|"(?:[^"\\\n]|\\.)*"|'(?:[^'\\\n]|\\.)*'|\b\d+(?:\.\d+)?\b|\b[A-Za-z_][A-Za-z0-9_]*\b)/g,
}

export function highlight(code: string, language: CodeLanguage): ReactNode[] {
  if (language === 'text') return [code]
  const keywords = language === 'sql' ? SQL_KEYWORDS : PYTHON_KEYWORDS
  const comment = language === 'sql' ? '--' : '#'
  const nodes: ReactNode[] = []
  let cursor = 0
  let match: RegExpExecArray | null
  const pattern = new RegExp(PATTERNS[language])

  while ((match = pattern.exec(code)) !== null) {
    const token = match[0]
    if (match.index > cursor) nodes.push(code.slice(cursor, match.index))
    let className: string | null = null
    if (token.startsWith(comment)) className = 'tok-comment'
    else if (/^['"]/.test(token)) className = 'tok-string'
    else if (/^\d/.test(token)) className = 'tok-number'
    else if (keywords.has(language === 'sql' ? token.toLowerCase() : token)) className = 'tok-keyword'
    else if (code[pattern.lastIndex] === '(' || /^\s+\(/.test(code.slice(pattern.lastIndex, pattern.lastIndex + 3))) {
      className = 'tok-function'
    }
    nodes.push(className ? <span key={match.index} className={className}>{token}</span> : token)
    cursor = pattern.lastIndex
  }
  if (cursor < code.length) nodes.push(code.slice(cursor))
  return nodes
}
