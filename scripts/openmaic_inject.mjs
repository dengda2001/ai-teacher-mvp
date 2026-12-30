// Patch only the disposable installed copy. Guard both source version and replacement count.
import { readFileSync, writeFileSync, realpathSync } from 'node:fs'
import { createHash } from 'node:crypto'
import assert from 'node:assert/strict'

const file = (process.env.MAIC_FOCUS === '1' ? '/private/tmp/maic15b-native' : '/private/tmp/maic09-native') + '/components/edit/PlaybackChromeRoot.tsx'
assert.equal(realpathSync(file), file)
let source = readFileSync(file, 'utf8')
assert.equal(createHash('sha256').update(source).digest('hex'),
  'f37cf274fd9651383a96889a767a466bf38689ec80395410f23516f2230957b4')
function replace(anchor, code) {
  assert.equal(source.split(anchor).length, 2, anchor)
  source = source.replace(anchor, () => code)
}

// No incoming commands. A same-course deep link supplies a bounded navigation
// request. Only registered parent pages can receive cursor messages.
const adapter = `
function rehearsalPort(stageId: string | undefined, scene: string) {
  if (window.parent === window || !stageId || location.pathname !== '/classroom/' + stageId) return;
  const params = new URLSearchParams(location.search);
  const channel = params.get('bridge');
  if (!channel || !/^[a-f0-9-]{36}$/.test(channel)) return;
  const index = Number(params.get('at'));
  return {
    cursor: params.get('scene') === scene && Number.isSafeInteger(index) && index >= 0 ? index : 0,
    emit(kind: string, action: number, type?: string) {
      window.parent.postMessage({ channel, course: stageId, scene, kind, action, type }, 'http://127.0.0.1:5173');
    },
  };
}
`
replace("import { normalizeCueUserOptions }", adapter + "\nimport { normalizeCueUserOptions }")
replace('if (currentScene && playbackStageId && savedResumeActionIndex > 0) {', `
        const port = currentScene ? rehearsalPort(playbackStageId, currentScene.id) : undefined;
        if (port) savedResumeActionIndex = port.cursor;
        if (currentScene && playbackStageId && savedResumeActionIndex > 0) {`)
replace('updateCurrentPlaybackActionIndex(snapshot.actionIndex);', `
            if (engine.getMode() === 'playing') {
              port?.emit('action', snapshot.actionIndex, currentScene.actions?.[snapshot.actionIndex]?.type);
            }
            updateCurrentPlaybackActionIndex(snapshot.actionIndex);`)
replace('engineRef.current = engine;', `engineRef.current = engine;
        if (port && !autoStartRef.current && savedResumeActionIndex > 0 && !engine.canJumpToAction(savedResumeActionIndex)) {
          // Rebuilding widget state by skipping actions is unsafe. Restart this scene explicitly.
          savedResumeActionIndex = 0;
          updateCurrentPlaybackActionIndex(0);
          setLectureSpeech(null);
          port.emit('restart', 0);
        } else if (port && (autoStartRef.current || savedResumeActionIndex === 0)) {
          port.emit('ready', 0);
        }`)
replace('if (!restored || engineRef.current !== engine) return;', `if (!restored || engineRef.current !== engine) return;
                port?.emit('ready', savedResumeActionIndex);`)
writeFileSync(file, source)
