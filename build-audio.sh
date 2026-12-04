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

patch_file="$directory/patches/phonebridge-samsung-telephony.patch"
patch_id=$(git hash-object "$patch_file")
stamp="$directory/.build/helper-$revision-$patch_id"
jar="$upstream/android/helper/phonebridge-helper.jar"
if [ ! -f "$stamp" ] || [ ! -f "$jar" ]; then
    scratch=$(mktemp -d "$directory/.build/phonebridge-helper.XXXXXX")
    trap 'rm -rf "$scratch"' EXIT
    git -C "$upstream" archive "$revision" android/helper/src scripts/build-android-helper.sh |
        tar -x -C "$scratch"
    patch -s -d "$scratch" -p1 < "$patch_file"
    sh "$scratch/scripts/build-android-helper.sh"
    mv "$scratch/android/helper/phonebridge-helper.jar" "$jar"
    touch "$stamp"
fi
printf '%s\n' "$jar"
