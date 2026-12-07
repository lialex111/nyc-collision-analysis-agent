import ReactMarkdown from 'react-markdown'
import remarkBreaks from 'remark-breaks'
import remarkGfm from 'remark-gfm'

export default function MarkdownAnswer({ text }: { text: string }) {
  return <ReactMarkdown remarkPlugins={[remarkGfm, remarkBreaks]} skipHtml>{text}</ReactMarkdown>
}
