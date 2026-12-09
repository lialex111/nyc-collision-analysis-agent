export const TOOL_LABELS: Record<string, { running: string; done: string; short: string }> = {
  list_tables: { running: 'Listing tables', done: 'Listed tables', short: 'Tables' },
  describe_table: { running: 'Inspecting a table', done: 'Inspected table', short: 'Schema' },
  run_sql: { running: 'Running SQL', done: 'Ran SQL query', short: 'SQL' },
  run_python: { running: 'Running Python', done: 'Ran Python', short: 'Python' },
  create_chart: { running: 'Building chart', done: 'Built chart', short: 'Chart' },
}

export function runningLabel(tool: string): string {
  return TOOL_LABELS[tool]?.running ?? `Running ${tool}`
}

export function formatDuration(ms: number): string {
  return ms >= 1000 ? `${(ms / 1000).toFixed(1)} s` : `${Math.max(1, Math.round(ms))} ms`
}
