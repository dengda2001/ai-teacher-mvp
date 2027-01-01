# 15C-6B 上下游索引与七项依赖

## Upstream producers

| Stage | Producer/artifact | Contract consumed by 6B |
| --- | --- | --- |
| 15A | `app/openmaic_teacher_script.py` | versioned teacher-script/cache primitives |
| 15B | native anchors/cues/quiz | native classroom entry and interaction boundaries |
| 15C | LangGraph teaching nodes and wait/resume | formal answer, wait, restore ownership |
| 15C-2 | guided board / dynamic animation | approved source-bound board actions |
| 15C-3 | `app/openmaic_visual_plan.py` | `openmaic-visual-plan/1` candidate schema |
| 15C-4 | `app/openmaic_svg.py` + visual template | SVG whitelist rendering and replay |
| 15C-5 | `app/openmaic_visual_source.py` | New Book image/source fingerprints and fallback |
| 15C-6 | sync template, host bridge, runtime rehearsal | `speech_index`, timeline, pause/resume/restore and theme boundary |

## Downstream consumers

- teacher review cache and explicit approval pointer;
- isolated `openmaic_runtime` classroom export;
- 15C-7 cold generation, cache comparison and teacher blind acceptance (only after 6B completion);
- later 15D/16 consumers, which must not treat a 6B candidate as approved teaching evidence.

## Seven implementation dependencies

1. source/KP legality and New Book provenance;
2. non-copy AI teacher-script generation;
3. 15C-3 visual-plan schema;
4. 15C-4 SVG safe renderer;
5. 15C-5 image fingerprint/fallback;
6. 15C-6 speech/timeline synchronization and theme bridge;
7. immutable teacher review cache plus isolated classroom import.

## Explicit non-dependencies

15C-7 blind sampling is a downstream gate, not an input to implementation. Native single-choice/experiment and LangGraph are compatibility boundaries, not replacement targets. Real TTS/ASR credentials are deferred; subtitle-paced playback remains the fallback.
