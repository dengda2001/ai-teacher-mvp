// Only the pinned, disposable 3101 player accepts the signed rehearsal shell.
import assert from 'node:assert/strict'
import { createHash } from 'node:crypto'
import { readFileSync, realpathSync, writeFileSync } from 'node:fs'

assert.equal(process.env.MAIC_FOCUS, '1')
function patch(path, digest, changes) {
  const file = '/private/tmp/maic15b-native/components/' + path
  assert.equal(realpathSync(file), file)
  let src = readFileSync(file, 'utf8')
  if (src.includes('// MAIC15C')) return
  assert.equal(createHash('sha256').update(src).digest('hex'), digest)
  for (const [anchor, replacement] of changes) {
    assert.equal(src.split(anchor).length, 2, anchor)
    src = src.replace(anchor, () => replacement)
  }
  writeFileSync(file, src)
}

patch('edit/PlaybackChromeRoot.tsx', 'e66f5d78aa12f85efc541bc9432370feaddf29b84f821a8013168f04aefb55ee', [
  ['const index = Number(params.get(\'at\'));', `// MAIC15C
  const index = Number(params.get('at'));`],
  ['cursor: params.get', `guided: params.get('teaching') === '1',
    cursor: params.get`],
  ['// Auto-play: advance to next scene after a short pause', `
            if (port?.guided) {
              if (engineRef.current === engine) port.emit('complete', (currentScene.actions?.length ?? 0) - 1);
              return;
            }
            // Auto-play: advance to next scene after a short pause`],
  ['const autoStartRef = useRef(false);', `const autoStartRef = useRef(false);
    const held = useRef(false);
    const restoredTeaching = useRef(false);
    useEffect(() => {
      const params = new URLSearchParams(location.search);
      const channel = params.get('bridge');
      if (!channel || params.get('teaching') !== '1' || window.parent === window) return;
      const receive = (e: MessageEvent) => {
        const d = e.data, engine = engineRef.current;
        if (!engine || !currentScene || e.source !== window.parent || e.origin !== 'http://127.0.0.1:5173' ||
            d?.channel !== channel || location.pathname !== '/classroom/' + d.course ||
            currentScene.id !== d.scene || engine.getCurrentSceneId() !== d.scene) return;
        const stage = useStageStore.getState();
        if (stage.currentSceneId !== d.scene) return;
        if (d.kind === 'hold') {
          held.current = true;
          engine.pause();
          if (lectureSessionIdRef.current) chatAreaRef.current?.pauseBuffer(lectureSessionIdRef.current);
        } else if (d.kind === 'release') {
          held.current = false;
          if (engine.getMode() === 'paused') engine.resume();
          else if (engine.getMode() === 'idle' && !engine.isExhausted()) engine.continuePlayback();
          if (lectureSessionIdRef.current) chatAreaRef.current?.resumeBuffer(lectureSessionIdRef.current);
        } else if (d.kind === 'advance' && !held.current && engine.isExhausted()) {
          const i = stage.scenes.findIndex(s => s.id === d.scene);
          const next = stage.scenes[i+1];
          if (i >= 0 && next && next.id === d.next && ['slide','interactive'].includes(next.type)) {
            autoStartRef.current = true;
            stage.setCurrentSceneId(next.id);
          } else rehearsalPort(d.course, d.scene)?.emit('navigation_error', 0);
        }
      };
      window.addEventListener('message', receive);
      return () => window.removeEventListener('message', receive);
    }, [currentScene]);`],
  ['if (port) savedResumeActionIndex = port.cursor;', `if (port) savedResumeActionIndex = port.cursor;
        if (port?.guided && !restoredTeaching.current && currentScene) {
          const target = new URLSearchParams(location.search).get('scene');
          const stage = useStageStore.getState();
          if (target && currentScene.id !== target && stage.scenes.some(s => s.id === target)) {
            stage.setCurrentSceneId(target);
            return;
          }
          restoredTeaching.current = true;
        }`],
  ['if (port && !autoStartRef.current && savedResumeActionIndex > 0', `if (port?.guided && !autoStartRef.current && savedResumeActionIndex > 0 &&
            savedResumeActionIndex < (currentScene.actions?.length ?? 0)) {
          // The parent restores the experiment controls from its validated checkpoint.
          engine.restoreFromSnapshot({...engine.getSnapshot(), actionIndex: savedResumeActionIndex});
          updateCurrentPlaybackActionIndex(savedResumeActionIndex);
          const action = currentScene.actions?.[savedResumeActionIndex];
          if (action?.type === 'speech') setLectureSpeech(action.text);
          port.emit('ready', savedResumeActionIndex);
          activeSceneIdRef.current = currentScene.id;
          return;
        }
        if (port && !autoStartRef.current && savedResumeActionIndex > 0`],
  ['if (document.querySelector(\'[data-testid="prediction-cue"]\')) return;', `if (held.current || document.querySelector('[data-testid="prediction-cue"]')) return;
      const port = currentScene && rehearsalPort(location.pathname.split('/').pop(), currentScene.id);
      if (port?.guided && engineRef.current?.getMode() === 'playing') {
        held.current = true;
        engineRef.current.pause();
        if (lectureSessionIdRef.current) chatAreaRef.current?.pauseBuffer(lectureSessionIdRef.current);
        port.emit('pause', currentPlaybackActionIndexRef.current);
        return;
      }`],
])
patch('scene-renderers/InteractiveIframeHost.tsx', '9d76405044b55410bb9190d30c6380e07d29d694df6a2f85f6ef94a2f510ffce', [
  ['const relay = (event: MessageEvent) => {', `// MAIC15C
    const relay = (event: MessageEvent) => {
      const d = event.data;
      if (event.source === window.parent && event.origin === 'http://127.0.0.1:5173' &&
          d?.channel === channel && d.scene === sceneId && d.kind === 'experiment' &&
          location.pathname === '/classroom/' + d.course && [1,1.5,2].includes(d.current)) {
        iframeRef.current?.contentWindow?.postMessage({type:'HEAT_RESTORE', current:d.current,
          enabled:d.enabled === true, voltage:d.voltage === true, lattice:d.lattice === true}, '*');
        return;
      }`],
])
