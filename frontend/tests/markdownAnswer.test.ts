import assert from 'node:assert/strict'
import { after, test } from 'node:test'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { createServer } from 'vite'

const server = await createServer({ server: { middlewareMode: true }, appType: 'custom' })
after(() => server.close())
const { default: MarkdownAnswer } = await server.ssrLoadModule('/src/MarkdownAnswer.tsx')

test('renders Markdown formatting, line breaks, and tables', () => {
  const html = renderToStaticMarkup(createElement(MarkdownAnswer, {
    text: '**Crashes**\nby borough\n\n| Borough | Count |\n| --- | ---: |\n| Queens | 12 |',
  }))

  assert.match(html, /<strong>Crashes<\/strong>/)
  assert.match(html, /<br\/>/)
  assert.match(html, /<table>/)
  assert.match(html, /<td>Queens<\/td>/)
})

test('does not render raw HTML or unsafe links from an answer', () => {
  const html = renderToStaticMarkup(createElement(MarkdownAnswer, {
    text: '<img src=x onerror=alert(1)> [unsafe](javascript:alert(1))',
  }))

  assert.doesNotMatch(html, /<img/)
  assert.doesNotMatch(html, /href="javascript:/)
})
