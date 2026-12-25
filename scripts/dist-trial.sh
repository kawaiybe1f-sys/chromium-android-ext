#!/usr/bin/env bash
# Siso方式で、base と net のコンパイルを複数のランナーに分ける試験。
#   dist-trial.sh nativelink   NativeLinkの公式の配布物を取得し、検査して入れる
#   dist-trial.sh netbird      NetBirdの公式の配布物を取得し、検査して入れる。通信も絞る
#   dist-trial.sh build        サーバー役: NativeLinkを始め、作業役を待ってSisoで作る
# REAPIサーバーには認証がないので、NetBirdのアドレスだけで待ち受ける。
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="${CR_ROOT:-/cr}"; SRC="$ROOT/src"; O=out/Trial
export DIST_DIR="${DIST_DIR:-/tmp/dist}" DEPOT_TOOLS_UPDATE=0 DEPOT_TOOLS_METRICS=0 PATH="$PATH:$ROOT/depot_tools"
SISO="$SRC/third_party/siso/cipd/siso"
TARGETS=(base:base net:net)
NL_VERSION=1.10.3
NL_SHA256=3385b09797af75c4e53d5a61c24662e909ffa8096e1942d781bd21e67095eda7
NB_VERSION=0.86.0
NB_SHA256=16cfa7c0c96c376abb4cc797ce9975ee0699320709b5e2244ab08203fcf93332
say() { printf '\n== %s %s\n' "$(date -u '+%H:%M:%S')" "$*"; }

cmd_nativelink() {
  local d a; d=$(mktemp -d)
  local base="https://github.com/TraceMachina/nativelink/releases/download/v$NL_VERSION"
  a=nativelink-$NL_VERSION-x86_64-unknown-linux-musl.tar.gz
  curl -fsSL -o "$d/$a" "$base/$a" || { a=nativelink-v$NL_VERSION-x86_64-unknown-linux-musl.tar.gz; curl -fsSL -o "$d/$a" "$base/$a"; }
  sha256sum "$d/$a" | sed "s#$d/##"
  if [[ -n "$NL_SHA256" ]]; then echo "$NL_SHA256  $d/$a" | sha256sum -c --quiet
  else echo "検査値が未固定"; [[ "${ALLOW_UNPINNED:-}" == 1 ]]; fi
  tar -xzf "$d/$a" -C "$d" nativelink
  sudo install -m 755 "$d/nativelink" /usr/local/bin/nativelink
  nativelink --version
}

cmd_netbird() {
  local d f; d=$(mktemp -d); f=netbird_${NB_VERSION}_linux_amd64.tar.gz
  curl -fsSL -o "$d/$f" "https://github.com/netbirdio/netbird/releases/download/v$NB_VERSION/$f"
  echo "$NB_SHA256  $d/$f" | sha256sum -c --quiet
  tar -xzf "$d/$f" -C "$d" netbird
  sudo install -m 755 "$d/netbird" /usr/local/bin/netbird
  # 参加する前に、NetBirdから入る通信を絞る。ポートを開けるのはサーバー役だけ
  local r="sudo iptables -t mangle -A PREROUTING -i wt0"
  $r -m conntrack --ctstate ESTABLISHED,RELATED -j ACCEPT
  $r -p icmp -j ACCEPT
  [[ "${1:-}" == server ]] && $r -p tcp -m multiport --dports 8099,50051,50061 -j ACCEPT
  $r -j DROP
  sudo ip6tables -t mangle -A PREROUTING -i wt0 -j DROP
  sudo netbird service install >/dev/null 2>&1; sudo netbird service start >/dev/null 2>&1; sleep 3
}

cmd_build() {
  local ip rc=0 t0 help opts=() pid need=2
  ip=$(cat "$DIST_DIR/ip")
  finish() { echo "${1:-abort}" > "$DIST_DIR/state.new"; tr -d '\n' < "$DIST_DIR/state.new" > "$DIST_DIR/state"; }
  trap 'finish abort' EXIT
  [[ "$(cat "$DIST_DIR/state")" != abort ]] || { echo "作業役がそろわなかった"; exit 1; }
  ulimit -n "$(ulimit -Hn)"
  python3 -I "$HERE/dist.py" config server "$ip"
  RUST_LOG=info NL_LOG=compact NO_COLOR=1 nativelink "$DIST_DIR/server.json5" > "$DIST_DIR/server.log" 2>&1 & pid=$!
  for _ in $(seq 60); do ss -ltnH | grep -q ':50061 ' && break; kill -0 $pid || { tail -20 "$DIST_DIR/server.log" | sed "s/$ip/SERVER/g"; exit 1; }; sleep 1; done
  say "待ち受けの確認（NetBirdのアドレス以外で待っていないこと）"
  if ss -ltnH | grep -E ':(50051|50061|8099) ' | grep -vF "$ip:"; then echo "ほかのアドレスで待ち受けている"; exit 1; fi
  echo "NetBirdのアドレスだけ"
  finish serve
  for _ in $(seq 300); do [[ "$(cat "$DIST_DIR/up" 2>/dev/null || echo 0)" -ge $need || "$(cat "$DIST_DIR/state")" == abort ]] && break; sleep 1; done
  [[ "$(cat "$DIST_DIR/up" 2>/dev/null || echo 0)" -ge $need ]] || { echo "作業役が始まらなかった"; exit 1; }
  cd "$SRC"
  help=$("$SISO" help ninja 2>&1 || true)
  grep -E -A1 '^ +-(remote|re_|fallback|strict|reapi|local_jobs)' <<<"$help" | cut -c1-200 || true
  grep -q -- '-remote_jobs' <<<"$help" && opts+=(-remote_jobs "${REMOTE_JOBS:-64}")
  local f=(-reapi_address "$ip:50051" -reapi_instance main -reapi_insecure -re_exec_enable=true "${opts[@]}")
  say "Sisoで作る（追加の指定: ${opts[*]}）"
  # まず8個だけ作り、リモートで動いていることを確かめる。動かなければここで止める
  mapfile -t probe < <(grep '^obj/base/base/' "$ROOT/objs.txt" | head -8)
  python3 -I -c 'import time; print(int(time.time()*1000))' > "$DIST_DIR/t0"
  t0=$(date +%s)
  "$SISO" ninja -C "$O" "${f[@]}" "${probe[@]}" > "$DIST_DIR/probe.log" 2>&1 || rc=$?
  cp "$O/siso_metrics.json" "$DIST_DIR/probe.json" 2>/dev/null || true
  if (( rc != 0 )) || ! python3 -I "$HERE/dist.py" stats "$DIST_DIR/probe.json" | tee "$DIST_DIR/probe.txt" | grep -q 'C/C++  .*is_remote'; then
    tr '\r' '\n' < "$DIST_DIR/probe.log" | tail -30 | cut -c1-500 | sed "s/$ip/SERVER/g"; cat "$DIST_DIR/probe.txt" || true
    grep -m 5 -A3 '"err"\|is_remote' "$DIST_DIR/probe.json" | cut -c1-1500 | sed "s/$ip/SERVER/g" || true
    grep -E 'WARN|ERROR' "$DIST_DIR/server.log" | head -20 | cut -c1-600 | sed "s/$ip/SERVER/g" || true
    grep -E 'Error|error|fallback' "$O/siso.INFO" 2>/dev/null | head -20 | cut -c1-500 | sed "s/$ip/SERVER/g" || true
    echo "リモートで動いていない"; exit 1
  fi
  say "確認の8個: $(( $(date +%s) - t0 ))秒。続けて全部を作る"
  tail -20 "$DIST_DIR/probe.txt"
  python3 -I "$HERE/dist.py" serverload &
  "$SISO" ninja -C "$O" "${f[@]}" "${TARGETS[@]}" > "$DIST_DIR/build.log" 2>&1 || rc=$?
  local secs=$(( $(date +%s) - t0 ))
  [[ "$(cat "$DIST_DIR/state")" == abort ]] && { echo "中継に変わったので止めた"; exit 1; }
  finish done; trap - EXIT; wait %2 2>/dev/null || wait || true
  tr '\r' '\n' < "$DIST_DIR/build.log" | tail -14 | cut -c1-300 | sed "s/$ip/SERVER/g"
  say "コンパイルの合計（確認の8個を含む）: ${secs}秒。1台では1070秒"
  cp "$O/siso_metrics.json" "$DIST_DIR/build.json"
  python3 -I "$HERE/dist.py" stats "$DIST_DIR/build.json"
  python3 -I "$HERE/dist.py" counts "$DIST_DIR/server.log"
  grep -E 'WARN|ERROR' "$DIST_DIR/server.log" | sed -E 's/[0-9a-f-]{16,}/ID/g; s/^[^ ]+ +//' | cut -c1-160 | sed "s/$ip/SERVER/g" | sort | uniq -c | sort -rn | head -8 || true
  (( rc == 0 )) || exit "$rc"
  if [[ -f "$ROOT/cache/base/objs.sha256" ]]; then
    ( cd "$O" && xargs -a "$ROOT/objs.txt" sha256sum ) > "$DIST_DIR/objs.sha256"
    say "1台で作った物と同じ中身: $(comm -12 <(sort "$ROOT/cache/base/objs.sha256") <(sort "$DIST_DIR/objs.sha256") | wc -l) / $(wc -l < "$DIST_DIR/objs.sha256")"
    comm -13 <(sort "$ROOT/cache/base/objs.sha256") <(sort "$DIST_DIR/objs.sha256") | awk '{print $2}' | head -10
  fi
}

c="${1:-}"; shift || true
case "$c" in nativelink|netbird|build) "cmd_$c" "$@";; *) sed -n '2,6p' "$0"; exit 2;; esac
