# 갤럭시 SIM 착신을 USB로 AI 에이전트에 연결하기

[English](android-usb-setup.md) · [드라이버 설치](../README.ko.md#설치-및-첫-통화)

갤럭시의 기존 SIM 번호로 전화가 오면, USB로 연결한 Linux 호스트의 Asterisk가 착신을 받아 SIP로 전달합니다. 이번 실기기 시험에서는 한국AI통신의 AI 에이전트가 자동으로 응답하고 발신자와 대화했습니다.

```text
다른 전화기 → 갤럭시 SIM → USB-C·ADB → Linux Asterisk
                                    → SIP 터널 → 한국AI통신 AI 에이전트
```

**준비물**은 음성 통화가 되는 SIM, Android 13 이상에서 통화 오디오 리디렉션을 지원하는 휴대폰, USB 데이터 케이블, ADB가 설치된 Linux Asterisk 호스트입니다. 실통화는 **갤럭시 S22(SM-S901N), Android 16·One UI 8.0, Linux ARM64의 Asterisk 22.10.1**에서 확인했습니다. Android 버전이 같아도 통화 오디오 지원은 기종과 펌웨어에 따라 달라집니다.

## 1. 갤럭시에서 USB 디버깅 켜기

1. **설정 → 휴대전화 정보 → 소프트웨어 정보**에서 **빌드번호**를 일곱 번 누릅니다. 요청하면 휴대폰 잠금을 해제합니다.
2. 설정 첫 화면으로 돌아가 **개발자 옵션 → USB 디버깅**을 켭니다.

<img src="images/android-usb/galaxy-build-number.png" alt="갤럭시 S22 소프트웨어 정보의 빌드번호" width="390">
<img src="images/android-usb/galaxy-usb-debugging.png" alt="갤럭시 S22 개발자 옵션의 USB 디버깅이 켜진 화면" width="390">

3. 잠금을 해제한 상태에서 데이터 케이블로 Linux 호스트에 연결합니다. 휴대폰에 **USB 디버깅을 허용하시겠습니까?**가 표시되면 연결한 호스트를 확인한 뒤 허용합니다. 승인 창은 새 호스트를 처음 허용할 때 표시됩니다. [Samsung 개발자 안내](https://developer.samsung.com/mobile/galaxy-sdk-getting-started.html) · [Android ADB 안내](https://developer.android.com/tools/adb)
4. 게이트웨이 서비스가 사용하는 계정과 ADB 서버에서 `adb devices -l`을 실행합니다. 기기 상태가 `device`면 승인된 상태입니다. `unauthorized`면 휴대폰의 승인 창을 확인하세요. 목록이 비어 있으면 케이블의 데이터 지원과 Linux USB 접근 권한을 확인하세요.

## 2. 공개 드라이버로 Asterisk 착신 확인

[드라이버 설치 절차](../README.ko.md#설치-및-첫-통화)에 따라 `chan_android_usb`를 빌드하고 Asterisk에 로드합니다. 기본 Echo 다이얼플랜으로 먼저 시험하면 SIM, USB 제어, Asterisk 양방향 음성을 한 번에 확인할 수 있습니다.

```sh
sudo asterisk -rx 'module show like chan_android_usb'
sudo journalctl -u chan-android-usb -n 30 --no-pager
```

모듈이 `Running`이고 로그에 `ready; waiting for an incoming call`이 나오면 다른 전화기로 SIM 번호에 전화하세요. 자기 목소리가 돌아오는지 확인한 뒤 끊고, `sudo asterisk -rx 'core show channels count'`로 채널이 정리됐는지 확인합니다. 자체 PBX에서 받으려면 [SIP 내선 연결 예제](../README.ko.md#sip-내선으로-연결)를 사용하세요.

## 3. 한국AI통신 모바일 게이트웨이 등록

아래 화면은 **Android USB를 포함한 모바일 게이트웨이 시험 빌드**에서 캡처했습니다. 공개 `chan_android_usb` 드라이버는 2단계의 자체 Asterisk 설치에 사용할 수 있습니다. 한국AI통신 연동에는 Android USB를 지원하는 모바일 게이트웨이 빌드와 콘솔의 모바일 게이트웨이 등록 권한이 필요합니다.

1. [한국AI통신 콘솔](https://platform.koreaaitel.com/)에서 사용할 조직을 선택하고 **실험실 → 모바일 게이트웨이 → 게이트웨이 등록**으로 이동합니다.
2. 발급한 등록 토큰을 로컬 게이트웨이의 **ClawOps 연결** 단계에 입력합니다.
3. **휴대폰 연결 → Android USB**를 선택하고 목록에서 연결한 휴대폰을 지정합니다.
4. **번호 검증**에 표시된 안내대로 연결된 SIM에서 인증 문자를 보냅니다. **번호 검증 완료**가 표시되면 **서비스 시작**을 누르고 게이트웨이가 동작 중인지 확인합니다.

![모바일 게이트웨이에서 Android USB를 선택하고 갤럭시가 사용 중인 화면](images/android-usb/gateway-usb.jpg)

![SIM 번호를 제외한 번호 검증 완료 화면](images/android-usb/gateway-sim-verified.jpg)

## 4. SIM 번호를 AI 에이전트에 연결

1. 같은 조직의 **전화번호 → 내 번호**에서 등록한 SIM 번호를 엽니다.
2. **수신 통화 → 받는 방식 → AI 에이전트**를 선택합니다.
3. 전화를 받을 에이전트를 고르고 **저장**합니다. 새로고침한 뒤 선택값이 저장됐는지 확인합니다.

![수신 통화에서 AI 에이전트와 대상 에이전트를 선택한 화면](images/android-usb/kat-inbound-agent.jpg)

## 5. 다른 전화기로 실통화 확인

갤럭시를 USB에 연결해 둔 채 다른 전화기로 SIM 번호에 전화를 겁니다. 갤럭시 화면에서 직접 받지 않고 AI 첫인사가 발신 전화기에 들리는지 확인합니다. 짧은 시험 문장을 말하고 에이전트에 그대로 되물어 양방향으로 음성이 전달되는지 확인합니다. 통화가 끝나면 콘솔 상태가 **완료**이고 로컬 Asterisk에 해당 통화 채널이 남아 있지 않은지 확인합니다.

실기기 시험에서는 발신자가 “시험 문구는 초록 사과입니다”라고 말했고, AI는 “말씀하신 과일은 초록 사과입니다”라고 응답했습니다. 발신 전화기에서 답변이 들렸고, 49초 통화 종료 후 게이트웨이의 활성 통화와 채널이 0으로 돌아왔습니다.

![실제 시험 통화에서 발신자의 초록 사과 문구와 AI 응답이 표시된 전사](images/android-usb/kat-test-transcript.jpg)
