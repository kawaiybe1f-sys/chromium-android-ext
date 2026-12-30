#!/usr/bin/env bash
# 起動済みエミュレーターへAPKを入れて試す（2回目以降はこれだけ）。 emu-test.sh <APK> <ABI> <画面の置き場> [URL]
set -uo pipefail
touch /tmp/upterm-activity 2>/dev/null || true
apk="$1"; abi="${2:-x86_64}"; shots="${3:-shots}"; url="${4:-data:text/html,\<h1\>HELLO\</h1\>}"; p=org.chromium.chrome; mkdir -p "$shots"
export ANDROID_HOME=/opt/android-emu ANDROID_AVD_HOME="$HOME/avd" PATH="$PATH:/opt/android-emu/platform-tools:/opt/android-emu/emulator"
adb shell settings put global verifier_verify_adb_installs 0 >/dev/null 2>&1; adb shell setprop pm.dexopt.install verify >/dev/null 2>&1
adb push "$apk" /data/local/tmp/chrome.apk >/dev/null && adb shell pm install -r -d -g --abi "$abi" /data/local/tmp/chrome.apk 2>&1 | tail -2
adb root >/dev/null 2>&1; adb wait-for-device; adb logcat -c
adb shell "echo '_ --disable-fre --no-first-run' > /data/local/tmp/chrome-command-line"
adb shell am force-stop $p
timeout 60 adb shell am start -W -n $p/com.google.android.apps.chrome.Main -a android.intent.action.VIEW -d "$url" | grep -E 'Status|TotalTime|LaunchState'
ok=0; first=""; for i in 1 2 3 4 5 6; do sleep 10; main=$(adb shell pidof "$p" | tr -d '\r'); n=$(adb shell ps | grep -c "$p"); echo "$((i*10))秒後: 本体pid=${main:-なし} プロセス数=$n"; [[ -z "$first" && -n "$main" ]] && first="$main"; [[ -n "$main" && "$main" == "$first" ]] && ok=$((ok+1)); done
adb shell ps | grep "$p"; adb exec-out screencap -p > "$shots/start.png"
adb logcat -d | grep -iE "FATAL|Fatal signal|Displayed $p" | head -8 | cut -c1-220
(( ok == 6 )) && echo "結果: 60秒動き続けた" || echo "結果: 動き続けなかった"
touch /tmp/upterm-activity 2>/dev/null || true
