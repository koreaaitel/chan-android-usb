#!/bin/sh
set -eu

usage() {
    cat <<'USAGE'
Usage:
  sh install.sh build ASTERISK_SOURCE [JOBS]
  sudo sh install.sh install ASTERISK_MODULE_DIR ASTERISK_CONFIG_DIR

Build as a regular user using a configured source tree that matches the
installed Asterisk. Install on a Linux systemd host as root.
USAGE
}

fail() {
    printf '%s\n' "$*" >&2
    exit 1
}

directory=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
module="$directory/.build/chan_android_usb.so"
helper="$directory/.build/PhoneBridge/android/helper/phonebridge-helper.jar"

case "${1:-}" in
    build)
        [ "$#" -ge 2 ] && [ "$#" -le 3 ] || { usage >&2; exit 2; }
        source_dir=$2
        jobs=${3:-4}
        case "$jobs" in ''|0|*[!0-9]*) fail "JOBS must be a positive integer." ;; esac
        [ "$(uname -s)" = Linux ] || fail "Build the module on Linux."
        [ -f "$source_dir/makeopts" ] && [ -d "$source_dir/channels" ] ||
            fail "Configure the matching Asterisk source tree first."
        source_file="$source_dir/channels/chan_android_usb.c"
        if [ -e "$source_file" ] || [ -L "$source_file" ]; then
            cmp -s "$directory/asterisk/chan_android_usb.c" "$source_file" ||
                fail "The Asterisk tree already has a different $source_file. Use a clean source tree."
        else
            cp "$directory/asterisk/chan_android_usb.c" "$source_file"
        fi
        sh "$directory/build-audio.sh"
        make -C "$source_dir" menuselect.makeopts
        (cd "$source_dir" && menuselect/menuselect --enable chan_android_usb menuselect.makeopts)
        make -C "$source_dir" -j"$jobs"
        install -m 0644 "$source_dir/channels/chan_android_usb.so" "$module"
        ;;
    install)
        [ "$#" -eq 3 ] || { usage >&2; exit 2; }
        [ "$(uname -s)" = Linux ] && [ "$(id -u)" -eq 0 ] ||
            fail "Install as root on the Linux Asterisk host."
        modules_dir=$2
        config_dir=$3
        [ -d "$modules_dir" ] && [ -f "$config_dir/asterisk.conf" ] ||
            fail "Provide the installed Asterisk module and configuration directories."
        [ -s "$module" ] && [ -s "$helper" ] || fail "Run the build step first."
        app_dir=/usr/local/lib/chan-android-usb
        install -d -m 0755 "$app_dir" /etc/systemd/system
        install -m 0644 "$helper" "$directory/asterisk-gateway.py" "$directory/usb_control.py" \
            "$directory/sms_gateway.py" "$app_dir/"
        if [ ! -e "$config_dir/android_usb.conf" ]; then
            install -m 0644 "$directory/asterisk/android_usb.conf.sample" "$config_dir/android_usb.conf"
        fi
        if [ ! -e "$config_dir/extensions_android_usb.conf" ]; then
            install -m 0644 "$directory/asterisk/extensions.conf.sample" "$config_dir/extensions_android_usb.conf"
        fi
        install -m 0644 "$directory/packaging/chan-android-usb.service" /etc/systemd/system/
        install -m 0755 "$module" "$modules_dir/chan_android_usb.so"
        printf '%s\n' "Installed chan_android_usb. See README.md for dialplan and service activation."
        ;;
    -h|--help) usage ;;
    *) usage >&2; exit 2 ;;
esac
