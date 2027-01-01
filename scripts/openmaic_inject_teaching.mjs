// Only the pinned, disposable 3101 player accepts the signed rehearsal shell.
import assert from 'node:assert/strict'
import { createHash } from 'node:crypto'
import { readFileSync, realpathSync, writeFileSync } from 'node:fs'

assert.equal(process.env.MAIC_FOCUS, '1')
function patch(path, digest, changes, marker = '// MAIC15C') {
  const file = '/private/tmp/maic15b-native/components/' + path
  assert.equal(realpathSync(file), file)
  let src = readFileSync(file, 'utf8')
  if (src.includes(marker)) return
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

// Extend an existing 15C installation as well as a freshly prepared one.
patch('scene-renderers/quiz-view.tsx', 'f149182c1ef9dd475bb0eff5591e6e43f431e5940b227b9fa570e056591f086d', [
  ['function SingleChoiceQuestion({', '// MAIC15C2\nexport function SingleChoiceQuestion({'],
], '// MAIC15C2')
patch('edit/PlaybackChromeRoot.tsx', 'b6d69962ee3f1ca732fc4bd9e22ec2e910d1d1f97b190226c2ed1162a215ba1d', [
  ['function rehearsalPort(', `// MAIC15C2
import { SingleChoiceQuestion } from '@/components/scene-renderers/quiz-view';
function rehearsalPort(`],
  ['const held = useRef(false);', `const held = useRef(false);
    const [check, setCheck] = useState<{
      course: string; scene: string; channel: string; token: string; prompt: string;
      options: string[]; value?: string; review?: string; correct?: string; pending?: boolean;
    }>();`],
  ["if (d.kind === 'hold') {", `if (d.kind === 'board_question') {
          if (!d.prompt) { setCheck(undefined); return; }
          if (!held.current || !Array.isArray(d.options) || d.options.length !== 4) return;
          setCheck(prev => ({...d, value: d.review || (prev?.token === d.token ? prev?.value : undefined)}));
          return;
        }
        if (d.kind === 'hold') {`],
  ['        <div\n          className="classroom-chat relative flex shrink-0"', `        {check && check.scene === currentScene?.id &&
          <section data-testid="board-question" className="fixed inset-0 z-[100] flex items-center justify-center bg-black/40 p-4">
            <div className="max-h-full w-full max-w-xl space-y-4 overflow-auto rounded-2xl bg-white p-5 shadow-xl dark:bg-gray-900">
              <SingleChoiceQuestion question={{id:check.token, type:'single', question:check.prompt,
                options:check.options.map(o => ({value:o[0], label:o.slice(3)})),
                ...(check.correct ? {answer:[check.correct]} : {})}}
                index={0} value={check.value} disabled={!!check.review || check.pending}
                result={check.review ? {questionId:check.token, earned:0, correct:check.review === check.correct,
                  status:check.review === check.correct ? 'correct' : 'incorrect'} : undefined}
                onChange={value => setCheck({...check, value})} />
              <button className="rounded-xl bg-violet-600 px-5 py-3 text-white disabled:opacity-40"
                disabled={!check.value || check.pending}
                onClick={() => {
                  if (check.review) { setCheck(undefined); return; }
                  setCheck({...check,pending:true});
                  window.parent.postMessage({kind:'board_submit', channel:check.channel, scene:check.scene,
                    course:check.course, token:check.token, value:check.value}, 'http://127.0.0.1:5173');
                }}>{check.review ? '继续实验' : '确认预测'}</button>
            </div>
          </section>}
        <div
          className="classroom-chat relative flex shrink-0"`],
], '// MAIC15C2')
patch('scene-renderers/InteractiveIframeHost.tsx', '3bfbb38473c3e6b06444cbd855f45207054fde0768325ac224c4a08a07bf4848', [
  ['const d = event.data;', `// MAIC15C2
      const d = event.data;
      if (event.source === window.parent && event.origin === 'http://127.0.0.1:5173' &&
          d?.channel === channel && d.scene === sceneId && d.kind === 'board_restore' &&
          location.pathname === '/classroom/' + d.course && Number.isInteger(d.progress) && d.progress >= 0) {
        const restore = () => iframeRef.current?.contentWindow?.postMessage({
          type:'SET_WIDGET_STATE', state:{progress:d.progress}}, '*');
        restore();
        iframeRef.current?.addEventListener('load', restore, {once:true});
        return;
      }`],
], '// MAIC15C2')

// QuestionCard defaults to one point. Only the assigned prediction omits scoring.
patch('edit/PlaybackChromeRoot.tsx', 'f59cf8fab08000a0463e1e41961254e0ff2c1ca279976956a0a324f757ef15f2', [
  ["<SingleChoiceQuestion question={{id:check.token, type:'single', question:check.prompt,",
    `{/* MAIC15C2 ungraded */}
              <SingleChoiceQuestion question={{id:'heat-4ohm-board-v1', points:0, type:'single', question:check.prompt,`],
  ["questionId:check.token, earned:0", "questionId:'heat-4ohm-board-v1', earned:0"],
], 'MAIC15C2 ungraded')
patch('scene-renderers/quiz-view.tsx', '775fb84830897bb842f57219ebfc3113e0b0796dc5d7c59db76eb11394d492f2', [
  ["{pts} {t('quiz.pointsSuffix')}", `{/* MAIC15C2 ungraded */}
              {question.id === 'heat-4ohm-board-v1' && pts === 0
                ? '课堂预测 · 不计分' : <>{pts} {t('quiz.pointsSuffix')}</>}`],
], 'MAIC15C2 ungraded')

// Keep the disposable player's own speed control as the single rate source.
patch('scene-renderers/InteractiveIframeHost.tsx', 'bbf19b57930ded60dadc33b68833186236075d3184d6f7fcc3e3fe464070d440', [
  ['function PooledIframe({', `// MAIC15C6
import { useSettingsStore as teachingSettings } from '@/lib/store/settings';
function PooledIframe({`],
  ['const relay = (event: MessageEvent) => {', `let visual: {planVersion:string;interactionId:string} | undefined;
    let seq = 0;
    const update = (payload: object) => {
      if (!visual) return;
      iframeRef.current?.contentWindow?.postMessage({type:'SET_WIDGET_STATE',
        state:{...visual, sessionId:channel, seq:++seq, ...payload}}, '*');
    };
    const unsubscribe = teachingSettings.subscribe((next, prev) => {
      if (next.playbackSpeed !== prev.playbackSpeed) update({rate:next.playbackSpeed});
    });
    const relay = (event: MessageEvent) => {`],
  ['// MAIC15C2\n      const d = event.data;', `// MAIC15C2
      const d = event.data;
      if (event.source === window.parent && event.origin === 'http://127.0.0.1:5173' &&
          d?.channel === channel && d.scene === sceneId && location.pathname === '/classroom/' + d.course) {
        if (d.kind === 'visual_init' && !visual && /^[a-f0-9]{64}$/.test(d.planVersion) &&
            /^svg-[a-f0-9]{16}$/.test(d.interactionId)) {
          visual = {planVersion:d.planVersion, interactionId:d.interactionId};
          const initialize = () => {
            seq = 0;
            update({rate:teachingSettings.getState().playbackSpeed});
            if (Number.isInteger(d.progress) && d.progress > 0) update({progress:d.progress});
            update({command:d.paused ? 'pause' : 'resume'});
          };
          initialize();
          iframeRef.current?.addEventListener('load', initialize, {once:true});
        }
        if (d.kind === 'hold' || d.kind === 'release') update({command:d.kind === 'hold' ? 'pause' : 'resume'});
      }
      if (visual && event.source === iframeRef.current?.contentWindow && event.origin === 'null' &&
          d?.type === 'VISUAL_SYNC' && d.sessionId === channel && d.planVersion === visual.planVersion &&
          d.interactionId === visual.interactionId) {
        window.parent.postMessage({kind:'visual_report', channel, course:location.pathname.split('/').pop(),
          scene:sceneId, report:d}, 'http://127.0.0.1:5173');
        return;
      }`],
  ["return () => window.removeEventListener('message', relay);",
    "return () => { unsubscribe(); window.removeEventListener('message', relay); };"],
], '// MAIC15C6')

// Native player owns the speech bubble and theme, including standalone preview.
patch('scene-renderers/InteractiveIframeHost.tsx', 'b68ca3ff6fd227a91c5b0f7c877e267d9363cec8c31ed10f6465cc47f8e2dc97', [
  ['  const mediaId = mediaDocumentId(entry.srcDoc);', `  const mediaId = mediaDocumentId(entry.srcDoc);
  // MAIC15C6B
  useEffect(() => {
    const frame = iframeRef.current;
    if (!frame || !visible || !entry.srcDoc.includes('VISUAL_PRESENTATION')) return;
    const root = document.documentElement;
    const present = () => frame.contentWindow?.postMessage({
      type:'VISUAL_PRESENTATION', theme:root.classList.contains('dark') ? 'dark' : 'light'
    }, '*');
    const observer = new MutationObserver(present);
    observer.observe(root, {attributes:true, attributeFilter:['class']});
    frame.addEventListener('load', present);
    present();
    return () => { observer.disconnect(); frame.removeEventListener('load', present); };
  }, [visible, entry.srcDoc]);`],
], '// MAIC15C6B')
