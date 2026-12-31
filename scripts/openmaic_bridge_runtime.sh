#!/bin/bash
# macOS local rehearsal. Clone only the installed runtime and its build outputs.
set -euo pipefail
umask 077
base=/private/tmp/maic01
root=/private/tmp/maic09-native
port=3091
if [[ ${MAIC_FOCUS:-} == 1 ]]; then
  root=/private/tmp/maic15b-native
  port=3101
fi
case "${1:-}" in
  prepare)
    archive=/private/tmp/openmaic-source27.tar.gz
    [[ $(shasum -a 256 "$archive" | cut -d' ' -f1) == f086c290373459c0049f0b4da07d1b5ea462ef78a8d5b8345afd9cfad1e609e4 ]]
    python3 -c 'import gzip,sys;sys.exit(b"comment=de331b9dcccf62d51475637292b091ef61f2c6c3" not in gzip.open(sys.argv[1]).read(1024))' "$archive"
    mkdir "$root"
    tar -xzf "$archive" -C "$root" --strip-components 1
    for part in node_modules packages public dist; do
      cp -cR "$base/$part" "$root/"
    done
    node scripts/openmaic_inject.mjs
    node scripts/openmaic_inject_widget.mjs
    if [[ ${MAIC_FOCUS:-} == 1 ]]; then
      node scripts/openmaic_inject_cue.mjs
      node scripts/openmaic_inject_quiz.mjs
      node scripts/openmaic_inject_warmup.mjs
      node scripts/openmaic_inject_teaching.mjs
    fi
    ;;
  start)
    cd "$root"
    grep -q rehearsalPort components/edit/PlaybackChromeRoot.tsx
    grep -q teacher-widget-input components/scene-renderers/InteractiveIframeHost.tsx
    [[ ! -e .env && ! -e .env.local && ! -e .env.development && ! -e .env.development.local ]]
    if nc -z 127.0.0.1 "$port"; then echo "$port occupied" >&2; exit 1; fi
    exec env -i PATH="$PATH" HOME="$PWD" OWNER_SINGLE_USER=true OWNER_SINGLE_USER_ID=teacher01 \
      ALLOWED_FRAME_ANCESTORS=http://127.0.0.1:5173 NEXT_TELEMETRY_DISABLED=1 \
      node launcher/next.mjs dev --port "$port" >>runtime.log 2>&1
    ;;
  *) echo 'prepare | start' >&2; exit 2 ;;
esac
