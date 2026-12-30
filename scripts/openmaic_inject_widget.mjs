// The native sandbox has an opaque origin. Accept only the visible widget's
// WindowProxy and forward numeric input, never a command or arbitrary payload.
import { readFileSync, writeFileSync, realpathSync } from 'node:fs'
import { createHash } from 'node:crypto'
import assert from 'node:assert/strict'
const file = (process.env.MAIC_FOCUS === '1' ? '/private/tmp/maic15b-native' : '/private/tmp/maic09-native') + '/components/scene-renderers/InteractiveIframeHost.tsx'
assert.equal(realpathSync(file), file)
const source = readFileSync(file, 'utf8')
if (!source.includes('teacher-widget-input')) {
  assert.equal(createHash('sha256').update(source).digest('hex'),
    '6b4bae27c147da390bf11ecf6c4244d559469d418d26e486d08962b33573f495')
  const anchor = '  const mediaId = mediaDocumentId(entry.srcDoc);'
  assert.equal(source.split(anchor).length, 2)
  writeFileSync(file, source.replace(anchor, anchor + `
  useEffect(() => {
    const channel = new URLSearchParams(location.search).get('bridge');
    if (!visible || window.parent === window || !channel || !/^[a-f0-9-]{36}$/.test(channel)) return;
    const relay = (event: MessageEvent) => {
      const data = event.data;
      if (!event.source || event.source !== iframeRef.current?.contentWindow || event.origin !== 'null' ||
          data?.kind !== 'teacher-widget-input' || typeof data.name !== 'string' ||
          data.name.length > 50 || !Number.isFinite(data.value)) return;
      window.parent.postMessage({
        kind: 'input', course: location.pathname.split('/').pop(), scene: sceneId,
        channel, name: data.name, value: data.value,
      }, 'http://127.0.0.1:5173');
    };
    window.addEventListener('message', relay);
    return () => window.removeEventListener('message', relay);
  }, [visible, sceneId]);`))
}
