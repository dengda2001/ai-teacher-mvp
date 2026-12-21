import { Fragment, type ReactNode } from 'react'

/**
 * 轻量、无 dangerouslySetInnerHTML 的 Markdown 渲染器：
 * 支持标题、粗体/斜体、行内代码、代码块、列表、引用、表格、分隔线与链接。
 * 所有文本都走 React 文本节点转义；链接只允许 http/https。
 */

type MdBlock =
  | { type: 'heading'; level: 1 | 2 | 3 | 4 | 5 | 6; text: string }
  | { type: 'paragraph'; text: string }
  | { type: 'code'; lang: string; text: string }
  | { type: 'list'; ordered: boolean; items: string[] }
  | { type: 'quote'; text: string }
  | { type: 'table'; headers: string[]; rows: string[][] }
  | { type: 'hr' }

const LIST_RE = /^(\s*)([-*+]|\d+[.)])\s+(.*)$/
const HEADING_RE = /^(#{1,6})\s+(.*)$/
const HR_RE = /^\s*([-*_])(\s*\1){2,}\s*$/
const TABLE_SEP_RE = /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)+\|?\s*$|^\s*\|\s*:?-{2,}:?\s*\|\s*$/

/** 流式输出时补齐未闭合的 Markdown 标记，避免闪烁出原始 `**`/```` ``` ````。 */
function balanceStreamingMarkdown(text: string): string {
  let s = text ?? ''
  const fenceCount = (s.match(/```/g) ?? []).length
  if (fenceCount % 2 === 1) s += '\n```'
  const withoutFences = s.replace(/```[\s\S]*?```/g, '')
  const boldCount = (withoutFences.match(/\*\*/g) ?? []).length
  if (boldCount % 2 === 1) s += '**'
  const withoutBold = withoutFences.replace(/\*\*[\s\S]*?\*\*/g, '')
  const tickCount = (withoutBold.match(/`/g) ?? []).length
  if (tickCount % 2 === 1) s += '`'
  return s
}

function splitTableRow(line: string): string[] {
  let s = line.trim()
  if (s.startsWith('|')) s = s.slice(1)
  if (s.endsWith('|')) s = s.slice(0, -1)
  return s.split('|').map((cell) => cell.trim())
}

function isBlockStart(line: string, next?: string): boolean {
  if (/^\s*```/.test(line)) return true
  if (HEADING_RE.test(line)) return true
  if (LIST_RE.test(line)) return true
  if (/^\s*>\s?/.test(line)) return true
  if (HR_RE.test(line)) return true
  if (line.includes('|') && next != null && TABLE_SEP_RE.test(next)) return true
  return false
}

function parseMarkdownBlocks(source: string): MdBlock[] {
  const lines = (source ?? '').replace(/\r\n?/g, '\n').split('\n')
  const blocks: MdBlock[] = []
  let i = 0
  while (i < lines.length) {
    const line = lines[i]
    if (!line.trim()) {
      i += 1
      continue
    }
    // fenced code
    const fence = line.match(/^\s*```\s*([\w+-]*)\s*$/)
    if (fence) {
      const lang = fence[1] ?? ''
      const body: string[] = []
      i += 1
      while (i < lines.length && !/^\s*```\s*$/.test(lines[i])) {
        body.push(lines[i])
        i += 1
      }
      if (i < lines.length) i += 1
      blocks.push({ type: 'code', lang, text: body.join('\n') })
      continue
    }
    // table
    if (line.includes('|') && i + 1 < lines.length && TABLE_SEP_RE.test(lines[i + 1])) {
      const headers = splitTableRow(line)
      i += 2
      const rows: string[][] = []
      while (i < lines.length && lines[i].includes('|') && lines[i].trim()) {
        rows.push(splitTableRow(lines[i]))
        i += 1
      }
      blocks.push({ type: 'table', headers, rows })
      continue
    }
    const heading = line.match(HEADING_RE)
    if (heading) {
      const level = Math.min(6, Math.max(1, heading[1].length)) as 1 | 2 | 3 | 4 | 5 | 6
      blocks.push({ type: 'heading', level, text: heading[2].trim() })
      i += 1
      continue
    }
    if (HR_RE.test(line)) {
      blocks.push({ type: 'hr' })
      i += 1
      continue
    }
    if (/^\s*>\s?/.test(line)) {
      const quoteLines: string[] = []
      while (i < lines.length && /^\s*>\s?/.test(lines[i])) {
        quoteLines.push(lines[i].replace(/^\s*>\s?/, ''))
        i += 1
      }
      blocks.push({ type: 'quote', text: quoteLines.join('\n') })
      continue
    }
    const listMatch = line.match(LIST_RE)
    if (listMatch) {
      const ordered = /\d/.test(listMatch[2])
      const items: string[] = []
      while (i < lines.length) {
        const m = lines[i].match(LIST_RE)
        if (!m) {
          // 列表项的续行（缩进且非空、非新块）
          if (lines[i].trim() && /^\s+/.test(lines[i]) && items.length && !isBlockStart(lines[i].trim(), lines[i + 1])) {
            items[items.length - 1] += '\n' + lines[i].trim()
            i += 1
            continue
          }
          break
        }
        const itemOrdered = /\d/.test(m[2])
        if (itemOrdered !== ordered) break
        items.push(m[3].trim())
        i += 1
      }
      blocks.push({ type: 'list', ordered, items })
      continue
    }
    // paragraph
    const paragraph: string[] = [line.trim()]
    i += 1
    while (i < lines.length && lines[i].trim() && !isBlockStart(lines[i], lines[i + 1])) {
      paragraph.push(lines[i].trim())
      i += 1
    }
    blocks.push({ type: 'paragraph', text: paragraph.join('\n') })
  }
  return blocks
}

const INLINE_RE =
  /(`[^`\n]+`|\*\*[^*\n]+\*\*|__[^_\n]+__|~~[^~\n]+~~|\*[^*\n]+\*|_[^_\n]+_|\[[^\]\n]+\]\((?:https?:\/\/)[^\s)]+\))/g

function renderInline(text: string, keyPrefix: string): ReactNode[] {
  const nodes: ReactNode[] = []
  const lines = text.split('\n')
  lines.forEach((line, lineIdx) => {
    if (lineIdx > 0) nodes.push(<br key={`${keyPrefix}-br-${lineIdx}`} />)
    let last = 0
    let match: RegExpExecArray | null
    const re = new RegExp(INLINE_RE.source, 'g')
    let idx = 0
    while ((match = re.exec(line)) !== null) {
      if (match.index > last) {
        nodes.push(<Fragment key={`${keyPrefix}-t-${lineIdx}-${idx++}`}>{line.slice(last, match.index)}</Fragment>)
      }
      const token = match[0]
      const key = `${keyPrefix}-i-${lineIdx}-${idx++}`
      if (token.startsWith('`') && token.endsWith('`')) {
        nodes.push(
          <code key={key} className="md-inline-code">
            {token.slice(1, -1)}
          </code>,
        )
      } else if (token.startsWith('**') || token.startsWith('__')) {
        const inner = token.slice(2, -2)
        nodes.push(<strong key={key}>{renderInline(inner, key)}</strong>)
      } else if (token.startsWith('~~')) {
        nodes.push(<del key={key}>{renderInline(token.slice(2, -2), key)}</del>)
      } else if (token.startsWith('[')) {
        const close = token.indexOf('](')
        const label = token.slice(1, close)
        const url = token.slice(close + 2, -1)
        nodes.push(
          <a key={key} href={url} target="_blank" rel="noopener noreferrer">
            {renderInline(label, key)}
          </a>,
        )
      } else {
        nodes.push(<em key={key}>{renderInline(token.slice(1, -1), key)}</em>)
      }
      last = match.index + token.length
    }
    if (last < line.length) {
      nodes.push(<Fragment key={`${keyPrefix}-tail-${lineIdx}`}>{line.slice(last)}</Fragment>)
    }
  })
  return nodes
}

function Cursor() {
  return <span className="cursor" aria-hidden="true" />
}

function renderBlock(block: MdBlock, key: string, withCursor: boolean): ReactNode {
  switch (block.type) {
    case 'heading': {
      const Tag = `h${block.level}` as 'h1' | 'h2' | 'h3' | 'h4' | 'h5' | 'h6'
      return (
        <Tag key={key} className={`md-heading md-h${block.level}`}>
          {renderInline(block.text, key)}
          {withCursor ? <Cursor /> : null}
        </Tag>
      )
    }
    case 'paragraph':
      return (
        <p key={key} className="md-p">
          {renderInline(block.text, key)}
          {withCursor ? <Cursor /> : null}
        </p>
      )
    case 'code':
      return (
        <pre key={key} className="md-pre">
          <code>{block.text}</code>
          {withCursor ? <Cursor /> : null}
        </pre>
      )
    case 'list': {
      const Tag = block.ordered ? 'ol' : 'ul'
      return (
        <Tag key={key} className="md-list">
          {block.items.map((item, i) => (
            <li key={`${key}-li-${i}`}>
              {renderInline(item, `${key}-li-${i}`)}
              {withCursor && i === block.items.length - 1 ? <Cursor /> : null}
            </li>
          ))}
        </Tag>
      )
    }
    case 'quote':
      return (
        <blockquote key={key} className="md-quote">
          {renderInline(block.text, key)}
          {withCursor ? <Cursor /> : null}
        </blockquote>
      )
    case 'table':
      return (
        <div key={key} className="md-table-wrap">
          <table className="md-table">
            <thead>
              <tr>
                {block.headers.map((h, i) => (
                  <th key={`${key}-th-${i}`}>{renderInline(h, `${key}-th-${i}`)}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {block.rows.map((row, r) => (
                <tr key={`${key}-tr-${r}`}>
                  {row.map((cell, c) => (
                    <td key={`${key}-td-${r}-${c}`}>{renderInline(cell, `${key}-td-${r}-${c}`)}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
          {withCursor ? <Cursor /> : null}
        </div>
      )
    case 'hr':
      return <hr key={key} className="md-hr" />
  }
}

export function Markdown({
  text,
  streaming = false,
  className = '',
}: {
  text: string
  streaming?: boolean
  className?: string
}) {
  const source = streaming ? balanceStreamingMarkdown(text) : (text ?? '')
  const blocks = parseMarkdownBlocks(source)
  if (blocks.length === 0) {
    return (
      <div className={`md ${className}`.trim()}>
        {streaming ? <Cursor /> : null}
      </div>
    )
  }
  return (
    <div className={`md ${className}`.trim()}>
      {blocks.map((block, idx) =>
        renderBlock(block, `b-${idx}`, streaming && idx === blocks.length - 1),
      )}
    </div>
  )
}
