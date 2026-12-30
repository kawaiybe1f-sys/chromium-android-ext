#!/usr/bin/env bash
# 仮想のスマホでAPKを入れて起動し、動いているかを調べる。 emu-start.sh <APK> <システムイメージ> <ABI> <画面の置き場>
# 仮想のスマホはx86で、ARMの命令はAndroidが付属の仕組みで変換する。変換で落ちても、実機で落ちるとは限らない。
set -uo pipefail
apk="$1" img="$2" abi="$3" shots="$4"; p=org.chromium.chrome; mkdir -p "$shots"
sudo apt-get update -q > /dev/null 2>&1; sudo apt-get install -y -q libpulse0 > /dev/null 2>&1 || echo 'libpulse0を入れられなかった（音なしで続ける）'
export ANDROID_AVD_HOME="$HOME/avd" PATH="$PATH:$ANDROID_HOME/platform-tools:$ANDROID_HOME/emulator:$ANDROID_HOME/cmdline-tools/latest/bin"
mkdir -p "$ANDROID_AVD_HOME"; sudo chmod 666 /dev/kvm
sdkmanager --install emulator platform-tools "$img" < /dev/null 2>&1 | tr '\r' '\n' | grep -v '%' | tail -3      # 使用許諾は、ランナーに最初から入っている物だけを使う
echo no | avdmanager create avd -n t -k "$img" --force > /dev/null || exit 1
printf 'disk.dataPartition.size=6G\nhw.ramSize=2048\nhw.cpu.ncore=1\n' >> "$ANDROID_AVD_HOME/t.avd/config.ini"
emulator -avd t -no-window -no-audio -no-boot-anim -gpu swiftshader_indirect -no-snapshot -cores 1 -memory 2048 > emu.log 2>&1 &
timeout 900 adb wait-for-device shell 'while [ -z "$(getprop sys.boot_completed)" ]; do sleep 2; done' || { tail -20 emu.log; exit 1; }
echo "Android $(adb shell getprop ro.build.version.release)、対応: $(adb shell getprop ro.product.cpu.abilist)"
echo "APKを入れる: $(du -h "$apk" | cut -f1)"
echo 設定; timeout 60 adb shell settings put global verifier_verify_adb_installs 0; echo "設定1: $?"; timeout 60 adb shell setprop pm.dexopt.install verify; echo "設定2: $?"
echo 空き; timeout 60 adb shell df /data; echo "空き: $?"
timeout 120 adb push "$apk" /data/local/tmp/chrome.apk & pushpid=$!
for i in $(seq 1 12); do sleep 10; adb shell ls -l /data/local/tmp/chrome.apk 2>/dev/null; kill -0 $pushpid 2>/dev/null || break; done
wait $pushpid; echo "送った: $?"
timeout 1800 adb shell pm install -r -d -g --abi "$abi" /data/local/tmp/chrome.apk 2>&1 | tail -3; echo "入れた: $?"; adb root > /dev/null; adb wait-for-device; adb logcat -c
adb shell "echo '_ --disable-fre --no-first-run' > /data/local/tmp/chrome-command-line"
timeout 60 adb shell am start -W -n $p/com.google.android.apps.chrome.Main -a android.intent.action.VIEW -d "data:text/html,\<h1\>HELLO\</h1\>" | grep -E 'Status|TotalTime|LaunchState'
# 7.1のtoolbox版psは -A を受け付けない。本体はpidof、子プロセスは引数なしpsで数える
ok=0; first=""; for i in 1 2 3 4 5 6; do sleep 10; main=$(adb shell pidof "$p" | tr -d '\r'); n=$(adb shell ps | grep -c "$p"); echo "$((i*10))秒後: 本体pid=${main:-なし} プロセス数=$n"; [[ -z "$first" && -n "$main" ]] && first="$main"; [[ -n "$main" && "$main" == "$first" ]] && ok=$((ok+1)); done; echo "最初の本体pid: ${first:-なし}"
adb shell ps | grep "$p" 
adb exec-out screencap -p > "$shots/start.png"
adb logcat -d | grep -iE "FATAL|Fatal signal|UnsatisfiedLink|$p.*died|dlopen failed|Displayed $p" | head -8 | cut -c1-220
adb shell 'ls -t /data/tombstones/tombstone_?? 2>/dev/null | head -1 | xargs -r grep -m1 -A14 -E "backtrace:"' | cut -c1-160
(( ok == 6 )) && echo "結果: 60秒動き続けた" || echo "結果: 動き続けなかった"
