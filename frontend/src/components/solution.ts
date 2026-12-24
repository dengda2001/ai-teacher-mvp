// Preserve units, operators and alternative derivations. Ignore list decoration only.
function normalized(line: string) {
  return line.trim().replace(/^\d+[.)、]\s+/, '').replace(/\s+/g, ' ').replace(/[。.]$/, '')
}

export function distinctSolution(text: string, steps: string[]) {
  const lines = text.split(/\r?\n/).filter(line => line.trim())
  const known = new Set(steps.map(normalized))
  if (steps.length && lines.map(normalized).join(' ') === steps.map(normalized).join(' ')) {
    return { text: '', steps }
  }
  return { text: lines.filter(line => !known.has(normalized(line))).join('\n'), steps }
}
