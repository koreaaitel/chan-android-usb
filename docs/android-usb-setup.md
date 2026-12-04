# Connect a Galaxy SIM to an AI agent over USB

[한국어](android-usb-setup.ko.md) · [Driver installation](../README.md#install)

An incoming call to the Galaxy's SIM reaches Asterisk on a Linux host through a USB data cable. Asterisk can route the call to a SIP extension or trunk. In the live test shown here, the KoreaAITel AI agent answered automatically and spoke with the caller.

```text
Caller → Galaxy SIM → USB-C / ADB → Linux Asterisk
                                  → SIP tunnel → KoreaAITel AI agent
```

Use a voice-enabled SIM, a USB data cable, a Linux Asterisk host with ADB, and a phone running Android 13 or later with call audio redirection support. The live test used a **Galaxy S22 (SM-S901N), Android 16 / One UI 8.0, and Asterisk 22.10.1 on Linux ARM64**. Call audio support depends on the phone and firmware. Screenshots show the Korean interface.

## 1. Enable USB debugging on the Galaxy

1. Open **Settings → About phone → Software information** and tap **Build number** seven times. Unlock the phone if prompted.
2. Return to Settings and turn on **Developer options → USB debugging**.

<img src="images/android-usb/galaxy-build-number.png" alt="Build number in Galaxy S22 Software information" width="390">
<img src="images/android-usb/galaxy-usb-debugging.png" alt="USB debugging enabled in Galaxy S22 Developer options" width="390">

3. Connect the unlocked phone to the Linux host using the data cable. On the first connection to a new host, verify the host and approve **Allow USB debugging?** on the phone. [Samsung developer guide](https://developer.samsung.com/mobile/galaxy-sdk-getting-started.html) · [Android ADB documentation](https://developer.android.com/tools/adb)
4. Run `adb devices -l` with the account and ADB server used by the gateway. The phone should show as `device`. For `unauthorized`, check the phone for the approval prompt. If the list is empty, check the cable and Linux USB permissions.

## 2. Check incoming calls with the public Asterisk driver

Follow the [installation instructions](../README.md#install) to build and load `chan_android_usb`. The supplied Echo dialplan checks the SIM, USB call control, and both directions of call audio.

```sh
sudo asterisk -rx 'module show like chan_android_usb'
sudo journalctl -u chan-android-usb -n 30 --no-pager
```

When the module is `Running` and the gateway reports `ready; waiting for an incoming call`, dial the SIM from a separate phone and listen for your voice to echo back. Hang up and use `sudo asterisk -rx 'core show channels count'` to check that the call channels cleared. For a standalone PBX, use the [SIP extension example](../README.md#install).

## 3. Enroll the KoreaAITel mobile gateway

These screens are from a **mobile gateway test build with Android USB support**. The public driver supports the standalone Asterisk installation above. The KoreaAITel flow requires a mobile gateway build that includes Android USB and permission to enroll gateways in the console.

1. Select your organization in the [KoreaAITel console](https://platform.koreaaitel.com/) and open **Labs → Mobile Gateway → Register gateway**.
2. Enter the registration token in the local gateway's **ClawOps connection** step.
3. Under **Phone connection**, select **Android USB** and choose the connected phone.
4. Follow the **Number verification** instructions and send the verification text from the connected SIM. After verification succeeds, select **Start service** and verify the gateway is running.

![Android USB selected with the Galaxy in use](images/android-usb/gateway-usb.jpg)

![SIM verification complete with the number cropped out](images/android-usb/gateway-sim-verified.jpg)

## 4. Route the SIM number to the AI agent

1. In the same console organization, open **Phone numbers → My numbers** and select the enrolled SIM number.
2. Under **Incoming calls**, choose **AI agent** and select the agent that should answer.
3. Save, refresh the page, and check that the selected agent persists.

![A managed AI agent selected as the incoming route](images/android-usb/kat-inbound-agent.jpg)

## 5. Verify with a live call

Leave the Galaxy plugged in and call its SIM number from another phone. Let the AI answer and listen for its greeting on the calling phone. Say a short test phrase and ask the agent to repeat it. When the call ends, verify that the console marks it **Completed** and that its channels have cleared in local Asterisk.

In the live test, the caller said that the test phrase was “green apple” and heard the AI repeat the fruit. The console recorded a completed 49-second call and the gateway returned to zero active calls and channels.

![Live transcript showing the caller's green-apple phrase and the AI response](images/android-usb/kat-test-transcript.jpg)
