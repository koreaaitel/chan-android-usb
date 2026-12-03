#!/bin/sh
set -eu

root=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
sdk=${ANDROID_HOME:-${ANDROID_SDK_ROOT:-$HOME/Library/Android/sdk}}
tools="$sdk/build-tools/36.0.0"
platform="$sdk/platforms/android-36/android.jar"
out="$root/../.build/android-sms"
export JAVA_HOME=${JAVA_HOME:-$(/usr/libexec/java_home 2>/dev/null || true)}
if [ -z "$JAVA_HOME" ]; then
    printf '%s\n' 'Set JAVA_HOME to a JDK 17 or newer.' >&2
    exit 1
fi
mkdir -p "$out"
scratch=$(mktemp -d "$out/build.XXXXXX")
trap 'rm -r "$scratch"' EXIT
mkdir "$scratch/classes" "$scratch/dex"

"$JAVA_HOME/bin/javac" --release 11 -classpath "$platform" -d "$scratch/classes" \
    "$root"/src/dev/clawcall/usbsms/*.java
"$tools/d8" --min-api 31 --lib "$platform" --output "$scratch/dex" "$scratch"/classes/dev/clawcall/usbsms/*.class
"$tools/aapt2" link -I "$platform" --manifest "$root/AndroidManifest.xml" \
    --min-sdk-version 31 --target-sdk-version 36 --version-code 1 --version-name 0.1.0 \
    -o "$scratch/unsigned.apk"
(cd "$scratch/dex" && zip -q "$scratch/unsigned.apk" classes.dex)
"$tools/zipalign" -f 4 "$scratch/unsigned.apk" "$scratch/aligned.apk"

debug_key="$out/debug.keystore"
if [ ! -f "$debug_key" ]; then
    (umask 077; "$JAVA_HOME/bin/keytool" -genkeypair -noprompt -keystore "$debug_key" \
        -storepass android -keypass android -alias androiddebugkey -keyalg RSA -keysize 2048 \
        -validity 3650 -dname 'CN=Android Debug,O=ClawCall,C=US')
fi
"$tools/apksigner" sign --ks "$debug_key" --ks-pass pass:android \
    --out "$out/clawcall-usb-sms.apk" "$scratch/aligned.apk"
"$tools/apksigner" verify "$out/clawcall-usb-sms.apk"
printf 'Built %s\n' "$out/clawcall-usb-sms.apk"
