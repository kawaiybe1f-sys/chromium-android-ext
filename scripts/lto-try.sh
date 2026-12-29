#!/usr/bin/env bash
# PGOとThinLTOの試し（lto-try.yml から使う）。途中経過を使わず、libchrome.so に入る物だけを最初から作る。APKは作らない。
#   lto-try.sh prepare              設定を作り、作る .o を決める（stage.sh fetch の後に）。out/Stock=今のリリース、out/New=今回、out/Pgo=PGOだけ
#   lto-try.sh profiles             プロファイルがあるか、V8の組み込み関数用の物を取れるかを調べる
#   lto-try.sh build <番号|rest> <秒>   自分の分を作る。rest はRustやアセンブラなど
#   lto-try.sh more                 リンクの前に、まだ足りない物（Rustの標準ライブラリなど）を作る
#   lto-try.sh compare <個数>       同じファイルを、今のリリースの設定とPGOだけの設定でも作り、大きさと時間を比べる
#   lto-try.sh link <秒>            退避用の場所を足してからリンクする
set -euo pipefail
H="$(cd "$(dirname "$0")" && pwd)"; cd /cr/src; export PATH="$PATH:/cr/depot_tools" DEPOT_TOOLS_UPDATE=0
export NINJA=$PWD/third_party/ninja/ninja; B=$PWD/third_party/llvm-build/Release+Asserts/bin
P=chrome/android/orderfiles/arm64; T="python3 -I $H/lto_try.py"; S=third_party/siso/cipd/siso
n=$(python3 -I -c 'import json,os; print(sum(x != "rest" for x in json.loads(os.environ["SHARDS"])))')
conf() {      # $1=出力 $2=LTO $3=PGO
  mkdir -p "out/$1"; grep -vE '^(use_thin_lto|chrome_pgo_phase|chrome_orderfile_path) *=' out/Stock/args.gn > "out/$1/args.gn"
  { echo "use_thin_lto = $2"; echo "chrome_pgo_phase = $([[ "$3" == true ]] && echo 2 || echo 0)"
    if [[ "$ORDER" == true ]]; then echo "chrome_orderfile_path = \"//$P/orderfile.arm64.out\""; fi; } | tee -a "out/$1/args.gn"
  gn gen "out/$1" --export-compile-commands > /tmp/gen.log 2>&1 || { cat /tmp/gen.log; exit 1; }; tail -2 /tmp/gen.log
}
case "$1" in
prepare)
  CR_PROFILE=release bash "$H/apk-dist.sh" configure > /tmp/conf.log; tail -2 /tmp/conf.log; o=()
  conf New "$LTO" "$PGO"
  for a in use_thin_lto thin_lto_enable_optimizations chrome_pgo_phase use_lld use_mold is_high_end_android optimize_for_size use_ml_inliner toolchain_supports_rust_thin_lto v8_enable_builtins_optimization chrome_orderfile_path enable_call_graph_profile_sort concurrent_links; do gn args out/New --list=$a --short || true; done
  if [[ "${ALT:-}" == true ]]; then gn gen out/Stock --export-compile-commands | tail -1; conf Pgo false true; o=(今のリリース=out/Stock PGOだけ=out/Pgo); fi
  $T plan out/New "$PERCENT" /cr/plan.json "${o[@]}"; ls -l /cr/plan.json
  ;;
profiles)
  ls -l $P; cat chrome/build/android-arm64.orderfile.txt; echo; sha256sum $P/pgo_profile.arm64.profdata || true; wc -l $P/orderfile.arm64.out || true
  python3 v8/tools/builtins-pgo/download_profiles.py download --depot-tools third_party/depot_tools --check-v8-revision || echo "V8の組み込み関数用のプロファイルは取れない"
  # gn genは32ビットの道具の設定も読むので、arm32の物も要る。取り方はDEPSの「Fetch PGO profiles for android arm32」と同じ
  python3 tools/update_pgo_profiles.py --target=android-arm32 update --gs-url-base=chromium-optimization-profiles/pgo_profiles 2>&1 | tail -1
  ls -l v8/tools/builtins-pgo/profiles chrome/build/pgo_profiles || true
  ;;
build)
  mapfile -t o < <($T list /cr/plan.json "$2" "$n"); echo "作る物 ${#o[@]}個"; [[ -n "${o[0]:-}" ]] || exit 1; t=$(date +%s); rc=0
  timeout --signal=INT --kill-after=300 "$3" env --default-signal=INT $S ninja -C out/New -offline "${o[@]}" > /tmp/b.log 2>&1 || rc=$?
  echo "$(( $(date +%s) - t ))秒、終了コード $rc"; tr '\r' '\n' < /tmp/b.log | grep -aE -A15 'FAILED|error:|missing' | head -60 | cut -c1-400 || true; tr '\r' '\n' < /tmp/b.log | tail -3 | cut -c1-300
  python3 -I "$H/dist.py" stats out/New/siso_metrics.json | head -14 || true; df -h /cr | tail -1
  # 運ぶ物: 自分の分だけ。まだ無い物があれば止まる
  mkdir -p /cr/up; printf '%s\n' "${o[@]}" | ( cd out/New; tar --verbatim-files-from -T - -chf - ) | zstd -q -3 -T0 > "/cr/up/lto-$2.tar.zst"; ls -l /cr/up; exit $rc
  ;;
more)
  mapfile -t o < <($T missing /cr/plan.json); echo "足りない入力 ${#o[@]}個: ${o[*]:0:3}"; [[ -n "${o[0]:-}" ]] || exit 0
  t=$(date +%s); $S ninja -C out/New -offline "${o[@]}" > /tmp/b.log 2>&1 || { tr '\r' '\n' < /tmp/b.log | tail -40 | cut -c1-400; exit 1; }
  echo "$(( $(date +%s) - t ))秒"; python3 -I "$H/dist.py" stats out/New/siso_metrics.json | head -6 || true; echo "まだ足りない:"; $T missing /cr/plan.json
  ;;
compare)
  $T list /cr/plan.json 0 "$n" > /tmp/o.txt
  for a in 今のリリース PGOだけ; do echo "== $a"; $T compile /cr/plan.json "/cr/alt/$a" 0 "$n" 5400 "$a" || true; ( cd "/cr/alt/$a"; python3 -I "$H/obj_size.py" save /tmp/o.txt "/tmp/$a.json" ); done
  python3 -I "$H/obj_size.py" cmp /tmp/今のリリース.json /tmp/PGOだけ.json
  ;;
link)
  sudo swapoff -a || true; sudo fallocate -l 16G /cr/swap; sudo chmod 600 /cr/swap; sudo mkswap /cr/swap > /dev/null; sudo swapon /cr/swap; free -m; nproc; df -h /cr | tail -1
  if [[ "$LTO" == true ]]; then $T link /cr/plan.json /cr/index "$JOBS" 2400 index || echo "全体の解析だけでも終わらない"; rm -rf /cr/index; fi
  rc=0; $T link /cr/plan.json /cr/link "$JOBS" "$2" || rc=$?; df -h /cr | tail -1; du -sh /cr/link/cache || true
  (( rc == 0 )) || exit $rc
  mkdir -p /cr/res; $B/llvm-strip /cr/link/libchrome.so -o /cr/res/libchrome.so; mkdir -p /tmp/now; unzip -q -o "$(find /cr/now -name '*.apk')" 'lib/*' -d /tmp/now; find /tmp/now -name '*.so' | xargs ls -l; $T size "$(find /tmp/now -name libchrome.so)" /cr/res/libchrome.so
  if [[ "$LTO" != true ]]; then     # 並び順のファイルも足したリンク。使えない名前を数えるので、警告は出す
    EXTRA_LD="-Wl,--symbol-ordering-file,$PWD/$P/orderfile.arm64.out" $T link /cr/plan.json /cr/link2 "$JOBS" 3000 && $B/llvm-strip /cr/link2/libchrome.so -o /cr/link2/s.so && $T size /cr/res/libchrome.so /cr/link2/s.so || true
  fi
  ;;
*) sed -n '2,9p' "$0"; exit 2;;
esac
