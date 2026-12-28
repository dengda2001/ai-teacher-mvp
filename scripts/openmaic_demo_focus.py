"""Apply the two reviewed demo cue sheets to OpenMAIC de331b9's players.

Run against an isolated checkout. Course data and the upstream reference exports
stay intact. Rebuild the standalone player before exporting focused HTML.
"""
import argparse
import json
from pathlib import Path

# Narration IDs, not cursor offsets: seeking and replay use the same target.
# These references belong to the two pilot course versions only.
FOCUS = {
    "action_nD7csyRP": "text_HGGilKH9",  # heat
    "action_U4_SrbpQ": "text_VPIe5NFL",  # prediction
    "action_auXpbs38": "latex_p4lCmYuo",
    "action_sAaB_sFz": "text_F-yl3fWG",
    "action_B36R4rd3": "text_udUhqy4k",  # voltage
    "action_LJK2wXOc": "text_glS3IPfu",  # power
    "action_tohTMfEy": "text_9ccKNBj5",  # energy
    "action_10O9_sCf": "text_w4UAeIME",
    "action_jCfEo09s": "text_1VnBxZMJ",  # sector
    "action_eFr4Voeb": "text_1VnBxZMJ",
    "action_k5fmNDuu": "text_w6e9THtY",
    "action_OZj3Xb7_": "text_tvL0RxCJ",
    "action_yDrvMDgN": "latex_czPtrIIo",
    "action_dCK2er1P": "latex_kEir52OM",
    "action_JthAzJPT": "latex_MUSwbGiO",
    "action_Xvoy_m6G": "latex_MfAfS_lv",
}

IMPORT = "import { demoFocus } from '@/lib/choreography/demo-focus';\n"
PATCHES = {
    'playback/engine.ts': [
        ('        const speechAction = action as SpeechAction;', '''        const speechAction = action as SpeechAction;
        const focus = demoFocus.get(speechAction.id);
        if (focus) {
          this.actionEngine.clearEffects();
          useCanvasStore.getState().setSpotlight(focus, { dimness: 0.42 });
        }'''),
        ('    this.callbacks.onUserInterrupt?.(text);', '''    if (this.savedSceneIndex !== null &&
        demoFocus.has(this.scenes[this.savedSceneIndex]?.actions?.[resumeIndex]?.id ?? '')) {
      this.actionEngine.clearEffects();
    }
    this.callbacks.onUserInterrupt?.(text);'''),
    ],
    'standalone-player/playback/sequencer.ts': [
        ('        this.setView({ ...this.view, caption: text.trim() ? text : null });', '''        const focus = demoFocus.get(action.id);
        if (focus) this.clearEffectTimer();
        this.setView({
          ...this.view,
          caption: text.trim() ? text : null,
          effects: focus ? { spotlight: { elementId: focus, dimness: 0.42 } } : this.view.effects,
        });'''),
        ('        if (!control.signal.aborted) this.setView({ ...this.view, caption: null });', '''        if (!control.signal.aborted) {
          this.setView({ ...this.view, caption: null, effects: focus ? {} : this.view.effects });
        }'''),
    ],
}


def apply(root: Path) -> None:
    changes = {}
    for relative, replacements in PATCHES.items():
        path = root / 'lib' / relative
        source = path.read_text()
        for original, replacement in replacements:
            if replacement in source:
                continue
            if source.count(original) != 1:
                raise ValueError(f'Unexpected player source: {path}')
            source = source.replace(original, replacement)
        changes[path] = source if IMPORT in source else IMPORT + source
    module = root / 'lib/choreography/demo-focus.ts'
    module.write_text('export const demoFocus = new Map<string, string>('
                      + json.dumps(list(FOCUS.items()), indent=2) + ');\n')
    for path, source in changes.items():
        if source != path.read_text():
            path.write_text(source)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('checkout', type=Path)
    apply(parser.parse_args().checkout)
