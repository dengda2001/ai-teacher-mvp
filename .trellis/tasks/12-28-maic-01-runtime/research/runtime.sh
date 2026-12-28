#!/bin/bash
set -euo pipefail
umask 077
root=${MAIC_ROOT:-/tmp/maic01}
archive=${MAIC_ARCHIVE:-/tmp/openmaic-source27.tar.gz}
url=http://127.0.0.1:3091/api/v1/capabilities
digest=f086c290373459c0049f0b4da07d1b5ea462ef78a8d5b8345afd9cfad1e609e4
case "$1" in
  prepare)
    [[ $(shasum -a 256 "$archive" | cut -d' ' -f1) == "$digest" ]]
    mkdir "$root"
    tar -xzf "$archive" -C "$root" --strip-components 1
    cd "$root"
    node -v
    npx --yes pnpm@10.28.0 install --frozen-lockfile "${@:2}" >install.log 2>&1
    ;;
  start)
    cd "$root"
    [[ ! -e .env && ! -e .env.local && ! -e .env.development && ! -e .env.development.local ]]
    if nc -z 127.0.0.1 3091; then echo '3091 occupied' >&2; exit 1; fi
    exec env -i PATH="$PATH" HOME="$PWD" OWNER_SINGLE_USER=true OWNER_SINGLE_USER_ID=teacher01 \
      NEXT_TELEMETRY_DISABLED=1 node launcher/next.mjs dev --port 3091 >>runtime.log 2>&1
    ;;
  health)
    curl --noproxy '*' --max-time 90 -fsS "$url" | node -e '
      const {principal,contractVersion}=JSON.parse(require("fs").readFileSync(0));
      if(principal.ownerId!=="teacher01" || principal.kind!=="user" || contractVersion!=="0.35.0") process.exit(1);
      console.log(contractVersion, principal.kind, principal.channel)'
    ;;
  stopped)
    if nc -z 127.0.0.1 3091; then exit 1; fi
    [[ ! -e "$root/data/runtime/connection.json" ]]
    ;;
  *) echo 'prepare [--offline] | start (Ctrl-C to stop) | health | stopped' >&2; exit 2 ;;
esac
