#!/usr/bin/env bash
# 仮想のスマホを起動してAPKを入れ、ext_emu.py で拡張機能の動きを確かめる。 ext-emu.sh <APK> <システムイメージ> <ABI> <結果の置き場> [試す項目...]
set -uo pipefail
apk="$1" img="$2" abi="$3" out="$4"; shift 4; p=org.chromium.chrome; mkdir -p "$out"
sudo apt-get install -y -q libpulse0 > /dev/null || { sudo apt-get update -q > /dev/null; sudo apt-get install -y -q libpulse0 > /dev/null; }
python3 -m venv ~/venv && ~/venv/bin/pip install -q websocket-client || exit 1
export ANDROID_AVD_HOME="$HOME/avd" PATH="$PATH:$ANDROID_HOME/platform-tools:$ANDROID_HOME/emulator:$ANDROID_HOME/cmdline-tools/latest/bin"
mkdir -p "$ANDROID_AVD_HOME"; sudo chmod 666 /dev/kvm
sdkmanager --install emulator platform-tools "$img" < /dev/null 2>&1 | tr '\r' '\n' | grep -v '%' | tail -3      # 使用許諾は、ランナーに最初から入っている物だけを使う
echo no | avdmanager create avd -n t -k "$img" -d pixel_2 --force > /dev/null || exit 1
printf 'disk.dataPartition.size=6G\nhw.ramSize=4096\nhw.cpu.ncore=4\nhw.keyboard=yes\n' >> "$ANDROID_AVD_HOME/t.avd/config.ini"
emulator -avd t -no-window -no-audio -no-boot-anim -gpu swiftshader_indirect -no-snapshot > emu.log 2>&1 &
timeout 420 adb wait-for-device shell 'while [ -z "$(getprop sys.boot_completed)" ]; do sleep 2; done' || { tail -20 emu.log; exit 1; }
echo "Android $(adb shell getprop ro.build.version.release)、画面: $(adb shell wm size)"
case " $* " in *" codecs "*|*" vdiag "*|"  ")      # H.264とAACの、短い試験の動画をその場で作る
  sudo apt-get install -y -q ffmpeg > /dev/null 2>&1; export MP4="$HOME/real.mp4"
  ffmpeg -v error -y -f lavfi -i testsrc=size=640x360:rate=30 -f lavfi -i sine=frequency=440 -t 10 -c:v libx264 -profile:v high -level 3.1 -pix_fmt yuv420p -g 30 -c:a aac -ac 2 -movflags +frag_keyframe+empty_moov+default_base_moof "$MP4"; ls -l "$MP4"
  [[ " $* " != *" vdiag "* ]] || ffmpeg -v error -y -i "$MP4" -c:v libx264 -profile:v baseline -bf 0 -refs 1 -pix_fmt yuv420p -g 30 -c:a copy -movflags +frag_keyframe+empty_moov+default_base_moof "${MP4%.mp4}.base.mp4"
  [[ " $* " != *" vdiag "* ]] || ffmpeg -v error -y -i "$MP4" -c:v libvpx-vp9 -deadline realtime -cpu-used 8 -b:v 300k -c:a libopus "${MP4%.mp4}.webm";;
esac
case " $* " in *" dolby "*|*" checkfile "*)      # 試験のページを作る。作れない物（AC-4と本物のDolby Vision）は、Chromiumのソースにある見本を使う
  sudo apt-get install -y -q ffmpeg > /dev/null 2>&1; export CHECK="$HOME/codec-check.html" SAMPLES="$HOME/samples"; mkdir -p "$SAMPLES" "$HOME/chromium-data"; here="$(cd "$(dirname "$0")/.." && pwd)"
  get() { curl -fsSL --retry 3 "https://raw.githubusercontent.com/chromium/chromium/162.0.8222.0/media/test/data/$1" -o "$2/$1" && ls -l "$2/$1"; }
  get ac4-only-channel-based-coding-frag.mp4 "$HOME/chromium-data"; get glass-blowing2-dolby-vision-profile-8-1-frag.mp4 "$SAMPLES"; get glass-blowing2-dolby-vision-profile-5-frag.mp4 "$SAMPLES"; get noise-xhe-aac.mp4 "$SAMPLES"
  python3 -I "$here/tests/codec-check/make.py" "$CHECK" "$HOME/chromium-data";;
esac
case " $* " in *" devtools "*|"  ") sudo apt-get install -y -q tesseract-ocr > /dev/null 2>&1;; esac      # 画面の写真から、メニューの文字を読む
export NEW_APK="$apk" ABI="$abi" FROM_APK="${FROM_APK:-}"      # FROM_APKがあれば先に入れ、upgradeの試験で$apkを上書きする
adb install --abi "$abi" "${FROM_APK:-$apk}" 2>&1 | tail -1; adb root > /dev/null; adb wait-for-device
adb shell pm grant $p android.permission.POST_NOTIFICATIONS 2> /dev/null; adb shell settings put global hide_error_dialogs 1; adb logcat -G 16M; adb logcat -c
adb shell "echo '_ --disable-fre --no-first-run --remote-allow-origins=*' > /data/local/tmp/chrome-command-line"
adb logcat > "$out/logcat.txt" & log=$!
timeout 2400 ~/venv/bin/python -I "$(dirname "$0")/ext_emu.py" "$out" "$@"; code=$?
kill $log; gzip -f "$out/logcat.txt"; exit $code
