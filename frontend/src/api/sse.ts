/**
 * SSE (Server-Sent Events) parser for `fetch()` POST streams.
 *
 * - Handles arbitrary chunk boundaries (multi-byte UTF-8, split lines, CRLF).
 * - Ignores comment lines (`: ping`) and blank keepalive frames.
 * - Joins multiple `data:` lines with `\n`.
 * - Supports abort via AbortSignal.
 */

export interface SseMessage {
  id?: string
  event?: string
  data: string
}

export function abortError(): DOMException {
  return new DOMException('The operation was aborted.', 'AbortError')
}

/**
 * Consume an SSE byte stream until EOF (or abort) and call `onMessage` for each frame.
 * Resolution means the stream closed normally; abort rejects with AbortError.
 */
export async function consumeSse(
  body: ReadableStream<Uint8Array>,
  onMessage: (message: SseMessage) => void,
  signal?: AbortSignal,
): Promise<void> {
  if (signal?.aborted) {
    throw abortError()
  }

  const reader = body.getReader()
  const decoder = new TextDecoder('utf-8')
  let buffer = ''

  let eventName: string | undefined
  let dataLines: string[] = []
  let lastId: string | undefined

  const dispatch = () => {
    if (dataLines.length > 0) {
      const message: SseMessage = { data: dataLines.join('\n') }
      if (eventName !== undefined) message.event = eventName
      if (lastId !== undefined) message.id = lastId
      onMessage(message)
    }
    eventName = undefined
    dataLines = []
  }

  const processLine = (rawLine: string) => {
    const line = rawLine.endsWith('\r') ? rawLine.slice(0, -1) : rawLine
    if (line === '') {
      dispatch()
      return
    }
    if (line.startsWith(':')) {
      // Comment / heartbeat line (": ping"). Ignore.
      return
    }
    const colon = line.indexOf(':')
    const field = colon === -1 ? line : line.slice(0, colon)
    let value = colon === -1 ? '' : line.slice(colon + 1)
    if (value.startsWith(' ')) value = value.slice(1)
    if (field === 'event') {
      eventName = value
    } else if (field === 'data') {
      dataLines.push(value)
    } else if (field === 'id') {
      lastId = value
    }
    // Unknown fields are ignored per SSE spec.
  }

  /** Drain complete lines from `buffer`; returns true if an incomplete trailing line remains. */
  const drainLines = () => {
    for (;;) {
      // Normalize CRLF / CR / LF. Wait for the next chunk if a lone CR is at the end.
      let idx = -1
      let sepLen = 1
      for (let i = 0; i < buffer.length; i += 1) {
        const ch = buffer[i]
        if (ch === '\n') {
          idx = i
          sepLen = 1
          break
        }
        if (ch === '\r') {
          if (i + 1 >= buffer.length) {
            // Could be CRLF split across chunks; wait for more data.
            return
          }
          idx = i
          sepLen = buffer[i + 1] === '\n' ? 2 : 1
          break
        }
      }
      if (idx === -1) return
      const line = buffer.slice(0, idx)
      buffer = buffer.slice(idx + sepLen)
      processLine(line)
    }
  }

  const onAbort = () => {
    void reader.cancel().catch(() => undefined)
  }
  signal?.addEventListener('abort', onAbort, { once: true })

  try {
    for (;;) {
      if (signal?.aborted) throw abortError()
      const { done, value } = await reader.read()
      if (signal?.aborted) throw abortError()
      if (done) break
      if (value && value.length > 0) {
        buffer += decoder.decode(value, { stream: true })
        drainLines()
      }
    }
    buffer += decoder.decode()
    drainLines()
    // Flush a trailing line without newline and dispatch any pending frame at EOF.
    if (buffer.length > 0) {
      processLine(buffer)
      buffer = ''
    }
    dispatch()
  } finally {
    signal?.removeEventListener('abort', onAbort)
    try {
      reader.releaseLock()
    } catch {
      // ignore
    }
  }
}
