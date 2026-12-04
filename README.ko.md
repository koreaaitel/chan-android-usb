# chan_android_usb

[English](README.md) · **한국어**

`chan_android_usb`는 USB로 연결한 Android 휴대폰을 Asterisk의 통화 회선으로 사용하는 채널 드라이버입니다. 휴대폰에 전화가 오면 Asterisk 다이얼플랜에 `AndroidUSB/…` 채널이 생성됩니다. SIP 내선을 울리고, 전화를 받고, 양방향 음성을 전달하고, 양쪽에서 통화를 끊을 수 있습니다. 옵션을 켜면 휴대폰 SIM으로 발신할 수도 있습니다. 휴대폰 한 대당 통화 한 건을 처리합니다.

Linux 게이트웨이는 Android USB 디버깅(ADB)으로 휴대폰에 연결하고, 휴대폰에서 통화 오디오 헬퍼를 실행합니다. 빌드 스크립트가 고정된 버전의 헬퍼 소스를 가져옵니다. 설치 후 드라이버와 게이트웨이는 Asterisk 호스트에서 실행됩니다.

[USB 디버깅과 AI 착신 실통화 가이드 · 실제 화면 포함](docs/android-usb-setup.ko.md)

## 요구 사항

- systemd를 사용하는 Linux, Asterisk, Python 3.11 이상, 시스템 경로에 등록된 ADB가 필요합니다. 기본 서비스는 `asterisk` 사용자와 그룹을 사용하고, `/run/asterisk`에 채널 소켓을 둡니다. Linux 배포판의 Android udev 규칙을 적용해 이 계정이 USB 기기에 접근할 수 있도록 설정하세요.
- 빌드에는 설치된 Asterisk와 버전 및 빌드 옵션이 일치하는 소스 트리, Asterisk 빌드 의존성, Git, patch, JDK 17 이상, Android SDK 플랫폼과 빌드 도구가 필요합니다. `JAVA_HOME`과 `ANDROID_HOME`을 설정하세요.
- 통화 오디오 리디렉션을 지원하는 Android 13 이상 휴대폰과 SIM, USB 데이터 케이블이 필요합니다. 오디오 지원 여부는 기종과 OS 빌드에 따라 다릅니다.

## 설치 및 첫 통화

Asterisk 호스트에서 저장소를 내려받아 빌드하고 설치합니다. 소스, 모듈, 설정 디렉터리 경로는 서버 환경에 맞게 바꾸세요.

```sh
git clone https://github.com/koreaaitel/chan-android-usb.git
cd chan-android-usb
sh install.sh build /path/to/configured-asterisk-source
sudo sh install.sh install /usr/lib/asterisk/modules /etc/asterisk
```

설치 스크립트는 모듈, 게이트웨이, 휴대폰용 오디오 헬퍼, systemd 서비스를 배치합니다. 샘플 설정은 같은 이름의 파일이 없을 때 추가합니다.

1. Asterisk의 `extensions.conf`에 `#include "extensions_android_usb.conf"`를 추가합니다. 예제 다이얼플랜은 전화에 자동 응답한 뒤 발신자의 음성을 그대로 돌려줍니다. 테스트 전용 회선에서 사용하세요. 모듈 자동 로드를 끈 환경에서는 재시작 후에도 모듈이 로드되도록 `modules.conf`의 `[modules]`에 `load => chan_android_usb.so`를 추가합니다.
2. 다이얼플랜을 다시 읽고 모듈과 게이트웨이를 시작합니다.

   ```sh
   sudo asterisk -rx 'dialplan reload'
   sudo asterisk -rx 'module load chan_android_usb.so'
   sudo systemctl daemon-reload
   sudo systemctl enable --now chan-android-usb
   ```

3. 휴대폰 잠금을 풀고 USB 디버깅을 켠 뒤 USB 케이블로 연결합니다. 휴대폰에 표시되는 호스트 사용 승인 창을 확인하고 허용하세요. `sudo journalctl -u chan-android-usb -n 30`에 **ready; waiting for an incoming call**이 표시되면 다른 전화기로 연결한 휴대폰에 전화를 걸어 자신의 목소리가 돌아오는지 확인합니다.

## SIP 내선으로 연결

`extensions_android_usb.conf`의 Echo 예제를 아래처럼 바꾸면 PJSIP 내선 `1001`이 울리고, 내선에서 수화하면 휴대폰 회선에도 응답합니다. `1001`은 서버에 등록된 내선으로 바꾸세요.

```ini
[from-android-usb]
exten => s,1,Dial(PJSIP/1001,30)
 same => n,Hangup()
```

`sudo asterisk -rx 'dialplan reload'`를 실행한 뒤 양쪽에서 말소리가 들리는지 확인합니다. 별도의 통화에서 각각 휴대폰 회선과 SIP 내선 쪽을 먼저 끊어 반대쪽도 종료되는지 확인하세요.

USB 승인 창이 뜨지 않으면 서비스 계정으로 ADB 상태를 확인합니다.

```sh
sudo -u asterisk env HOME=/var/lib/chan-android-usb adb devices -l
```

다른 계정에서 띄운 ADB 서버가 USB 기기를 사용 중이라면 서비스 계정에서 기기를 관리할 수 있도록 기존 ADB 서버를 종료해야 할 수 있습니다.

## 휴대폰 SIM으로 발신

`android_usb.conf`에서 아래 옵션을 켭니다.

```ini
outbound_socket=/run/asterisk/android-usb-outbound.sock
```

`/etc/default/chan-android-usb`의 `ANDROIDUSB_OPTIONS`에 `--outbound-socket /run/asterisk/android-usb-outbound.sock`을 추가합니다. 진행 중인 통화가 없을 때 모듈을 언로드한 후 다시 로드하고 게이트웨이를 재시작합니다. 발신을 허용한 다이얼플랜에서 휴대폰 한 대는 `Dial(AndroidUSB/<번호>,35)`, 기기 이름을 정한 경우는 `Dial(AndroidUSB/phone01/<번호>,35)`로 연결합니다. 상대가 받고 음성 경로가 준비되면 PBX에서 통화를 연결합니다. [Asterisk CLI 예제](asterisk/README.md#outbound-calls)

## 수신 발신번호 표시

`sh android-sms/build.sh`로 Android 보조 앱을 빌드한 뒤 출력된 APK를 휴대폰에 설치합니다. 앱을 열고 **Allow incoming caller ID for the USB gateway**를 눌러 전화 및 통화 기록 권한을 허용합니다. Android 설치 관리자가 통화 기록 권한을 허용해야 합니다. 발신번호 사용에 SMS 권한은 필요하지 않습니다.

`/etc/default/chan-android-usb`의 `ANDROIDUSB_OPTIONS`에 `--caller-id`를 추가하고 게이트웨이를 재시작하세요. 수신 다이얼플랜의 첫 단계부터 `${CALLERID(num)}`으로 번호를 읽을 수 있습니다. 활성 모뎀 한 개를 사용하는 휴대폰에서 번호가 공개된 수신 통화를 지원합니다. 번호가 숨겨졌거나 확인할 수 없는 통화도 기존과 같이 연결되며 발신번호는 비워 둡니다.

## 여러 휴대폰과 SMS/LMS

[기기 설정 예제](asterisk/devices.json.sample)를 `/etc/asterisk/android-usb-devices.json`으로 복사하고 예제 시리얼을 ADB에 표시된 승인된 USB 시리얼로 바꿉니다. `/etc/default/chan-android-usb`에 아래 줄을 추가한 뒤 `sudo systemctl restart chan-android-usb`를 실행하세요. 다이얼플랜에서는 `${ANDROIDUSB_DEVICE}`로 어느 휴대폰에 전화가 왔는지 구분할 수 있습니다.

```sh
ANDROIDUSB_OPTIONS="--devices /etc/asterisk/android-usb-devices.json"
```

SMS와 텍스트 전용 MMS(LMS)를 쓰려면 Android 메시지 앱을 추가로 설치하고 설정해야 합니다. 설정 후 `MESSAGE(body)`에 본문을 넣고 SMS는 `MessageSend(androidusb:phone01:<번호>)`, LMS는 `MessageSend(androidusb:phone01:lms:<번호>)`로 보냅니다. [기기 매핑과 메시지 상세 설정(영문)](asterisk/README.md)

## 검증 범위

Linux ARM64의 Asterisk 22.11.0과 Android 16 에뮬레이터 두 대에서 수신, 양방향 PCM, 기기별 통화 종료와 재연결, SMS/LMS 라우팅을 검증했습니다. LMS는 로컬 MMSC로 시험했습니다. 갤럭시 S22(SM-S901N, Android 16)와 실제 SIM으로 Asterisk 자동 발신, 상대방 음성 수신, Asterisk의 한국어 합성 음성이 상대편에 도착하는 것, 통화 종료를 확인했습니다. 삼성 통화 오디오 경로를 사용하는 동안에는 휴대폰 마이크가 켜져 있습니다. 다른 기종, USB 허브, 통신사 문자 도착과 LMS 과금은 추가 검증이 필요합니다.

## 라이선스

KoreaAITel 소스는 [MIT 라이선스](LICENSE)로 공개합니다. 네이티브 채널 드라이버 소스는 Asterisk와 링크하는 빌드를 위해 [GPL-2.0-only](LICENSES/GPL-2.0-only.txt)도 선택할 수 있습니다. [외부 소프트웨어 고지](THIRD_PARTY_NOTICES.md)
