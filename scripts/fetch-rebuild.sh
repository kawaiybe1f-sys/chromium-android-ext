#!/usr/bin/env bash
# 取得の手順を変えた後も、同じ物が作れるかを確かめる。fetch-look.sh rebuild から呼ぶ。
# 1. 保存した途中経過の続きとして、作り直しが0個かを見る（日時のそろえ方が変わっていないか）
# 2. outを空にして、C/C++のコンパイル以外の工程（Java、生成、V8の道具、リンク、APKの組み立て）をすべて本当に動かす。
#    C/C++の .o だけは前の物を写す。できたAPKを前のAPKと1つずつ比べる。
set -euo pipefail
R="${CR_ROOT:-/cr}"; W="$GITHUB_WORKSPACE"; cd "$R/src"; export PATH="$PATH:$R/depot_tools"; s=third_party/siso/cipd/siso
if [[ "${1:-}" == v8 ]]; then     # 32ビットの道具を動かす工程だけを、最初から作る
  t=$(date +%s); rc=0; timeout --signal=INT --kill-after=300 9000 env --default-signal=INT $s ninja -C out/Stock -offline run_mksnapshot_default > /tmp/b.log 2>&1 || rc=$?
  echo "V8のスナップショット: 終了コード $rc、$(( $(date +%s) - t ))秒"; tr '\r' '\n' < /tmp/b.log | grep -aE -A15 'FAILED|error:|not found' | head -40 | cut -c1-300 || true; ls -l out/Stock/snapshot_blob*.bin; exit $rc
fi
$s ninja -C out/Stock -n -offline chrome_public_apk > /tmp/n.log 2>&1 || true
echo "続きとして残る工程:"; python3 -I "$W/scripts/count_steps.py" out/Stock/siso_metrics.json | head -4
[[ "${ONLY_CONTINUE:-}" != 1 ]] || exit 0
if [[ "${1:-}" == credits ]]; then     # ライセンスの一覧だけを作り直し、前の物との違いを見る
  c=gen/components/resources/about_credits.html; cp out/Stock/$c /tmp/old.html
  $s ninja -C out/Stock -offline $c > /tmp/b.log 2>&1 || tail -20 /tmp/b.log
  cmp /tmp/old.html out/Stock/$c && echo "ライセンスの一覧は前と同じ" || true; { diff /tmp/old.html out/Stock/$c || true; } | cut -c1-300 | head -60; grep -c 'class="product"' /tmp/old.html out/Stock/$c || true
  python3 -I "$W/scripts/count_steps.py" out/Stock/siso_metrics.json | head -4; exit 0
fi
rm -rf "$R/old"; mv out/Stock "$R/old"; mkdir -p out/Stock; cp "$R/old/args.gn" out/Stock/; gn gen out/Stock | tail -1
b=third_party/llvm-build/Release+Asserts/bin; ls -l $b/clang $b/clang++ | cut -c1-150; mv $b/clang $b/clang.real
cat > $b/clang <<'S'
#!/bin/bash
o=; c=; d=; p=
for a in "$@"; do [[ $p == -o ]] && o=$a; [[ $p == -MF ]] && d=$a; [[ $a == -c ]] && c=1; p=$a; done
if [[ -n $c && $o == *.o && -f /cr/old/$o ]]; then
  cp "/cr/old/$o" "$o"; [[ -z $d ]] || echo "$o:" > "$d"; echo 1 >> /tmp/copied; exit 0
fi
[[ -z $c ]] || echo "$o" >> /tmp/real
exec -a "$0" "$(dirname "$0")/clang.real" "$@"
S
chmod +x $b/clang; rm -f /tmp/copied /tmp/real; touch /tmp/copied /tmp/real
t=$(date +%s); rc=0; timeout --signal=INT --kill-after=300 "${LIMIT:-11400}" env --default-signal=INT $s ninja -C out/Stock -offline -k 20 chrome_public_apk > /tmp/b.log 2>&1 || rc=$?
echo "$(( $(date +%s) - t ))秒、終了コード $rc、写した.o $(wc -l < /tmp/copied)、本当にコンパイルした.o $(wc -l < /tmp/real)"; head -5 /tmp/real
tr '\r' '\n' < /tmp/b.log | grep -aE -A15 'FAILED|error:|not found|No such file' | head -120 | cut -c1-400 || true; tr '\r' '\n' < /tmp/b.log | tail -3 | cut -c1-300
python3 -I "$W/scripts/dist.py" stats out/Stock/siso_metrics.json | head -12 || true
python3 -I "$W/scripts/count_steps.py" out/Stock/siso_metrics.json | head -4 || true
(( rc == 0 )) || exit $rc
python3 -I "$W/scripts/apk_compare.py" out/Stock/apks/ChromePublic.apk "$R/old/apks/ChromePublic.apk"
cmp "$R/old/gen/components/resources/about_credits.html" out/Stock/gen/components/resources/about_credits.html || true; find "$R/old/gen" -name "about_credits*" | head -4
sha256sum out/Stock/apks/ChromePublic.apk "$R/old/apks/ChromePublic.apk"
