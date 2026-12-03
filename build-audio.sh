#!/bin/sh
set -eu

if [ "$#" -ne 0 ]; then
    printf '%s\n' 'Usage: sh build-audio.sh' >&2
    exit 2
fi

directory=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
upstream="$directory/.build/PhoneBridge"
revision=3feb31e548f0823ab760de797e5d6f0ee9ff90d3

if [ ! -d "$upstream/.git" ]; then
    mkdir -p "$upstream"
    git -C "$upstream" init -q
    git -C "$upstream" remote add origin https://github.com/AbinMadathil07/PhoneBridge.git
fi
if ! git -C "$upstream" rev-parse --verify HEAD >/dev/null 2>&1; then
    git -C "$upstream" fetch --depth 1 origin "$revision"
    git -C "$upstream" checkout --detach FETCH_HEAD
fi
if [ "$(git -C "$upstream" rev-parse HEAD)" != "$revision" ]; then
    printf '%s\n' 'Unexpected PhoneBridge checkout revision.' >&2
    exit 1
fi

if [ ! -f "$directory/.build/helper-$revision" ] || [ ! -f "$upstream/android/helper/phonebridge-helper.jar" ]; then
    sh "$upstream/scripts/build-android-helper.sh"
    touch "$directory/.build/helper-$revision"
fi
printf '%s\n' "$upstream/android/helper/phonebridge-helper.jar"
