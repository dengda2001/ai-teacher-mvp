import { Fragment, type ReactNode } from 'react'

const SCRIPT_RE = /(_\{\s*([^{}]*?)\s*\}|\^\{([^{}]*?)\})/g

/** Safe inline scientific text: renders `_{...}` / `^{...}` as sub/sup, no HTML injection. */
export function SciText({ text }: { text: string }) {
  const source = text ?? ''
  const nodes: ReactNode[] = []
  let last = 0
  let index = 0
  let match: RegExpExecArray | null
  const re = new RegExp(SCRIPT_RE.source, 'g')
  while ((match = re.exec(source)) !== null) {
    if (match.index > last) nodes.push(<Fragment key={`t-${index++}`}>{source.slice(last, match.index)}</Fragment>)
    const content = match[2] ?? match[3] ?? ''
    if (match[2] !== undefined) {
      nodes.push(<sub key={`t-${index++}`}>{content}</sub>)
    } else {
      nodes.push(<sup key={`t-${index++}`}>{content}</sup>)
    }
    last = match.index + match[0].length
  }
  if (last < source.length) nodes.push(<Fragment key={`t-${index++}`}>{source.slice(last)}</Fragment>)
  return <>{nodes}</>
}
