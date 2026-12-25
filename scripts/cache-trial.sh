#!/usr/bin/env bash
# キャッシュを持ち寄って並列にビルドできるかを、小さな対象で確かめる試験。
#   cache-trial.sh prepare          設定と、コンパイル対象の一覧を作る（stage.sh fetch の後）
#   cache-trial.sh baseline         1台でキャッシュなしで作り、時間と中身の要約を残す
#   cache-trial.sh split <i> <n>    n台のうちi番目の分だけコンパイルし、キャッシュを残す
#   cache-trial.sh merge <n>        n台分のキャッシュを合わせて全部を作り、基準と比べる
set -euo pipefail

ROOT="${CR_ROOT:-/cr}"; SRC="$ROOT/src"; O=out/Trial
HAND="$ROOT/cache"                 # ジョブ間で渡す物の置き場
LOGS="$ROOT/logs"
TARGETS=(base:base net:net)
SISO="$SRC/third_party/siso/cipd/siso"
BR_VER=2.6.4
BR_SHA=6a6b64666c2238ec6b49b7b29f5e41e4149de09417a0028897c9bffe40376876
PORT=9092
export DEPOT_TOOLS_UPDATE=0 DEPOT_TOOLS_METRICS=0 PATH="$PATH:$ROOT/depot_tools"   # gnはdepot_toolsにある
mkdir -p "$HAND" "$LOGS"
say() { printf '\n== %s %s\n' "$(date -u '+%H:%M:%S')" "$*"; }

cmd_prepare() {
  cd "$SRC"
  sudo apt-get install -y -q ninja-build >/dev/null   # 対象の一覧を調べるためだけに使う
  # 自分の機械の中だけで完結する設定。Googleのサーバーは使わない
  cat > build/config/siso/backend_config/backend.star <<'S'
load("@builtin//struct.star", "module")

def __platform_properties(ctx):
    return {"default": {"OSFamily": "Linux"}, "large": {}}

backend = module("backend", platform_properties = __platform_properties)
S
  mkdir -p "$O"
  { cat out/Stock/args.gn; echo 'use_remoteexec = true'; } > "$O/args.gn"   # これが無いとSisoはキャッシュを見ない
  gn gen "$O"
  /usr/bin/ninja -C "$O" -t commands "${TARGETS[@]}" | grep -oE -- ' -o [^ ]+\.o( |$)' | awk '{print $2}' | sort -u > "$ROOT/objs.txt"
  echo "オブジェクトファイル $(wc -l < "$ROOT/objs.txt") 個"; head -3 "$ROOT/objs.txt"
  "$SISO" version || true
  "$SISO" help ninja 2>&1 | grep -E -A1 'cache|re_exec|reapi_insecure|offline' || true
}

start_server() {                   # $1=置き場。127.0.0.1だけで待ち受ける
  local bin="$ROOT/bazel-remote"
  if [[ ! -x "$bin" ]]; then
    curl -sfL -o "$bin" "https://github.com/buchgr/bazel-remote/releases/download/v$BR_VER/bazel-remote-$BR_VER-linux-amd64"
    echo "$BR_SHA  $bin" | sha256sum -c -; chmod +x "$bin"
  fi
  mkdir -p "$1"
  "$bin" --dir "$1" --max_size 8 --grpc_address "127.0.0.1:$PORT" --http_address 127.0.0.1:9090 \
    --access_log_level none > "$LOGS/bazel-remote.log" 2>&1 &
  echo $! > "$ROOT/br.pid"
  for _ in $(seq 60); do curl -sf http://127.0.0.1:9090/status >/dev/null && return 0; sleep 1; done
  cat "$LOGS/bazel-remote.log"; return 1
}
stop_server() { if [[ -f "$ROOT/br.pid" ]]; then kill "$(cat "$ROOT/br.pid")" || true; sleep 3; rm -f "$ROOT/br.pid"; fi; }

flags() {                          # $1=方法 $2=置き場
  case "$1" in
    none)   echo "-offline" ;;
    local)  echo "-offline -local_cache_enable -cache_enable_read -cache_dir $2" ;;
    server) echo "-reapi_address 127.0.0.1:$PORT -reapi_instance default -reapi_insecure -re_exec_enable=false -re_cache_enable_read=true -re_cache_enable_write=true" ;;
  esac
}

build() {                          # $1=方法 $2=置き場 $3=記録名 残り=対象
  local method="$1" dir="$2" name="$3" t0 rc=0; shift 3
  cd "$SRC"; t0=$(date +%s)
  # shellcheck disable=SC2046
  "$SISO" ninja -C "$O" $(flags "$method" "$dir") "$@" > "$LOGS/$name.log" 2>&1 || rc=$?
  SECS=$(( $(date +%s) - t0 ))
  tr '\r' '\n' < "$LOGS/$name.log" | tail -4 | cut -c1-400
  if (( rc != 0 )); then tr '\r' '\n' < "$LOGS/$name.log" | tail -60 | cut -c1-600; return "$rc"; fi
  cp "$O/siso_metrics.json" "$LOGS/$name.metrics.json" 2>/dev/null || true
  say "$name: ${SECS}秒"
  python3 -I "$HERE/trial_stats.py" "$LOGS/$name.metrics.json" || true
}

hits() { python3 -I "$HERE/trial_stats.py" "$1" --hits; }

pick_method() {                    # 手元で作った結果がキャッシュに残る方法を選ぶ
  local d="$1" m objs
  mapfile -t objs < <(grep '^obj/base/base/' "$ROOT/objs.txt" | head -8)
  # localは手元で作った結果を残さないと、2回目の試験（12月25日）で分かったので外した
  for m in server; do
    say "方法 $m を試す"
    rm -rf "$d"; mkdir -p "$d"
    ( cd "$SRC/$O" && rm -f "${objs[@]}" )   # 前の方法で作った物が残っていると、何も作られない
    if [[ "$m" == server ]]; then start_server "$d"; fi
    if build "$m" "$d" "probe-$m-1" "${objs[@]}" && ( cd "$SRC/$O" && rm -f "${objs[@]}" ) &&
       build "$m" "$d" "probe-$m-2" "${objs[@]}" && (( $(hits "$LOGS/probe-$m-2.metrics.json") >= 8 )); then
      METHOD="$m"; say "方法 $m を使う"; return 0
    fi
    stop_server
  done
  echo "手元の結果を残せる方法がありませんでした"; return 1
}

cmd_baseline() {
  mkdir -p "$HAND/base"
  build none - baseline "${TARGETS[@]}"
  echo "$SECS" > "$HAND/base/seconds"
  ( cd "$SRC/$O" && xargs -a "$ROOT/objs.txt" sha256sum ) > "$HAND/base/objs.sha256"
  wc -l "$HAND/base/objs.sha256"
  du -sh "$SRC/$O"
}

cmd_split() {
  local i="$1" n="$2" d="$HAND/split$1" mine
  pick_method "$d"
  # 名前のハッシュで分ける。どの台でも同じ分け方になる
  python3 -I - "$ROOT/objs.txt" "$i" "$n" > "$ROOT/mine.txt" <<'P'
import sys, zlib
for l in open(sys.argv[1]):
    l = l.strip()
    if zlib.crc32(l.encode()) % int(sys.argv[3]) == int(sys.argv[2]):
        print(l)
P
  mapfile -t mine < "$ROOT/mine.txt"
  say "$n台のうち$i番: ${#mine[@]}個"
  build "$METHOD" "$d" "split$i" "${mine[@]}"
  stop_server
  echo "$METHOD" > "$d.method"; echo "$SECS" > "$d.seconds"
  du -sh "$d"
}

cmd_merge() {
  local n="$1" i all="$HAND/all" t0 m total rc=0
  t0=$(date +%s); mkdir -p "$all"
  m=$(cat "$HAND/split0.method")
  for (( i = 0; i < n; i++ )); do
    [[ "$(cat "$HAND/split$i.method")" == "$m" ]] || { echo "方法が台ごとに違います"; exit 1; }
    python3 -I "$HERE/merge_cache.py" "$HAND/split$i" "$all"
  done
  say "合わせるのに$(( $(date +%s) - t0 ))秒"; du -sh "$HAND"/*
  if [[ "$m" == server ]]; then start_server "$all"; fi
  build "$m" "$all" merge "${TARGETS[@]}"
  stop_server
  ( cd "$SRC/$O" && xargs -a "$ROOT/objs.txt" sha256sum ) > "$ROOT/merge.sha256"
  total=$(wc -l < "$ROOT/merge.sha256")
  {
    echo "### 試験の結果"
    echo "- 方法: $m"
    echo "- 基準: $(cat "$HAND/base/seconds")秒"
    for (( i = 0; i < n; i++ )); do echo "- 分担$i: $(cat "$HAND/split$i.seconds")秒、キャッシュ $(du -sh "$HAND/split$i" | cut -f1)"; done
    echo "- 仕上げ: ${SECS}秒"
    echo "- C/C++のキャッシュ一致: $(python3 -I "$HERE/trial_stats.py" "$LOGS/merge.metrics.json" --rate)"
    echo "- 基準と中身が同じ: $(comm -12 <(sort "$HAND/base/objs.sha256") <(sort "$ROOT/merge.sha256") | wc -l) / $total"
  } | tee -a "${GITHUB_STEP_SUMMARY:-/dev/null}"
  comm -13 <(sort "$HAND/base/objs.sha256") <(sort "$ROOT/merge.sha256") | awk '{print $2}' | head -20
  return "$rc"
}

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
trap stop_server EXIT
c="${1:-}"; shift || true
case "$c" in prepare|baseline|split|merge) "cmd_$c" "$@";; *) sed -n '2,7p' "$0"; exit 2;; esac
