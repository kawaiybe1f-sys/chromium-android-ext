#!/usr/bin/env bash
# PGOとThinLTOの試し（lto-try.yml から使う）。前のリリースのoutは読むだけで、書き換えない。
#   lto-try.sh prepare                  新しい設定を out/New に作り、作り直す .o を決める（stage.sh fetch の後に）
#   lto-try.sh profiles                 プロファイルがあるか、V8の組み込み関数用の物を取れるかを調べる
#   lto-try.sh link <置き場> <秒>       退避用の場所を足してからリンクし、前の libchrome.so と大きさを比べる
set -euo pipefail
H="$(cd "$(dirname "$0")" && pwd)"; cd /cr/src; export PATH="$PATH:/cr/depot_tools" DEPOT_TOOLS_UPDATE=0
export NINJA=$PWD/third_party/ninja/ninja AR=$PWD/third_party/llvm-build/Release+Asserts/bin/llvm-ar
P=chrome/android/orderfiles/arm64; T="python3 -I $H/lto_try.py"
case "$1" in
prepare)
  CR_PROFILE=release bash "$H/apk-dist.sh" configure > /tmp/conf.log; mkdir -p out/New
  grep -vE '^(use_thin_lto|chrome_pgo_phase|chrome_orderfile_path) *=' out/Stock/args.gn > out/New/args.gn
  { echo "use_thin_lto = $LTO"; echo "chrome_pgo_phase = $([[ "$PGO" == true ]] && echo 2 || echo 0)"
    if [[ "$ORDER" == true ]]; then echo "chrome_orderfile_path = \"//$P/orderfile.arm64.out\""; fi; } | tee -a out/New/args.gn
  gn gen out/New --export-compile-commands | tail -3
  for a in use_thin_lto thin_lto_enable_optimizations chrome_pgo_phase use_lld use_mold is_high_end_android optimize_for_size use_ml_inliner toolchain_supports_rust_thin_lto v8_enable_builtins_optimization chrome_orderfile_path enable_call_graph_profile_sort concurrent_links; do gn args out/New --list=$a --short || true; done
  $T plan "$PWD/out/New" "$PWD/out/Stock" "$PERCENT" /cr/plan.json 
  ;;
profiles)
  ls -l $P; cat chrome/build/android-arm64.orderfile.txt; sha256sum $P/pgo_profile.arm64.profdata || true
  wc -l $P/orderfile.arm64.out || true
  python3 v8/tools/builtins-pgo/download_profiles.py download --depot-tools third_party/depot_tools --check-v8-revision || echo "V8の組み込み関数用のプロファイルは取れない"
  ls -l v8/tools/builtins-pgo/profiles || true
  ;;
link)
  sudo swapoff -a || true; sudo fallocate -l 16G /cr/swap; sudo chmod 600 /cr/swap; sudo mkswap /cr/swap > /dev/null; sudo swapon /cr/swap; free -m; nproc; df -h /cr | tail -1
  if [[ "$LTO" == true ]]; then $T link /cr/plan.json "$2" /cr/index "$JOBS" 5400 index || echo "全体の解析だけでも終わらない"; rm -rf /cr/index; fi
  rc=0; $T link /cr/plan.json "$2" /cr/link "$JOBS" "$3" || rc=$?
  if (( rc == 0 )); then third_party/llvm-build/Release+Asserts/bin/llvm-strip /cr/link/libchrome.so -o /cr/link/s.so; $T size out/Stock/libchrome.so /cr/link/s.so; fi
  exit $rc
  ;;
*) sed -n '2,6p' "$0"; exit 2;;
esac
