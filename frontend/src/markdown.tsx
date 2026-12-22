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

/** 流式输出时补齐未闭合的 Markdown 标记，避免闪烁出原始 `**`/```` ``` ````/`$`。 */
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
  const withoutInlineCode = withoutBold.replace(/`[^`\n]*`/g, '')
  const withoutDisplayMath = withoutInlineCode.replace(/\$\$[\s\S]*?\$\$/g, '')
  const dollarCount = (withoutDisplayMath.match(/\$/g) ?? []).length
  if (dollarCount % 2 === 1) s += '$'
  return s
}

// ---------------------------------------------------------------------------
// LaTeX 兜底：模型偶尔仍会输出 $...$ / $$...$$，转成可读的纯文本公式再渲染。
// ---------------------------------------------------------------------------

const LATEX_SYMBOLS: Record<string, string> = {
  alpha: 'α', beta: 'β', gamma: 'γ', Gamma: 'Γ', delta: 'δ', Delta: 'Δ',
  epsilon: 'ε', varepsilon: 'ε', zeta: 'ζ', eta: 'η', theta: 'θ', Theta: 'Θ',
  iota: 'ι', kappa: 'κ', lambda: 'λ', Lambda: 'Λ', mu: 'μ', nu: 'ν', xi: 'ξ',
  pi: 'π', Pi: 'Π', rho: 'ρ', sigma: 'σ', Sigma: 'Σ', tau: 'τ', phi: 'φ',
  varphi: 'φ', Phi: 'Φ', chi: 'χ', psi: 'ψ', Psi: 'Ψ', omega: 'ω', Omega: 'Ω',
  times: '×', cdot: '·', div: '÷', pm: '±', mp: '∓', le: '≤', leq: '≤',
  ge: '≥', geq: '≥', ne: '≠', neq: '≠', approx: '≈', sim: '∼', equiv: '≡',
  propto: '∝', to: '→', rightarrow: '→', leftarrow: '←', Rightarrow: '⇒',
  Leftarrow: '⇐', leftrightarrow: '↔', infty: '∞', sum: 'Σ', prod: 'Π',
  int: '∫', partial: '∂', nabla: '∇', degree: '°', circ: '°', angle: '∠',
  perp: '⊥', parallel: '∥', prime: '′', ldots: '…', cdots: '…', dots: '…',
  because: '∵', therefore: '∴', in: '∈', notin: '∉',
}

const SUPERSCRIPT_MAP: Record<string, string> = {
  '0': '⁰', '1': '¹', '2': '²', '3': '³', '4': '⁴', '5': '⁵', '6': '⁶',
  '7': '⁷', '8': '⁸', '9': '⁹', '+': '⁺', '-': '⁻', '=': '⁼', '(': '⁽',
  ')': '⁾', n: 'ⁿ', i: 'ⁱ',
}

const SUBSCRIPT_MAP: Record<string, string> = {
  '0': '₀', '1': '₁', '2': '₂', '3': '₃', '4': '₄', '5': '₅', '6': '₆',
  '7': '₇', '8': '₈', '9': '₉', '+': '₊', '-': '₋', '=': '₌', '(': '₍',
  ')': '₎', a: 'ₐ', e: 'ₑ', h: 'ₕ', i: 'ᵢ', j: 'ⱼ', k: 'ₖ', l: 'ₗ', m: 'ₘ',
  n: 'ₙ', o: 'ₒ', p: 'ₚ', r: 'ᵣ', s: 'ₛ', t: 'ₜ', u: 'ᵤ', v: 'ᵥ', x: 'ₓ',
}

function mapScript(value: string, table: Record<string, string>, fallback: string): string {
  const chars = Array.from(value)
  if (chars.length > 0 && chars.every((ch) => table[ch] !== undefined)) {
    return chars.map((ch) => table[ch]).join('')
  }
  return `${fallback}(${value})`
}

function latexToPlain(raw: string): string {
  let s = raw
  // \text{...} 等包裹：去掉命令，保留内容
  for (let i = 0; i < 3; i += 1) {
    s = s.replace(/\\(?:text|mathrm|mathbf|mathit|operatorname|textbf|textit|ce)\{([^{}]*)\}/g, '$1')
    s = s.replace(/\\(?:d|t)?frac\{([^{}]*)\}\{([^{}]*)\}/g, (_m, a: string, b: string) => {
      const wrap = (v: string) => (/[+\-×÷\s/]/.test(v) ? `(${v})` : v)
      return `${wrap(a)}/${wrap(b)}`
    })
    s = s.replace(/\\sqrt\{([^{}]*)\}/g, (_m, a: string) => `√(${a})`)
  }
  s = s.replace(/\^\s*\{\s*\\circ\s*\}|\^\\circ/g, '°')
  s = s.replace(/\\(?:[,;:!]|quad|qquad)/g, ' ')
  s = s.replace(/\\{2}/g, ' ')
  s = s.replace(/\\[a-zA-Z]+/g, (cmd) => {
    const name = cmd.slice(1)
    if (LATEX_SYMBOLS[name] !== undefined) return LATEX_SYMBOLS[name]
    return name
  })
  // 上下标
  s = s.replace(/\^\s*\{([^{}]*)\}|\^\s*([0-9+\-()a-zA-Z])/g, (_m, a: string | undefined, b: string | undefined) => {
    return mapScript((a ?? b ?? '').trim(), SUPERSCRIPT_MAP, '^')
  })
  s = s.replace(/_\s*\{([^{}]*)\}|_\s*([0-9+\-()a-zA-Z])/g, (_m, a: string | undefined, b: string | undefined) => {
    return mapScript((a ?? b ?? '').trim(), SUBSCRIPT_MAP, '_')
  })
  s = s.replace(/[{}]/g, '')
  s = s.replace(/~/g, ' ')
  s = s.replace(/&/g, ' ')
  return s.replace(/\s+/g, ' ').trim()
}

function isCurrencyLike(inner: string): boolean {
  return /^\s*[\d.,]+\s*$/.test(inner)
}

function replaceMath(text: string): string {
  let out = text.replace(/\$\$([\s\S]+?)\$\$|\\\[([\s\S]+?)\\\]/g, (_m, a: string | undefined, b: string | undefined) => {
    return ' ' + latexToPlain(a ?? b ?? '') + ' '
  })
  out = out.replace(/\\\(([\s\S]+?)\\\)|\$([^$\n]+?)\$/g, (m, a: string | undefined, b: string | undefined) => {
    if (a == null && b != null && isCurrencyLike(b)) return m
    return latexToPlain(a ?? b ?? '')
  })
  return out
}

/** 在代码块与行内代码之外把 $...$ / $$...$$ / \(...\) / \[...\] 转成纯文本公式。 */
export function normalizeMath(source: string): string {
  const parts = (source ?? '').split(/(```[\s\S]*?```|`[^`\n]*`)/g)
  return parts.map((part, idx) => (idx % 2 === 1 ? part : replaceMath(part))).join('')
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
  const balanced = streaming ? balanceStreamingMarkdown(text) : (text ?? '')
  const source = normalizeMath(balanced)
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
