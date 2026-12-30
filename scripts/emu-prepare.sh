#!/usr/bin/env bash
# 7.1エミュレーターを別の場所(/opt/android-emu)へ入れ、1回だけ起動して保つ。
set -uo pipefail
img="${1:-system-images;android-25;google_apis;x86_64}"
export ANDROID_HOME=/opt/android-emu ANDROID_SDK_ROOT=/opt/android-emu ANDROID_AVD_HOME="$HOME/avd"
sudo mkdir -p /opt/android-emu; sudo chown "$(id -u):$(id -g)" /opt/android-emu
ls -l /dev/kvm || { echo "/dev/kvmがない"; exit 1; }
free=$(df -BG --output=avail / | tail -1 | tr -dc 0-9); echo "空き ${free}GB"; (( free >= 15 )) || echo "警告: 空きが15GB未満"
sudo apt-get update -q >/dev/null 2>&1; sudo apt-get install -y -q libpulse0 unzip >/dev/null 2>&1 || true
if [[ ! -x /opt/android-emu/cmdline-tools/latest/bin/sdkmanager ]]; then
  curl -sL https://dl.google.com/android/repository/commandlinetools-linux-11076708_latest.zip -o /tmp/cmdtools.zip
  mkdir -p /opt/android-emu/cmdline-tools; unzip -q /tmp/cmdtools.zip -d /opt/android-emu/cmdline-tools
  mv /opt/android-emu/cmdline-tools/cmdline-tools /opt/android-emu/cmdline-tools/latest
fi
export PATH="$PATH:$ANDROID_HOME/platform-tools:$ANDROID_HOME/emulator:$ANDROID_HOME/cmdline-tools/latest/bin"
command -v java >/dev/null || { echo "Javaがない（stage.sh cleanで消えた可能性）。入れ直す"; sudo apt-get install -y -q openjdk-17-jre-headless >/dev/null 2>&1 || true; }
java -version 2>&1 | head -1
yes | sdkmanager --licenses >/dev/null 2>&1 || true
sdkmanager --install emulator platform-tools "$img" </dev/null 2>&1 | tr '\r' '\n' | grep -v '%' | tail -3
mkdir -p "$ANDROID_AVD_HOME"; sudo chmod 666 /dev/kvm
echo no | avdmanager create avd -n t -k "$img" --force >/dev/null || exit 1
printf 'disk.dataPartition.size=6G\nhw.ramSize=2048\nhw.cpu.ncore=1\n' >> "$ANDROID_AVD_HOME/t.avd/config.ini"
nohup emulator -avd t -no-window -no-audio -no-boot-anim -gpu swiftshader_indirect -no-snapshot -cores 1 -memory 2048 > "$HOME/emu.log" 2>&1 &
echo $! > /tmp/emu.pid
timeout 900 adb wait-for-device shell 'while [ -z "$(getprop sys.boot_completed)" ]; do sleep 2; done' || { tail -20 "$HOME/emu.log"; exit 1; }
echo "Android $(adb shell getprop ro.build.version.release) 起動済み pid=$(cat /tmp/emu.pid)"
