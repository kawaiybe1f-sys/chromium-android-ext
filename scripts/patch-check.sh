#!/usr/bin/env bash
# 書いたパッチを、全体をビルドせずに確かめる。stage.sh fetch の後に使う。
#   patch-check.sh gen <名前> <GNの引数…>   gn gen だけを試す（失敗しても次へ進めるように結果を記録する）
#   patch-check.sh compile <名前> <秒> <ファイル…>  指定したソースだけをコンパイルする（//から始めれば対象名、/で終わればフォルダ）
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="${CR_ROOT:-/cr}"; SRC="$ROOT/src"; export DEPOT_TOOLS_UPDATE=0 DEPOT_TOOLS_METRICS=0 PATH="$PATH:$ROOT/depot_tools"
cd "$SRC"
note() { echo "$*" | tee -a "${GITHUB_STEP_SUMMARY:-/dev/null}"; }
case "${1:-}" in
gen)
  n="$2"; shift 2; mkdir -p "out/$n"
  if [[ -f out/Stock/args.gn ]]; then base=$(cat out/Stock/args.gn); else base='target_os = "android"
target_cpu = "arm64"
is_debug = false
dcheck_always_on = false
symbol_level = 0
blink_symbol_level = 0
v8_symbol_level = 0
android_static_analysis = "off"'; fi
  { printf '%s\n' "$base"; printf '%s\n' "$@"; } > "out/$n/args.gn"
  s=$(date +%s)
  if gn gen "out/$n" > "out/$n/gen.log" 2>&1; then note "gn gen $n: 成功（$(( $(date +%s) - s ))秒） $(tail -1 "out/$n/gen.log")"
    c=0; gn check "out/$n" "//extensions/*" > "out/$n/check.log" 2>&1 && gn check "out/$n" "//chrome/browser/extensions/*" >> "out/$n/check.log" 2>&1 || c=1
    note "gn check $n: $([[ $c == 0 ]] && echo 成功 || echo 失敗)"; [[ $c == 0 ]] || head -c 8000 "out/$n/check.log"
    exit 0
  fi
  note "gn gen $n: 失敗"; head -c 6000 "out/$n/gen.log"
  # 1回で直す場所をすべて知るため、止まった assert を手元でだけ外して最後まで進める。
  # 結果は失敗のまま。外したファイルは最後に元へ戻す。
  k=0
  while (( k++ < 60 )) && python3 "$HERE/skip-assert.py" "out/$n/gen.log" "$SRC" >> "out/$n/skipped.list"; do
    if gn gen "out/$n" > "out/$n/gen.log" 2>&1; then break; fi
  done
  echo "-- 外さないと進めない assert"; sort -u "out/$n/skipped.list" 2>/dev/null
  echo "-- その後の結果"; head -c 20000 "out/$n/gen.log"
  cut -f1 "out/$n/skipped.list" 2>/dev/null | cut -d: -f1 | sort -u | while read -r f; do [[ -f "$f.orig-check" ]] && mv "$f.orig-check" "$f"; done
  exit 1 ;;
compile)
  n="$2" limit="$3"; shift 3; t=()
  for f in "$@"; do case "$f" in
    //*) t+=("${f#//}") ;;
    gen/*) t+=("$f^") ;;
    flag:*/*) # flag:番号/数 なら、拡張機能の設定で中身が変わるソースを、その数に分けた1つを対象にする
      [[ -f "out/$n/compile_commands.json" ]] || gn gen "out/$n" --export-compile-commands > /dev/null || exit 1
      while read -r x; do t+=("../../$x^"); done < <(python3 - "out/$n/compile_commands.json" "${f#flag:}" <<'PY'
import json,re,sys
i,n=map(int,sys.argv[2].split('/')); seen=set()
pat=re.compile(rb'ENABLE_DESKTOP_ANDROID_EXTENSIONS|ENABLE_EXTENSIONS_CORE|IS_DESKTOP_ANDROID|ENABLE_WEBUI_NTP')
for c in json.load(open(sys.argv[1])):
    f=c['file'].removeprefix('../../')
    if not f.endswith('.cc') or f in seen or re.search(r'test|/fuzz|_fuzzer|mock_|fake_|^out/',f): continue
    try: d=open(f,'rb').read()
    except OSError: continue
    if pat.search(d): seen.add(f)
print(*sorted(seen)[i::n],sep='\n')
PY
) ;;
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
  tr '\r' '\n' < "out/$n/build.log" | grep -iE 'error:|unknown target|no such' | sed -E 's/^\.\.\/\.\.\///' | sort | uniq -c | sort -rn | head -200
  # LintのNewApiは大文字Error:で出る。全件を別ファイルに残し、表示も切り捨てない
  tr '\r' '\n' < "out/$n/build.log" | grep -E 'Error:.*\[NewApi\]' > "out/$n/newapi.txt" || true
  echo "NewApi: $(wc -l < "out/$n/newapi.txt")件（全文は成果物のbuild.log/newapi.txt）"
  cat "out/$n/newapi.txt"
  tr '\r' '\n' < "out/$n/build.log" | grep -E -A25 '^(FAILED|err:)|error:|unknown target|no such' | head -c 20000
  tr '\r' '\n' < "out/$n/build.log" | tail -8 | cut -c1-400
  note "コンパイル $n: 終了コード $rc（対象 ${#t[@]}件）"
  # 時間切れでも、どのソースまでできたかが分かるように、できた .o を数える。
  for x in "${t[@]}"; do [[ "$x" == *^ ]] && { x="${x%^}"; [[ "$x" == ../../* ]] && echo "//${x#../../}" || echo "//out/$n/$x"; }; done > "out/$n/sources.txt"
  if [[ -s "out/$n/sources.txt" ]]; then
    gn outputs "out/$n" "@out/$n/sources.txt" 2>/dev/null | grep '\.o$' | sort -u > "out/$n/objects.txt"
    while read -r o; do [[ -e "$o" || -e "out/$n/$o" ]] || echo "未完成 $o"; done < "out/$n/objects.txt" > "out/$n/missing.txt"
    note "できた .o: $(( $(wc -l < "out/$n/objects.txt") - $(wc -l < "out/$n/missing.txt") )) / $(wc -l < "out/$n/objects.txt")"; head -40 "out/$n/missing.txt"
  fi
  exit "$rc" ;;
*) sed -n '2,5p' "$0"; exit 2 ;;
esac
