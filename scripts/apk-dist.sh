#!/usr/bin/env bash
# APK全体を複数のランナーで作る。サーバー役がSisoとNativeLinkを動かし、C/C++だけを作業役に分ける。
#   apk-dist.sh configure        stage.sh fetch の後に、リモート実行を使う設定へ切り替える
#   apk-dist.sh server           保存してあったコンパイル結果を戻し、NativeLinkを始める
#   apk-dist.sh workers          作業役がそろうのを待つ
#   apk-dist.sh compile <秒>     指定の秒数だけ作る。結果は GITHUB_OUTPUT の state に書く
#                                done=完成 more=続きあり fail=失敗
#   apk-dist.sh results <dir>    コンパイル結果だけを取り出す（パッチを当てた作り直しで使う）
#   apk-dist.sh check            1台だけの確認。引き継ぎ、中断と再開、結果の再利用、重さを調べる
# REAPIサーバーには認証がないので、NetBirdのアドレス（checkでは127.0.0.1）だけで待ち受ける。
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="${CR_ROOT:-/cr}"; SRC="$ROOT/src"; O=out/Stock; LOGS="$ROOT/logs"
export DIST_DIR="${DIST_DIR:-/tmp/dist}" DEPOT_TOOLS_UPDATE=0 DEPOT_TOOLS_METRICS=0 PATH="$PATH:$ROOT/depot_tools"
SISO="$SRC/third_party/siso/cipd/siso"; TARGET="${CR_TARGET:-chrome_public_apk}"; MIN_FREE_GB="${CR_MIN_FREE_GB:-6}"
mkdir -p "$DIST_DIR"
say()  { printf '\n== %s %s\n' "$(date -u '+%H:%M:%S')" "$*"; }
out()  { echo "$1=$2" >> "${GITHUB_OUTPUT:-/dev/null}"; echo "$1=$2"; }
get()  { cat "$DIST_DIR/$1" 2>/dev/null || echo "${2:-}"; }
put()  { printf %s "$2" > "$DIST_DIR/$1.new"; mv "$DIST_DIR/$1.new" "$DIST_DIR/$1"; }
hide() { sed "s/$(get ip NOADDR)/SERVER/g"; }
free_gb() { df -BG --output=avail "$ROOT" | tail -1 | tr -dc 0-9; }

cmd_configure() {
  cd "$SRC"
  cat > build/config/siso/backend_config/backend.star <<'S'
load("@builtin//struct.star", "module")

def __platform_properties(ctx):
    return {"default": {"OSFamily": "Linux"}, "large": {}}

backend = module("backend", platform_properties = __platform_properties)
S
  touch -d '2020-01-01 00:00:00 UTC' build/config/siso/backend_config/backend.star
  # use_remoteexec はSisoの記録にだけ書かれ、コンパイルの引数は変えない（build/toolchain/rbe.gni）
  # 足す設定は目印より後ろに書き、毎回入れ替える。前のビルドの設定（言語など）は残らない
  { sed '/^# 足す設定/,$d' "$O/args.gn" | grep -v '^use_remoteexec'; echo '# 足す設定'; echo 'use_remoteexec = true'; if [[ -n "${CR_PROFILE:-}" ]]; then cat "$HERE/../build-args/$CR_PROFILE.gn"; fi; if [[ -n "${CR_EXTRA_ARGS:-}" ]]; then tr ';' '\n' <<<"$CR_EXTRA_ARGS" | sed 's/^ *//'; fi; } > "$ROOT/args.new"
  cat "$ROOT/args.new"
  if ! cmp -s "$ROOT/args.new" "$O/args.gn"; then cp "$ROOT/args.new" "$O/args.gn"; gn gen "$O"; fi
}

start_server() {
  local ip; ip=$(get ip)
  ulimit -n "$(ulimit -Hn)"
  python3 -I "$HERE/apk_dist.py" config server "$ip"
  RUST_LOG=info NL_LOG=compact NO_COLOR=1 setsid nohup nativelink "$DIST_DIR/server.json5" >> "$DIST_DIR/server.log" 2>&1 &
  echo $! > "$DIST_DIR/server.pid"
  for _ in $(seq 120); do ss -ltnH | grep -q ':50061 ' && break; kill -0 "$(get server.pid)" || { tail -20 "$DIST_DIR/server.log" | hide; exit 1; }; sleep 1; done
  if ss -ltnH | grep -E ':(50051|50061|8099) ' | grep -vF "$ip:"; then echo "ほかのアドレスで待ち受けている"; exit 1; fi
  echo "待ち受けは決めたアドレスだけ"
}
stop_server() { kill "$(get server.pid)" 2>/dev/null || true; for _ in $(seq 60); do kill -0 "$(get server.pid)" 2>/dev/null || break; sleep 1; done; }

cmd_server() {
  [[ "$(get state)" != abort ]] || { echo "作業役がそろわなかった"; exit 1; }
  if [[ -d "$ROOT/results/ac" ]]; then python3 -I "$HERE/reapi_cache.py" import "$ROOT/results" "$ROOT/nl"; rm -rf "$ROOT/results"; fi
  start_server; put state serve
}

cmd_workers() {
  local want; for _ in $(seq 60); do want=$(get chosen); [[ -n "$want" ]] && break; sleep 5; done
  [[ -n "$want" ]] || { echo "作業役が決まらなかった"; exit 1; }
  # 全部を待ちきれなければ、3台以上そろったところで始める
  for i in $(seq 240); do (( $(get up 0) >= want )) && break; (( i > 90 && $(get up 0) >= ${MIN_WORKERS:-3} )) && break; sleep 1; done
  echo "作業役 $(get up 0) / $want 台"
  (( $(get up 0) >= ${MIN_WORKERS:-3} )) || exit 1
  setsid nohup python3 -I "$HERE/apk_dist.py" serverload > "$DIST_DIR/load.log" 2>&1 &
}

siso() {                           # $1=秒 $2=記録名 残り=対象。終了コードは124で時間切れ
  local limit="$1" name="$2" pid rc=0 why=""; shift 2
  local f=(-reapi_address "$(get ip):50051" -reapi_instance main -reapi_insecure -re_exec_enable=true -remote_jobs "${REMOTE_JOBS:-80}")
  mkdir -p "$LOGS"; ulimit -n "$(ulimit -Hn)"
  ( cd "$SRC"; exec timeout --signal=INT --kill-after=600 "$limit" env --default-signal=INT "$SISO" ninja -C "$O" "${f[@]}" "$@" ) > "$LOGS/$name.log" 2>&1 &
  pid=$!; local n=0
  while kill -0 "$pid" 2>/dev/null; do
    sleep "${POLL:-10}"; n=$((n + 1))
    if (( n % 30 == 0 )); then tail -c 3000 "$LOGS/$name.log" | tr '\r' '\n' | grep -E '^\[' | tail -1 | cut -c1-160 || true; echo "  作業役 $(get alive '?')台、空き $(free_gb)GB"; fi
    if (( $(free_gb) < MIN_FREE_GB )); then why=disk; elif [[ -n "$(get few)" ]]; then why=few; fi
    if [[ -n "$why" ]]; then echo "止める: $why"; kill -INT "$pid"; break; fi
  done
  wait "$pid" || rc=$?
  cp "$SRC/$O/siso_metrics.json" "$LOGS/$name.json" 2>/dev/null || true
  tr '\r' '\n' < "$LOGS/$name.log" | tail -14 | cut -c1-300 | hide
  [[ "$why" == few ]] && return 124; [[ "$why" == disk ]] && return 28
  return "$rc"
}

cmd_compile() {
  local rc=0 name want; name="part$(date +%s)"
  say "ビルド開始（最長 $1 秒、空き $(free_gb)GB）"
  read -ra want <<<"$TARGET"
  siso "$1" "$name" "${want[@]}" || rc=$?
  if [[ -n "$(get few)" ]]; then out few 1; fi      # 作業役が減りすぎたので、この回はここまで
  python3 -I "$HERE/dist.py" stats "$LOGS/$name.json" || true
  du -sh "$ROOT/nl" "$SRC/$O" 2>/dev/null || true
  case "$rc" in
    0) ls -lh "$SRC/$O/apks/ChromePublic.apk" || [[ "$TARGET" != chrome_public_apk ]]; out state done ;;
    124|137) out state more ;;
    *) grep -aE -A12 'FAILED|error:' "$LOGS/$name.log" | head -60 | cut -c1-400 | hide || true; out state fail ;;
  esac
}

cmd_results() { python3 -I "$HERE/reapi_cache.py" export "$ROOT/nl" "$1"; du -sh "$1"; }

cmd_check() {
  local objs t0 a b n rc=0
  set +e +o pipefail                # 確認の1つが失敗しても、残りを続けて調べる
  put ip 127.0.0.1; mapfile -t objs < "$HERE/apk-dist-sample.txt"
  lscpu | grep 'Model name'; start_server
  say "引き継ぎ: 何も作らずに、残りの工程を数える"
  ( cd "$SRC" && "$SISO" ninja -C "$O" -n -offline "$TARGET" ) > "$LOGS/dry.log" 2>&1 || true
  tr '\r' '\n' < "$LOGS/dry.log" | grep -vE '^\[' | tail -8 | cut -c1-300
  say "引き継ぎ: 1段目で終わっている物を頼む（作り直しが0に近いはず）"
  POLL=2 siso 600 done obj/base/libbase.a obj/net/libnet.a || rc=$?; echo "終了コード $rc"
  say "240個を途中で止めて、続きから作る（リモート実行、${SERVER_SLOTS}並列）"
  t0=$(date +%s); rc=0; POLL=2 siso 240 cut "${objs[@]}" || rc=$?; echo "終了コード $rc（124なら時間切れ）"
  POLL=2 siso 2400 rest "${objs[@]}"; echo "合わせて $(( $(date +%s) - t0 ))秒"
  python3 -I "$HERE/dist.py" stats "$LOGS/cut.json" | head -8; python3 -I "$HERE/dist.py" stats "$LOGS/rest.json"
  python3 -I "$HERE/apk_sample.py" "$SRC/$O" "$HERE/apk-dist-sample.txt" "$LOGS/cut.json" "$LOGS/rest.json"
  ( cd "$SRC/$O" && sha256sum "${objs[@]}" ) > "$ROOT/remote.sha"
  say "結果だけを取り出し、サーバーを空にしてから戻す"
  cmd_results "$ROOT/results"; stop_server; du -sh "$ROOT/nl"/*; rm -rf "$ROOT/nl"
  python3 -I "$HERE/reapi_cache.py" import "$ROOT/results" "$ROOT/nl"; start_server
  ( cd "$SRC/$O" && rm -f "${objs[@]}" ); POLL=2 siso 1200 again "${objs[@]}"
  python3 -I "$HERE/dist.py" stats "$LOGS/again.json" | head -5
  say "同じ物を手元だけで作り、時間と中身を比べる"
  n=120; mapfile -t objs < <(shuf --random-source=<(yes) -n $n "$HERE/apk-dist-sample.txt")
  ( cd "$SRC/$O" && rm -f "${objs[@]}" ); t0=$(date +%s)
  ( cd "$SRC" && "$SISO" ninja -C "$O" -offline "${objs[@]}" ) > "$LOGS/local.log" 2>&1; a=$(( $(date +%s) - t0 ))
  cp "$SRC/$O/siso_metrics.json" "$LOGS/local.json"
  python3 -I "$HERE/apk_sample.py" "$SRC/$O" "$HERE/apk-dist-sample.txt" "$LOGS/local.json"
  ( cd "$SRC/$O" && sha256sum "${objs[@]}" ) | sort > "$ROOT/local.sha"
  echo "手元と中身が同じ: $(comm -12 <(sort "$ROOT/remote.sha") "$ROOT/local.sha" | wc -l) / $n"
  stop_server; rm -rf "$ROOT/nl"; start_server
  ( cd "$SRC/$O" && rm -f "${objs[@]}" ); t0=$(date +%s); POLL=2 siso 1800 remote2 "${objs[@]}"; b=$(( $(date +%s) - t0 ))
  say "同じ${n}個: 手元 ${a}秒、NativeLink経由 ${b}秒"
  python3 -I "$HERE/apk_sample.py" "$SRC/$O" "$HERE/apk-dist-sample.txt" "$LOGS/remote2.json"
  stop_server; grep -aE 'WARN|ERROR' "$DIST_DIR/server.log" | sed -E 's/[0-9a-f-]{16,}/ID/g; s/^[^ ]+ +//' | cut -c1-160 | sort | uniq -c | sort -rn | head -8 || true
}

c="${1:-}"; shift || true
case "$c" in configure|server|workers|compile|results|check) "cmd_$c" "$@";; *) sed -n '2,11p' "$0"; exit 2;; esac
