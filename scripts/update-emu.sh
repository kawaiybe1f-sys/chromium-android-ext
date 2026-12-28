#!/usr/bin/env bash
# 前の版の上に新しい版が上書きで入り、アプリのデータの置き場が残るかを、Android 11の仮想のスマホで見る。 update-emu.sh <前のAPK> <新しいAPK>
# Android 11のx86_64の仮想のスマホには、64ビットのARMのAPKも入る（起動はできない）。
set -euo pipefail
old="$1" new="$2" p=org.chromium.chrome; img="system-images;android-30;google_apis;x86_64"
export ANDROID_AVD_HOME="$HOME/avd" PATH="$PATH:$ANDROID_HOME/platform-tools:$ANDROID_HOME/emulator:$ANDROID_HOME/cmdline-tools/latest/bin"
b=$(ls -d "$ANDROID_HOME"/build-tools/* | sort -V | tail -1)
for f in "$old" "$new"; do echo "$(basename "$f") $(stat -c %s "$f")バイト $("$b/aapt2" dump badging "$f" | grep -oE "versionCode='[0-9]+'") 証明書 $("$b/apksigner" verify --print-certs "$f" | grep -oE 'SHA-256 digest: [0-9a-f]+' | head -1 | cut -d' ' -f3)"; done
sudo apt-get install -y -q libpulse0 > /dev/null 2>&1 || { sudo apt-get update -q > /dev/null; sudo apt-get install -y -q libpulse0 > /dev/null; }
mkdir -p "$ANDROID_AVD_HOME"; sudo chmod 666 /dev/kvm
sdkmanager --install emulator platform-tools "$img" < /dev/null 2>&1 | tr '\r' '\n' | grep -v '%' | tail -3 || true
echo no | avdmanager create avd -n t -k "$img" --force > /dev/null; printf 'disk.dataPartition.size=6G\nhw.ramSize=4096\nhw.cpu.ncore=4\n' >> "$ANDROID_AVD_HOME/t.avd/config.ini"
emulator -avd t -no-window -no-audio -no-boot-anim -gpu swiftshader_indirect -no-snapshot -camera-back none -camera-front none > emu.log 2>&1 &
up=; for _ in $(seq 90); do [[ "$(timeout 10 adb shell getprop sys.boot_completed 2> /dev/null | tr -d '\r')" == 1 ]] && { up=1; break; }; sleep 3; done; [[ "$up" ]] || { tail -40 emu.log; exit 1; }
for _ in $(seq 20); do timeout 20 adb shell pm path android 2> /dev/null | grep -q package: && break; sleep 3; done; sleep 5; echo "起動した（${SECONDS}秒）"
adb root > /dev/null; sleep 3; adb wait-for-device
info() { adb shell dumpsys package $p | grep -E "versionCode=|firstInstallTime|lastUpdateTime" | tr -s ' ' | tr -d '\r' | tr '\n' ' '; echo; }
adb install --abi arm64-v8a "$old" | tail -1; info; u=$(adb shell stat -c %u /data/data/$p | tr -d '\r')
adb shell "echo keep > /data/data/$p/mark && chown $u:$u /data/data/$p/mark"
adb install -r --abi arm64-v8a "$new" | tail -1; info
[[ "$(adb shell cat /data/data/$p/mark | tr -d '\r')" == keep ]] && echo "合格 データが残っている"
adb pull "$(adb shell pm path $p | tr -d '\r' | sed 's/^package://;1q')" got.apk > /dev/null; cmp got.apk "$new" && echo "合格 入っているのは新しい版"
