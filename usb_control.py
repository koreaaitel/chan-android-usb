"""Android call control for the Asterisk USB gateway."""

import os


def adb_environment():
    env = os.environ.copy()
    for name in ("ADB_SERVER_SOCKET", "ANDROID_ADB_SERVER_ADDRESS", "ANDROID_ADB_SERVER_PORT", "ANDROID_SERIAL"):
        env.pop(name, None)
    return env


DEVICE_SCRIPT = r"""
call_state() {
    # Keep the telephony dump on the phone. It can contain caller information.
    dumpsys -t 3 telephony.registry | awk '
        /^[[:space:]]*mCallState=[012][[:space:]]*$/ {
            seen[$1] = 1
        }
        END {
            if (seen["mCallState=1"] && seen["mCallState=2"]) print "multiple"
            else if (seen["mCallState=1"]) print "ringing"
            else if (seen["mCallState=2"]) print "off-hook"
            else if (seen["mCallState=0"]) print "idle"
            else print "unknown"
        }'
}

state=$(call_state)
case "$1" in
    status)
        printf '%s\n' "$state"
        [ "$state" != unknown ]
        exit $?
        ;;
    answer)
        required=ringing
        expected=off-hook
        key=KEYCODE_CALL
        ;;
    reject)
        required=ringing
        expected=idle
        key=KEYCODE_ENDCALL
        ;;
    hangup)
        required=off-hook
        expected=idle
        key=KEYCODE_ENDCALL
        ;;
    *) exit 2 ;;
esac

if [ "$state" != "$required" ]; then
    printf 'Call action requires %s; phone reports %s.\n' "$required" "$state"
    exit 3
fi

if ! input keyevent "$key"; then
    printf 'Android rejected the call control key.\n'
    exit 4
fi

for attempt in 1 2 3 4 5 6 7 8; do
    state=$(call_state)
    if [ "$state" = "$expected" ]; then
        printf '%s\n' "$state"
        exit 0
    fi
    sleep 0.25
done
printf 'Call transition to %s was not confirmed; phone reports %s.\n' "$expected" "$state"
exit 5
"""


# Filter the current Telecom calls on the phone so phone numbers never enter gateway logs.
CURRENT_CALL_SCRIPT = r"""
dumpsys -t 3 telecom | awk '
    /^[[:space:]]*mCalls:[[:space:]]*$/ { print "CALLS"; live = 1; next }
    live && /^[[:space:]]*m[A-Z][A-Za-z]+:/ { exit }
    live && /\[Call id=[A-Za-z0-9@_-]+, state=[A-Z_]+,/ {
        sub(/^.*\[Call id=/,"")
        sub(/,.state=/," ")
        sub(/,.*/,"")
        print
    }'
"""
