// Attach authored cue_user prompts to native speech boundaries in the disposable runtime.
import { readFileSync, writeFileSync, realpathSync } from 'node:fs'
import { createHash } from 'node:crypto'
import assert from 'node:assert/strict'

const file = (process.env.MAIC_FOCUS === '1' ? '/private/tmp/maic15b-native' : '/private/tmp/maic09-native') + '/components/edit/PlaybackChromeRoot.tsx'
assert.equal(realpathSync(file), file)
let source = readFileSync(file, 'utf8')
if (source.includes('data-testid="prediction-cue"')) process.exit(0)
assert.equal(createHash('sha256').update(source).digest('hex'),
  '778a479ff0b0e21a3fc3e3c35b3db71611f068209c548f3cde7576038d08d9b5')
function replace(anchor, code) {
  assert.equal(source.split(anchor).length, 2, anchor)
  source = source.replace(anchor, () => code)
}
replace("import { normalizeCueUserOptions }", `
import { QuickReplyOptions } from '@/components/roundtable/speech-input';
import { normalizeCueUserOptions }`)
const original = `(fromAgentId, _prompt, options) => {
              const labels = normalizeCueUserOptions(options);
              setCueUserReplies(labels ? { labels, fromAgentId } : undefined);
              setIsCueUser(true);
            }`
replace(original, 'handoff')
const anchor = 'const engineRef = useRef<PlaybackEngine | null>(null);'
replace(anchor, anchor + `
    const handoff = useCallback((fromAgentId?: string, _prompt?: string, options?: string[]) => {
      const labels = normalizeCueUserOptions(options);
      setCueUserReplies(labels ? { labels, fromAgentId } : undefined);
      setIsCueUser(true);
    }, []);
    const [prediction, setPrediction] = useState<{
      scene: string; channel: string; course: string; action: number; interactionId: string; prompt: string;
    }>();
    const [responseDraft, setResponseDraft] = useState('');
    const [sendingPrediction, setSendingPrediction] = useState(false);
    const sendPrediction = (source: string, text: string) => {
      if (!prediction || sendingPrediction) return;
      if (source !== 'draft') setSendingPrediction(true);
      window.parent.postMessage({...prediction, kind: 'cue_user', source, text}, 'http://127.0.0.1:5173');
    };
    useEffect(() => {
      setPrediction(undefined);
      const channel = new URLSearchParams(location.search).get('bridge');
      if (!channel || window.parent === window) return;
      const receive = (event: MessageEvent) => {
        const d = event.data;
        if (event.origin !== 'http://127.0.0.1:5173' || event.source !== window.parent ||
            d?.channel !== channel || d.scene !== currentScene?.id ||
            location.pathname !== '/classroom/' + d.course) return;
        if (d.kind === 'cue_user' && d.cue?.freeResponse && normalizeCueUserOptions(d.cue.options)) {
          engineRef.current?.pause();
          if (lectureSessionIdRef.current) chatAreaRef.current?.pauseBuffer(lectureSessionIdRef.current);
          handoff('teacher', d.cue.prompt, d.cue.options);
          setResponseDraft(d.cue.draft ?? '');
          setSendingPrediction(false);
          setPrediction({scene:d.scene, course:d.course, channel, action:d.cue.action_index,
            interactionId:d.cue.interactionId, prompt:d.cue.prompt});
          setChatAreaCollapsed(false);
        }
        if (d.kind === 'cue_saved') {
          setPrediction(undefined);
          setIsCueUser(false);
          setCueUserReplies(undefined);
          if (engineRef.current?.getMode() === 'paused') engineRef.current.resume();
          if (lectureSessionIdRef.current) chatAreaRef.current?.resumeBuffer(lectureSessionIdRef.current);
        }
      };
      window.addEventListener('message', receive);
      return () => window.removeEventListener('message', receive);
    }, [currentScene?.id, handoff, setChatAreaCollapsed]);
`)
replace('isCueUser={isCueUser}', 'isCueUser={!prediction && isCueUser}')
replace('cueUserOptions={cueUserReplies?.labels}', 'cueUserOptions={prediction ? undefined : cueUserReplies?.labels}')
replace('className="classroom-chat flex shrink-0"', 'className="classroom-chat relative flex shrink-0"')
replace('          <ChatArea', `          {prediction && (
            <section data-testid="prediction-cue" className="absolute inset-x-2 top-14 z-40 max-h-[80%] overflow-auto rounded-xl border border-slate-300 bg-white p-4 text-sm text-slate-900 shadow-lg dark:border-slate-600 dark:bg-slate-900 dark:text-white">
              <strong>预测 · 已暂停</strong>
              <p className="my-3">{prediction.prompt}</p>
              <QuickReplyOptions labels={cueUserReplies?.labels ?? []} full disabled={sendingPrediction}
                onPick={label => sendPrediction('quick', label)} />
              <label className="mt-3 block">自由回答
                <textarea maxLength={500} value={responseDraft} disabled={sendingPrediction}
                  className="my-2 block w-full rounded-lg border border-slate-400 bg-transparent p-2"
                  onChange={e => {setResponseDraft(e.target.value); sendPrediction('draft', e.target.value)}} />
              </label>
              <div className="flex justify-between">
                <button disabled={sendingPrediction} onClick={() => sendPrediction('skip','')}>跳过预测</button>
                <button className="rounded-lg bg-teal-800 px-3 py-2 text-white disabled:opacity-50"
                  disabled={!responseDraft.trim() || sendingPrediction} onClick={() => sendPrediction('free', responseDraft)}>发送预测</button>
              </div>
            </section>
          )}
          <ChatArea`)
replace('const handlePlayPause = useCallback(async () => {', `const handlePlayPause = useCallback(async () => {
      if (document.querySelector('[data-testid="prediction-cue"]')) return;`)
writeFileSync(file, source)
