#!/bin/bash
# On a Mac, after the build: with the stage screen up, is the app still a normal program at the front?
set -u
cd "$(dirname "$0")/.."
data=$(mktemp -d)
helper=$(npx electron test/mac-front.js)
echo "$helper"
id=$(echo "$helper" | sed -n 's/^DISPLAY //p')
[ -n "$id" ] || { echo "no display id"; exit 1; }
echo "{\"port\": 1, \"startOpenLP\": false, \"autoUpdate\": false, \"confidenceDisplay\": $id}" > "$data/settings.json"
dir=dist/mac-arm64; [ "$(uname -m)" = arm64 ] || dir=dist/mac
AL_USER_DATA="$data" AL_OPENLP_DATA="$data/openlp" "$dir/Abundant Life Live.app/Contents/MacOS/Abundant Life Live" & pid=$!
for _ in $(seq 20); do
  sleep 1
  type=$(lsappinfo info -only ApplicationType "$pid")
  front=$(lsappinfo info -only pid "$(lsappinfo front)")
  [[ "$type" == *Foreground* && "$front" == *"=$pid"* ]] && ok=1 || ok=0
done
echo "THE APP $type, at the front: $front (the app is $pid)"
kill "$pid"
[ "$ok" = 1 ]
