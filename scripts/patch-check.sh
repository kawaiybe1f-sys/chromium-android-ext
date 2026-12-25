#!/usr/bin/env bash
# 書いたパッチを、全体をビルドせずに確かめる。stage.sh fetch の後に使う。
#   patch-check.sh gen <名前> <GNの引数…>   gn gen だけを試す（失敗しても次へ進めるように結果を記録する）
#   patch-check.sh compile <名前> <秒> <ファイル…>  指定したソースだけをコンパイルする（//から始めれば対象名、/で終わればフォルダ）
set -uo pipefail
ROOT="${CR_ROOT:-/cr}"; SRC="$ROOT/src"; export DEPOT_TOOLS_UPDATE=0 DEPOT_TOOLS_METRICS=0 PATH="$PATH:$ROOT/depot_tools"
cd "$SRC"
note() { echo "$*" | tee -a "${GITHUB_STEP_SUMMARY:-/dev/null}"; }
case "${1:-}" in
gen)
  n="$2"; shift 2; mkdir -p "out/$n"
  { cat out/Stock/args.gn; printf '%s\n' "$@"; } > "out/$n/args.gn"
  s=$(date +%s)
  if gn gen "out/$n" > "out/$n/gen.log" 2>&1; then note "gn gen $n: 成功（$(( $(date +%s) - s ))秒） $(tail -1 "out/$n/gen.log")"; exit 0; fi
  note "gn gen $n: 失敗"; head -c 6000 "out/$n/gen.log"; exit 1 ;;
compile)
  n="$2" limit="$3"; shift 3; t=()
  for f in "$@"; do case "$f" in
    //*) t+=("${f#//}") ;;
    */) # フォルダ名なら、この設定でビルドに含まれるソースをすべて対象にする
      [[ -f "out/$n/compile_commands.json" ]] || gn gen "out/$n" --export-compile-commands > /dev/null || exit 1
      while read -r x; do t+=("../../$x^"); done < <(python3 - "out/$n/compile_commands.json" "$f" <<'PY'
import json,re,sys
seen=set()
for c in json.load(open(sys.argv[1])):
    f=c['file'].removeprefix('../../')
    if f.startswith(sys.argv[2]) and f.endswith('.cc') and not re.search(r'test|/fuzz|_fuzzer|mock_|fake_',f): seen.add(f)
print(*sorted(seen),sep='\n')
PY
) ;;
    *) t+=("../../$f^") ;;
  esac; done
  echo "対象 ${#t[@]}件"
  rc=0; timeout --signal=INT --kill-after=300 "$limit" env --default-signal=INT autoninja -C "out/$n" -k 0 "${t[@]}" > "out/$n/build.log" 2>&1 || rc=$?
  tr '\r' '\n' < "out/$n/build.log" | grep -E -A25 '^(FAILED|err:)|error:|unknown target|no such' | head -c 30000
  tr '\r' '\n' < "out/$n/build.log" | tail -8 | cut -c1-400
  note "コンパイル $n: 終了コード $rc（対象 ${#t[@]}件）"; exit "$rc" ;;
*) sed -n '2,5p' "$0"; exit 2 ;;
esac
