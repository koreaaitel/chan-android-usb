# chan_android_usb

**English** · [한국어](README.ko.md)

`chan_android_usb` is a native Asterisk channel driver that uses a USB-connected Android phone as a cellular line for Asterisk. Calls enter the Asterisk dialplan as `AndroidUSB/…` channels. Asterisk can ring a SIP extension, answer the phone, carry audio in both directions, and hang up. Each configured phone can handle one active call. An optional outbound socket lets the PBX dial a number through the handset's SIM.

The Linux gateway handles Android USB debugging (ADB) and runs a small call-audio helper on the handset. The build fetches the helper from a pinned upstream source revision. Once installed, the driver and gateway run on the Asterisk host.

[USB debugging and live-call walkthrough with screenshots](docs/android-usb-setup.md)

## Requirements

- Linux with systemd, Asterisk, Python 3.11 or later, and ADB on the system path. The default service uses the `asterisk` user and group and `/run/asterisk` for the channel socket. Give that account access to the Android USB device using your Linux distribution's Android udev rules.
- To build, use a configured Asterisk source tree matching your installed version and build options, its usual compiler and development dependencies, Git, patch, a JDK 17 or later, and the Android SDK platform and build-tools. Set `JAVA_HOME` and `ANDROID_HOME`.
- An Android 13 or later phone with call audio redirection support, a SIM, and a USB data cable. The Android version alone does not guarantee support.

## Install

Clone the repository on the Asterisk host, then build and install. Substitute your Asterisk source, module, and configuration directories.

```sh
git clone https://github.com/koreaaitel/chan-android-usb.git
cd chan-android-usb
sh install.sh build /path/to/configured-asterisk-source
sudo sh install.sh install /usr/lib/asterisk/modules /etc/asterisk
```

The installer places the module, gateway, and phone helper on the host and installs a systemd service. It adds sample configuration files while preserving any existing copies.

1. Add `#include "extensions_android_usb.conf"` to `extensions.conf`. The supplied route answers and echoes calls for testing. Use a dedicated test line. If Asterisk module autoload is disabled, add `load => chan_android_usb.so` under `[modules]` in `modules.conf` for future starts.
2. Load the driver and start the gateway.

   ```sh
   sudo asterisk -rx 'dialplan reload'
   sudo asterisk -rx 'module load chan_android_usb.so'
   sudo systemctl daemon-reload
   sudo systemctl enable --now chan-android-usb
   ```

3. On the unlocked Android phone, enable USB debugging, connect the cable, and approve the Asterisk host's USB debugging prompt. Check `sudo journalctl -u chan-android-usb -n 30` for **ready; waiting for an incoming call**. Call the SIM from a separate phone and confirm you can hear your voice echoed back.

For PBX use, replace the Echo route in `extensions_android_usb.conf` with your dialplan. For example, the following rings a configured PJSIP extension and answers the cellular leg when that extension picks up.

```ini
[from-android-usb]
exten => s,1,Dial(PJSIP/1001,30)
 same => n,Hangup()
```

Reload the dialplan after editing. Confirm answering, two-way audio, and hanging up from either side with a test call. If USB authorization does not appear, check ADB as the service account using `sudo -u asterisk env HOME=/var/lib/chan-android-usb adb devices -l`. A separate ADB daemon already running on the host may need to be stopped so the service account can manage the phone.

## Dial through the Android SIM

Enable `outbound_socket` in `android_usb.conf` and give the gateway the same path with `--outbound-socket`. When the channel is idle, unload and load the module, then restart the gateway. From an authorized dialplan context, call `Dial(AndroidUSB/<number>,35)` for a single phone or `Dial(AndroidUSB/phone01/<number>,35)` for a named phone. The PBX answers the calling leg once the cellular call is active and PCM is available. See [outbound configuration and CLI examples](asterisk/README.md#outbound-calls).

## Incoming caller ID

To pass an incoming number to the Asterisk dialplan as `${CALLERID(num)}`, enable the [optional caller ID companion](asterisk/README.md#incoming-caller-id). The voice channel uses the same two-way USB audio path whether a number is available or withheld.

## Multiple phones and messaging

Copy [the sample device map](asterisk/devices.json.sample) to `/etc/asterisk/android-usb-devices.json` and replace each example serial with the authorized USB serial shown by ADB. Set the following line in `/etc/default/chan-android-usb` and run `sudo systemctl restart chan-android-usb`. Use `${ANDROIDUSB_DEVICE}` in the dialplan to route each phone.

```sh
ANDROIDUSB_OPTIONS="--devices /etc/asterisk/android-usb-devices.json"
```

SMS and text-only MMS (LMS) are optional and require the Android messaging companion. Once messaging is configured, set `MESSAGE(body)` and use `MessageSend(androidusb:phone01:<number>)` for SMS or `MessageSend(androidusb:phone01:lms:<number>)` for LMS. See [device mapping, messaging setup, and verification](asterisk/README.md).

## Compatibility

Tested with Asterisk 22.11.0 on Linux ARM64 and two Android 16 emulators. That setup covered incoming calls, two-way PCM, independent hangup and reconnection, per-phone SMS/LMS routing, and an LMS test with a local MMSC. A Galaxy S22 (SM-S901N, Android 16) was tested on a real SIM for automatic Asterisk outbound dialing, receiving remote PCM, playing synthesized speech audible at the called endpoint, and hanging up. The Samsung helper selects the handset's in-call uplink and leaves its microphone enabled. Other handsets and carrier messaging delivery still need device-specific verification.

## License

KoreaAITel's source is available under the [MIT License](LICENSE). The native channel driver also offers [GPL-2.0-only](LICENSES/GPL-2.0-only.txt) for Asterisk-linked builds. See the [third-party notices](THIRD_PARTY_NOTICES.md).
