#!/usr/bin/env bash
# 仮想のスマホで、鍵の切り替えの前後に、どのAPKが上書きで入るかを確かめる。 sign-emu.sh <システムイメージ> <sign-test.shの作業先>
set -uo pipefail
img="$1" o="$2"; n=0
sudo apt-get install -y -q libpulse0 > /dev/null || { sudo apt-get update -q > /dev/null; sudo apt-get install -y -q libpulse0 > /dev/null; }
export ANDROID_AVD_HOME="$HOME/avd" PATH="$PATH:$ANDROID_HOME/platform-tools:$ANDROID_HOME/emulator:$ANDROID_HOME/cmdline-tools/latest/bin"
mkdir -p "$ANDROID_AVD_HOME"; sudo chmod 666 /dev/kvm
sdkmanager --install emulator platform-tools "$img" < /dev/null 2>&1 | tr '\r' '\n' | grep -v '%' | tail -3      # 使用許諾は、ランナーに最初から入っている物だけを使う
echo no | avdmanager create avd -n t -k "$img" --force > /dev/null || exit 1
printf 'disk.dataPartition.size=6G\nhw.ramSize=4096\nhw.cpu.ncore=4\n' >> "$ANDROID_AVD_HOME/t.avd/config.ini"
emulator -avd t -no-window -no-audio -no-boot-anim -gpu swiftshader_indirect -no-snapshot -camera-back none -camera-front none > emu.log 2>&1 &
up=; for i in $(seq 90); do [[ "$(timeout 10 adb shell getprop sys.boot_completed 2> /dev/null | tr -d '\r')" == 1 ]] && { up=1; break; }; (( i % 15 )) || echo "起動を待つ $i: $(timeout 10 adb devices | sed -n 2p) $(timeout 10 adb shell getprop init.svc.bootanim 2>&1 | head -1)"; sleep 5; done
[[ "$up" ]] || { tail -40 emu.log; echo "起動しない"; exit 1; }
for i in $(seq 20); do timeout 20 adb shell pm path android 2> /dev/null | grep -q package: && break; sleep 3; done; sleep 5; echo "起動した（${SECONDS}秒）"
api=$(adb shell getprop ro.build.version.sdk | tr -d '\r'); echo "Android $(adb shell getprop ro.build.version.release)（API $api）"
put() { # put <入るはず|断るはず> <説明> <APK> [adbの追加の引数]
  local want="$1" what="$2" f="$3" r; shift 3; r=$(timeout 240 adb install -r "$@" "$f" 2>&1 | grep -v "^Performing" | tr -d '\r' | tr '\n' ' ' | sed -E 's/^.*(Failure|Success)/\1/' | cut -c1-260)
  if [[ "$r" == *Success* ]]; then got=入るはず; else got=断るはず; [[ "$r" == *UPDATE_INCOMPATIBLE* || "$want" == 入るはず ]] || got="別の理由の失敗"; fi
  if [[ "$got" == "$want" ]]; then echo "合格 $what → $r"; else echo "不合格 $what → $r"; n=$((n+1)); fi; }
given() { local g; g=$(adb shell dumpsys package t.b | grep -m1 -oE "t.a.P: granted=[a-z]+" | tr -d "\r"); echo "${g:-なし}"; }
mark() { adb shell "run-as $1 sh -c 'echo keep > /data/data/$1/mark'"; }
kept() { [[ "$(adb shell "run-as $1 cat /data/data/$1/mark" 2>&1 | tr -d '\r')" == keep ]] && echo "合格 データが残っている" || { echo "不合格 データが残っていない"; n=$((n+1)); }; }
if [[ ! -f "$o/a28.apk" ]]; then echo "小さなAPKの試験は省く"
elif (( api < 28 )); then
  put 入るはず "専用の鍵だけの版を初めて入れる" "$o/a25-fresh.apk"; mark t.a25
  put 断るはず "他人が公開の鍵で作った版" "$o/a25-debug.apk"
  put 入るはず "専用の鍵の版で更新" "$o/a25-fresh.apk"; kept t.a25
  adb uninstall t.a25; put 入るはず "公開の鍵の版" "$o/a25-debug.apk"; put 断るはず "公開の鍵の版の上に、専用の鍵だけの版" "$o/a25-fresh.apk"
else
  echo "== 今の状態（公開の鍵）"
  put 入るはず "公開の鍵の版" "$o/a28-debug.apk"; mark t.a
  put 断るはず "専用の鍵だけの版で上書き（引き継ぎなし）" "$o/a28-fresh.apk"
  echo "== 引き継ぎで切り替える"
  put 入るはず "引き継ぎ付きの版で上書き" "$o/a28-carry.apk"; kept t.a
  put 断るはず "他人が公開の鍵で作った版" "$o/a28-debug.apk"
  put 断るはず "他人が公開の鍵から自分の鍵へ引き継いだ版" "$o/a28-evil.apk"
  adb install -r "$o/b-debug.apk" | tail -1; echo "引き継ぎ付きの版の間、公開の鍵の別アプリへの権限: $(given)"
  echo "== 続けて、引き継ぎなしの版を入れる"
  put 入るはず "引き継ぎなしの専用の鍵の版で更新" "$o/a28-fresh.apk"; kept t.a
  g=$(given); [[ "$g" != *true* ]] && echo "合格 公開の鍵の別アプリに渡っていた権限が、取り上げられる: $g" || { echo "不合格 権限が渡ったまま"; n=$((n+1)); }
  adb uninstall t.b; adb install -r "$o/b-debug.apk" | tail -1; g=$(given); [[ "$g" != *true* ]] && echo "合格 新しく入れた公開の鍵の別アプリにも、権限は渡らない: $g" || { echo "不合格 権限が渡る"; n=$((n+1)); }
  put 断るはず "他人の公開の鍵の版" "$o/a28-debug.apk"; put 断るはず "他人が引き継いだ版" "$o/a28-evil.apk"; put 入るはず "専用の鍵の版でもう一度更新" "$o/a28-fresh.apk"; kept t.a
  echo "== 比べる物: 切り替えなかった場合と、道具の既定のまま引き継いだ場合"
  adb uninstall t.a; adb uninstall t.b; put 入るはず "公開の鍵の版" "$o/a28-debug.apk"; put 入るはず "他人が引き継いだ版が、今のアプリを乗っ取れる" "$o/a28-evil.apk"
  adb uninstall t.a; put 入るはず "公開の鍵の版" "$o/a28-debug.apk"; put 入るはず "既定の引き継ぎ（権限の共有あり）" "$o/a28-loose.apk"
  adb install -r "$o/b-debug.apk" | tail -1; echo "既定の引き継ぎの場合の権限: $(adb shell dumpsys package t.b | grep -m1 -E 't.a.P: granted' || echo なし)"
  adb uninstall t.a; adb uninstall t.b; adb install "$o/a28-default.apk" | tail -1; echo "rotation-min-sdk-versionを指定しない場合に、他人の公開の鍵の版で上書き: $(adb install -r "$o/a28-debug.apk" 2>&1 | tail -1 | cut -c1-120)"
fi
if [[ -f "$o/apk/from.apk" ]] && (( api == 30 )); then      # Android 11の仮想のスマホには、64ビットのARMのAPKも入る（起動はできない）
  echo "== 渡したリリース版そのもの（入るかだけ。起動はしない）"; a=(--abi arm64-v8a)
  put 入るはず "渡したリリース版（公開の鍵）" "$o/apk/from.apk" "${a[@]}"; put 断るはず "同じ中身の、専用の鍵だけの版" "$o/apk/fresh.apk" "${a[@]}"
  put 入るはず "同じ中身の、引き継ぎ付きの版" "$o/apk/carry.apk" "${a[@]}"; [[ ! -f "$o/apk/evil.apk" ]] || put 断るはず "他人が引き継いだ版" "$o/apk/evil.apk" "${a[@]}"; put 断るはず "公開の鍵の版に戻す" "$o/apk/from.apk" "${a[@]}"
  put 入るはず "引き継ぎなしの専用の鍵の版で更新" "$o/apk/fresh.apk" "${a[@]}"; put 断るはず "その後も、公開の鍵の版" "$o/apk/from.apk" "${a[@]}"
  adb pull "$(adb shell pm path org.chromium.chrome | tr -d '\r' | sed 's/^package://;1q')" got.apk > /dev/null; cmp got.apk "$o/apk/fresh.apk" && echo "合格 入っているのは最後の版" || n=$((n+1))
fi
echo "不合格の数: $n"; (( n == 0 ))
