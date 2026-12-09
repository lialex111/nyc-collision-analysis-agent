import { ChartIcon, CodeIcon, DatabaseIcon, SchemaIcon, TableIcon, ToolIcon } from './icons'

export function ToolGlyph({ tool, size = 16 }: { tool: string; size?: number }) {
  switch (tool) {
    case 'list_tables':
      return <TableIcon size={size} />
    case 'describe_table':
      return <SchemaIcon size={size} />
    case 'run_sql':
      return <DatabaseIcon size={size} />
    case 'run_python':
      return <CodeIcon size={size} />
    case 'create_chart':
      return <ChartIcon size={size} />
    default:
      return <ToolIcon size={size} />
  }
}
