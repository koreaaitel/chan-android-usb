# `chan_android_usb`

An inbound cellular call on a configured Android phone creates an `AndroidUSB/…` channel on a Linux Asterisk host. `Answer()` or a bridged extension answering takes the cellular call. Hanging up propagates in either direction. The channel uses mono `slin16`, with Asterisk handling any translation needed for the other leg. Multiple phones can each handle one call concurrently. Outbound dialing is available when explicitly enabled.

## Deployment

Follow the [installation guide](../README.md) for the default Linux systemd setup.
For a manual deployment, copy the module from `channels/chan_android_usb.so` in a configured Asterisk tree built with the driver. Install the gateway Python files and the Android helper from `sh build-audio.sh`, then run the gateway as the Asterisk service account:

```sh
python3 asterisk-gateway.py --socket /run/asterisk/android-usb.sock --helper-jar /path/to/phonebridge-helper.jar
```

The Asterisk module and gateway share a local Unix socket. The gateway account needs access to the socket and to the authorized USB device. The configured socket directory should be controlled by the service account or group.

The gateway waits for decoded PCM before acknowledging answer to Asterisk. It asks Android to mute the handset microphone during the bridge. Use a dedicated phone and SIM. The gateway operates on the handset's current call.

## Outbound calls

Set `outbound_socket=/run/asterisk/android-usb-outbound.sock` in `android_usb.conf` and append `--outbound-socket /run/asterisk/android-usb-outbound.sock` to the gateway command or its `ANDROIDUSB_OPTIONS` setting. When the channel is idle, unload and load the module, then restart the service. Grant both service accounts access to the socket directory. The dialplan context that exposes SIM dialing controls who may place calls.

A single device accepts `Dial(AndroidUSB/<number>,35)`. A named device accepts `Dial(AndroidUSB/phone01/<number>,35)`. Use the handset's default voice SIM and use a dedicated handset. Each phone can handle one call at a time. The gateway checks Android Telecom for the active call before acknowledging answer. On Android builds with incompatible call-state output, dialing or answer confirmation may fail.

For an authorized test with the Asterisk CLI and the installed `res_clioriginate`, `app_playback`, `codec_resample`, and `format_sln` modules:

```text
channel originate AndroidUSB/phone01/<number> application Playback /path/to/test-voice
```

Place signed-linear 16 kHz mono PCM in `/path/to/test-voice.sln16`. Confirm the called endpoint actually receives the spoken audio. The Galaxy S22 path uses the Samsung in-call uplink and keeps the handset microphone enabled. USB capture leaves handset call playback available.

## Incoming caller ID

Build and install the [Android companion](#carrier-sms-multipart-text-and-lms), then open it and choose **Allow incoming caller ID for the USB gateway**. Grant Phone and Call logs access. Android must allowlist the restricted call log permission at install time. The SMS permissions are optional for caller ID.

Add `--caller-id` to `ANDROIDUSB_OPTIONS` in `/etc/default/chan-android-usb`, or to the manual gateway command. Restart the gateway and load the matching channel module. The number is available as `${CALLERID(num)}` from the first dialplan priority. The companion checks that the phone has one active modem and is still ringing. A withheld, unavailable, stale, or unsupported number leaves caller ID unset. The number is retained briefly in memory and read only by the authorized ADB shell.

The same incoming channel carries 16 kHz signed-linear audio in both directions. The gateway starts the Android audio helper over USB for the call. Use the Echo dialplan or bridge to a SIP extension to validate both directions on your device.

## Multiple USB phones

Use `adb devices -l` to look up the USB serials of the authorized phones. Copy [`devices.json.sample`](devices.json.sample) and replace the example serials with distinct physical USB serials. The JSON keys are fixed names for Asterisk. They follow the configured serial when a phone moves to a different USB port. The gateway only selects an authorized entry identified as USB by ADB.

```sh
python3 asterisk-gateway.py --socket /run/asterisk/android-usb.sock \
  --helper-jar /path/to/phonebridge-helper.jar --devices /etc/asterisk/android-usb-devices.json \
  --sms-socket /run/asterisk/android-usb-sms.sock
```

With the systemd installation, set `ANDROIDUSB_OPTIONS="--devices /etc/asterisk/android-usb-devices.json"` in `/etc/default/chan-android-usb`, then restart the service. Add `--sms-socket /run/asterisk/android-usb-sms.sock` to the same line if messaging is enabled.

The same module and listener serve every phone. `ANDROIDUSB_DEVICE` is set on incoming call channels so the dialplan can route each SIM separately. A call on `phone01` has its own ADB worker, channel and media connection while calls on `phone02` continue independently. If a phone goes offline, its worker waits for that serial to reappear. Leaving out `--devices` retains the original single-USB-device mode.

With multiple phones configured, use `MessageSend(androidusb:phone01:<number>)` for SMS and `MessageSend(androidusb:phone01:lms:<number>)` for LMS. A missing, unknown or disconnected device returns failure without selecting another SIM. Incoming messages and send outcomes carry `MESSAGE_DATA(androidusb_device)`. In this mode `MESSAGE(from)` includes the device name, so an inbound source is `androidusb:phone01:<number>`.

## Verify

On the Echo dialplan, call the phone from a separate line and confirm that the voice returns. To validate both legs independently, route the incoming call to a SIP extension and have both participants speak. During separate calls, hang up first from the carrier side and then from the extension. Confirm each time that the other leg closes and a new call can be received.

[`test_channel.py`](test_channel.py) runs the bridge against a live local Asterisk configured with the Echo dialplan and a simulated Android media endpoint. It checks inbound call creation, answer, bit-exact PCM round-trip, and hangup initiated at each end.

## Carrier SMS, multipart text and LMS

Messaging runs independently of voice calls. Build the Android messaging companion with `sh android-sms/build.sh` from the repository root. The build needs a JDK, Android SDK Platform 36 and build-tools 36.0.0. The debug APK is created in `.build/android-sms/`. Install it on the dedicated handset, open **Android USB SMS**, and grant the requested permissions. LMS reception also needs `READ_SMS` for the downloaded MMS inbox. The Android installer or device policy must allow those permissions. The app uses Android's existing default messaging SIM, so configure that SIM explicitly on dual-SIM phones.

Uncomment `sms_socket` and `sms_context` in `android_usb.conf`. Pass the same SMS socket to the gateway with `--sms-socket /run/asterisk/android-usb-sms.sock`. Python 3.11 or newer is required. The Asterisk module and gateway must each be able to open the other's group-accessible socket. Keep both in a directory owned by the associated service account or group.

An inbound text is sent to extension `s` in `sms_context`. Read the sender from `MESSAGE(from)` and UTF-8 text from `MESSAGE(body)`. `MESSAGE_DATA(androidusb_event)` is `received`, `sent`, or `failed`. `MESSAGE_DATA(androidusb_transport)` is `sms` or `lms`. The `androidusb_id`, `androidusb_parts`, and `androidusb_error` fields identify the event and its result. Events are retained on the phone until Asterisk acknowledges its local queue acceptance. Consumers should de-duplicate by event ID if they persist or act on messages.

To send from a configured route, set `MESSAGE(body)` and run `MessageSend(androidusb:<destination-number>)`. `MESSAGE_SEND_STATUS=SUCCESS` means Android accepted the submission. A later `sent` event means that the modem reported success for every segment. Neither status confirms delivery to the receiving handset. A `failed` event distinguishes an Android dispatch failure from a modem error.

`MessageSend(androidusb:<destination-number>)` uses SMS, including concatenated SMS for longer text. `MessageSend(androidusb:lms:<destination-number>)` uses one text-only MMS request through Android's MMS service and the SIM's configured carrier MMSC. The module reports the Android MMS result separately from initial submission. The installed default messaging app must download incoming MMS into the platform inbox. The companion imports only newly available text-only MMS after it starts monitoring. It skips messages with attachments and forwards only the body and sender. The USB transport accepts up to 4,000 UTF-8 bytes per message. Validate delivery and billing classification with the target carrier and SIM.
