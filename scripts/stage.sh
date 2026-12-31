#!/usr/bin/env bash
# 変更なしのChromium（Android, arm64）を、時間制限のある機械で少しずつ組み立てる。
# GitHub ActionsとColabの両方から使う。案の段階で、Chromium本体ではまだ動かしていない。
#
#   stage.sh clean             GitHubの使い捨て機から不要な物を消す（CIでだけ動く）
#   stage.sh restore <dir>     前回の途中経過を戻す（無ければ何もしない）
#   stage.sh fetch             ソースと部品を取得し、GNの設定を作る
#   stage.sh compile <秒>      指定の秒数だけビルドする
#                              終了コード 0=完成 75=時間切れ（続きあり） その他=失敗
#   stage.sh pack <dir>        途中経過を固めて<dir>に置く
#
# 仕組み: 運ぶのはビルド結果（out）だけ。ソースは毎回取り直す。
# 取り直すとファイルの日時が変わり全部やり直しになるため、日時を毎回同じ値にそろえる。
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TAG="${CR_TAG:-162.0.8222.0}"
ROOT="${CR_ROOT:-/cr}"            # 毎回同じ場所にすること
SRC="$ROOT/src"
OUT_NAME="${CR_OUT_NAME:-Stock}"
OUT="$SRC/out/$OUT_NAME"
TARGET="${CR_TARGET:-chrome_public_apk}"
PATCHES="${CR_PATCHES:-}"          # 当てるパッチの置き場（空なら変更なし）
MIN_FREE_GB="${CR_MIN_FREE_GB:-4}" # ビルド中にこれを下回ったら止める
FIXED_TIME='2020-01-01 00:00:00 UTC'
FULL_DEPS="${CR_FULL_DEPS:-}"      # 1なら、省いている物（試験用の部品とOS用の部品）もすべて取る
# APKを作るのに使わない大きな部品（試験、計測、ほかのOS用）。名前はDEPSの物。試験を作るときは CR_FULL_DEPS=1 にする。
# 足すときは、fetch-look.yml の rebuild で前と同じAPKになるかを確かめる（webgl/srcは、ライセンスの一覧に載る文が抜けるので外さない）
SKIP_DEPS=(
  src/third_party/robolectric/cipd                 # 4.6GB Javaの試験
  src/android_webview/tools/cts_archive/cipd       # 3.9GB WebViewの試験
  src/third_party/webpagereplay                    # 1.4GB 速さの計測（中で使うGoの道具も）
  src/testing/libfuzzer/fuzzers/wasm_corpus        # 0.2GB
  src/chrome/test/data/xr/webvr_info               # 0.2GB
  src/third_party/crossbench-web-tests             # 0.2GB
  src/third_party/screen-ai/linux                  # 0.1GB
)
SKIP_SUB=src/third_party/angle/third_party/VK-GL-CTS/src   # 1.7GB 描画の試験（angleのDEPSにある）
LOGS="$ROOT/logs"
GIT="${CR_GIT:-https://chromium.googlesource.com}"
export DEPOT_TOOLS_UPDATE=0 DEPOT_TOOLS_METRICS=0
export PATH="$PATH:$ROOT/depot_tools"

say()     { printf '\n== %s %s\n' "$(date -u '+%H:%M:%S')" "$*"; }
free_gb() { df -BG --output=avail "$ROOT" | tail -1 | tr -dc 0-9; }
need_zstd() { command -v zstd >/dev/null || { sudo apt-get update -q && sudo apt-get install -y -q zstd; }; }
T0=$SECONDS
lap() { echo "工程: $1 $((SECONDS-T0))秒"; T0=$SECONDS; }
size() {
  mkdir -p "$LOGS"
  printf '%s | %s | 使用 %s | 空き %sGB\n' "$(date -u '+%F %T')" "$1" \
    "$(du -sh "$ROOT" 2>/dev/null | cut -f1)" "$(free_gb)" | tee -a "$LOGS/sizes.log"
}

cmd_clean() {
  [[ "${GITHUB_ACTIONS:-}" == true ]] || { echo "GitHub Actionsの外では消しません"; exit 1; }
  df -h
  # 消すのに2分以上かかるので、空きが足りないときだけ消す。使うのは、ソースと部品が約32GB、outが約10〜20GB
  local have d; have=$({ df -BG --output=avail / /mnt 2>/dev/null || true; } | tr -dc '0-9\n' | sort -n | tail -1)
  if (( have >= ${CR_CLEAN_BELOW_GB:-75} )); then
    echo "空きが${have}GBあるので、消さずに進む"
  else
    for d in /usr/share/dotnet /usr/share/swift /usr/share/miniconda /usr/local/lib/android \
      /usr/local/.ghcup /opt/ghc /opt/az /opt/google /opt/microsoft /opt/hostedtoolcache \
      /usr/local/share/powershell /usr/local/share/chromium /usr/local/share/boost /usr/local/julia* \
      /home/linuxbrew /usr/lib/jvm; do sudo rm -rf "$d"; done
    sudo docker system prune --all --force --volumes >/dev/null 2>&1 || true
  fi
  # 空きが多い方のディスクを使い、見かけの場所は常に $ROOT にする
  local base=/
  if mountpoint -q /mnt; then
    local a b
    a=$(df -BG --output=avail / | tail -1 | tr -dc 0-9); b=$(df -BG --output=avail /mnt | tail -1 | tr -dc 0-9)
    (( b > a )) && base=/mnt
  fi
  sudo mkdir -p "$ROOT" "$base/cr-data"
  sudo mount --bind "$base/cr-data" "$ROOT"
  sudo chown "$(id -u):$(id -g)" "$ROOT"
  df -h
  size "片付け後（置き場 $base）"
}

cmd_restore() {
  local from="$1"
  mkdir -p "$ROOT/state"
  if ! compgen -G "$from/out.tar.zst.*" >/dev/null; then echo "途中経過はありません。最初から始めます"; return; fi
  need_zstd
  ( cd "$from" && sha256sum -c SHA256SUMS )
  [[ "$(cat "$from/TAG")" == "$TAG" ]] || { echo "途中経過の版が違います"; exit 1; }
  rm -rf "$ROOT/state/out"; mkdir -p "$ROOT/state/out"
  cat "$from"/out.tar.zst.* | zstd -dc -T0 | tar -xpf - -C "$ROOT/state/out"
  cp "$from/depot_tools.rev" "$ROOT/state/"
  if [[ -f "$from/mtimes.tsv" ]]; then cp "$from/mtimes.tsv" "$ROOT/state/"; fi
  size "途中経過を戻した後"
}

cmd_fetch() {
  mkdir -p "$ROOT/state" "$LOGS"; cd "$ROOT"
  T0=$SECONDS; local src_pid=""
  # 本体（約1.4GB）と依存部品は、別々に取れるので同時に進める。本体の履歴は、部品がそろった後で src に入れる。
  # 途中で切れた物が残っていれば、最初からやり直す
  if [[ ! -e state/src.ready ]]; then
    [[ ! -e "$SRC/out" ]] || { echo "$SRC にビルド結果があるので、消さずに止めます"; exit 1; }
    rm -rf "$SRC" src.full "$LOGS/sync.log"
    get_src & src_pid=$!; trap "kill $src_pid 2>/dev/null || true" EXIT
  fi
  if [[ ! -d depot_tools/.git ]]; then git clone -q "$GIT/chromium/tools/depot_tools.git" depot_tools; fi
  # 2回目以降も初回と同じ版の道具を使う
  [[ -f state/depot_tools.rev ]] && git -C depot_tools checkout -q "$(cat state/depot_tools.rev)"
  git -C depot_tools rev-parse HEAD > state/depot_tools.rev
  "$ROOT/depot_tools/ensure_bootstrap"   # 相対パスで呼ぶと、付属のPythonが入らない
  [[ -s depot_tools/python3_bin_reldir.txt ]] || { echo "depot_toolsの準備に失敗しました"; exit 1; }
  lap "depot_toolsの用意"

  local skip=""; [[ "$FULL_DEPS" == 1 ]] || skip="\"$SKIP_SUB\": None"
  cat > .gclient <<G
solutions = [{
  "name": "src",
  "url": "$GIT/chromium/src.git",
  "managed": False,
  "custom_deps": {$skip},
  "custom_vars": {"checkout_configuration": "small"},
}]
target_os = ["android"]
G
  if [[ ! -e state/src.ready ]]; then
    small_src
    lap "依存部品の一覧"
    gclient sync --nohooks --no-history -j8 -v > "$LOGS/sync.log" 2>&1 || { tail -c 6000 "$LOGS/sync.log"; exit 1; }
    grep -oE '^src[^ ]* \(Elapsed: [0-9:]+\)' "$LOGS/sync.log" | sed -E 's/(.*) \(Elapsed: (.*)\)/\2 \1/' | sort -r | head -4 | sed 's/^/  長かった部品 /' || true
    lap "依存部品の取得"
    wait "$src_pid"; trap - EXIT
    rm -rf src/.git; mv src.full/.git src/.git; rm -rf src.full
    [[ -z "$(git -C src status --porcelain --ignore-submodules=all)" ]] || { echo "本体の中身が合いません"; git -C src status --porcelain --ignore-submodules=all | head; exit 1; }
    touch state/src.ready
    lap "本体の残りを待つ"
  fi
  [[ ! -e state/DEPS.first ]] || cmp state/DEPS.first src/DEPS     # 先に取った一覧が、本体の物と同じか
  size "本体と依存部品の取得後"
  os_deps
  lap "OS用の部品"
  ( cd src && gclient runhooks )
  pgo_profiles
  lap "追加の取得と設定"
  size "追加部品の取得後"

  mkdir -p "$SRC/out"
  if [[ -d state/out && ! -d "$OUT" ]]; then mv state/out "$OUT"; fi
  mkdir -p "$OUT"
  if [[ ! -f "$OUT/args.gn" ]]; then
    cat > "$OUT/args.gn" <<'G'
target_os = "android"
target_cpu = "arm64"
is_debug = false
dcheck_always_on = false
symbol_level = 0
blink_symbol_level = 0
v8_symbol_level = 0
android_static_analysis = "off"
G
  fi

  apply_patches
  # 日時を変えると全部を読み直すので、変わったファイルの一覧はここで取る
  git -C "$SRC" status --porcelain -uall --ignore-submodules=all | cut -c4- | sort -u > "$ROOT/state/changed.list"
  say "ソースの日時をそろえる"
  find "$SRC" -path "$SRC/out" -prune -o -name .git -prune -o -print0 |
    xargs -0 -r -n 2000 -P 4 touch -h -d "$FIXED_TIME"
  date_changed_files

  if [[ ! -f "$OUT/build.ninja" ]]; then
    touch -d "$FIXED_TIME" "$OUT/args.gn"
    ( cd "$SRC" && gn gen "out/$OUT_NAME" )
  fi
  size "ビルド開始前"
}

# リリースの設定（PGO）で使うプロファイル。arm64の物は、依存部品と一緒に入っている。
# DEPSの checkout_pgo_profiles と同じ取り方で、使う物だけを取る。
# Chromeは android-arm32（gn genが読む）、V8は arm64用にx64.profile、arm用にx86.profile。
pgo_profiles() {
  case "${CR_PROFILE:-}" in release|release-arm-api25) ;; *) return 0 ;; esac
  cd "$SRC"; local f v8prof
  python3 v8/tools/builtins-pgo/download_profiles.py download --depot-tools third_party/depot_tools --check-v8-revision --quiet
  python3 tools/update_pgo_profiles.py --target=android-arm32 update --gs-url-base=chromium-optimization-profiles/pgo_profiles
  if [[ "$CR_PROFILE" == release-arm-api25 ]]; then v8prof=x86.profile; else v8prof=x64.profile; fi
  for f in chrome/android/orderfiles/arm64/pgo_profile.arm64.profdata "v8/tools/builtins-pgo/profiles/$v8prof" "chrome/build/pgo_profiles/$(cat chrome/build/android-arm32.pgo.txt)"; do
    [[ -s "$f" ]] || { echo "プロファイルがない: $f" >&2; exit 1; }
    sha256sum "$f"
  done
  cd "$ROOT"
}

# 本体を取り、gclientが仮のDEPSを読み終えてから（部品を取り始めてから）、src に展開する
get_src() {
  git clone -q --depth 1 --no-checkout --branch "$TAG" -c advice.detachedHead=false "$GIT/chromium/src.git" src.full
  until grep -qsE '^src/third_party/[^ ]+ \(Elapsed' "$LOGS/sync.log"; do sleep 1; done
  git --git-dir=src.full/.git --work-tree=src -c checkout.workers=4 checkout -q -f HEAD
}

# 依存部品の一覧（DEPS）と、それが読むファイルだけを先に取り、仮の src を作る。gclientはこれだけで部品を取れる。
# gitで1つずつ取ると応答に15秒ほどかかるので、Webの窓口から取る。中身は後で入れる本体の物に置き換わり、そこで照合する。
get_file() { mkdir -p "$(dirname "$2")"; curl -sSf --retry 4 --max-time 60 "$GIT/chromium/src/+/refs/tags/$TAG/$1?format=TEXT" | base64 -d > "$2"; }
small_src() {
  local t f; t=$(mktemp -d)
  get_file DEPS "$t/DEPS"
  mkdir -p src; git -C src init -q; git -C src remote add origin "$GIT/chromium/src.git"
  local -a skip=("${SKIP_DEPS[@]}"); [[ "$FULL_DEPS" != 1 ]] || skip=()
  python3 -I "$HERE/deps_trim.py" "$t/DEPS" src/DEPS "${skip[@]}" > "$t/files"
  local -a w=(); while IFS= read -r f; do get_file "$f" "src/$f" & w+=($!); done < "$t/files"
  for f in "${w[@]}"; do wait "$f"; done
  git -C src add -A; git -C src -c user.name=build -c user.email=build@localhost commit -q -m "DEPS only"
  git -C src symbolic-ref refs/remotes/origin/HEAD refs/remotes/origin/main     # ないと、gclientが問い合わせて40秒ほど待つ
  cp "$t/DEPS" state/DEPS.first; rm -rf "$t"
}

# コンパイラやライブラリはソースの部品に入っているので、OSに足す物は普段ない。aptは配布元が遅いと10分以上かかる。
# 使う道具が台になければ、Chromiumの手順ですべて入れる。
os_deps() {
  local c miss=""
  for c in git python3 perl curl tar xz unzip zip zstd patch file; do command -v "$c" > /dev/null || miss+=" $c"; done
  [[ -e /lib/ld-linux.so.2 ]] || miss+=" 32ビットのlibc"     # 32ビット版のV8の道具を動かすのに使う
  if [[ "$FULL_DEPS" != 1 && -z "$miss" ]]; then echo "OS用の部品は足さない"; return 0; fi
  echo "OS用の部品を入れる（足りない物:${miss:- なし}）"
  ( cd src && build/install-build-deps.sh --no-prompt --no-chromeos-fonts --no-arm )
}

apply_patches() {
  [[ -n "$PATCHES" ]] || return 0
  local f
  for f in "$PATCHES"/*.patch; do
    [[ -e "$f" ]] || continue
    if git -C "$SRC" apply --reverse --check "$f" 2>/dev/null; then echo "適用済み: ${f##*/}"; continue; fi
    git -C "$SRC" apply "$f"; echo "適用: ${f##*/}"
    git -C "$SRC" apply --numstat "$f" | cut -f3 >> "$ROOT/state/patched.list"
  done
  fetch_ublock
}

# uBlock Origin は公式の配布先から決めた版を取り、SHA-256を確かめて同梱する。このリポジトリには置かない。
# 取れないときや、中身が決めた版と違うときは、ここで止める。
# パッチ0014があるときだけ動く。CR_UBLOCK=0 を付けると取らず、uBlock Originなしのアプリになる。
fetch_ublock() {
  local dir=third_party/ublock_origin
  [[ "${CR_UBLOCK:-1}" == 1 && -f "$SRC/$dir/fetch.py" ]] || return 0
  python3 "$SRC/$dir/fetch.py" || { echo "uBlock Originを用意できないため止める" >&2; exit 1; }
  printf '%s\n' "$dir/ublock_origin.crx" "$dir/LICENSE" >> "$ROOT/state/patched.list"
}

# 全部を同じ日時にすると、パッチで変えたファイルが作り直されない。
# 変えたファイルだけ、中身が変わった時点の日時を付け、次の段階でも同じ日時を使う。
# 前に変えて今は元に戻したファイルも、中身が変わったものとして扱う。
date_changed_files() {
  local rec="$ROOT/state/mtimes.tsv" new path sha old_sha old_time now
  touch "$rec" "$ROOT/state/patched.list"; new=$(mktemp); now=$(date -u '+%F %T UTC')
  { cut -f1 "$rec"; cat "$ROOT/state/patched.list"; } | sort -u | while IFS= read -r path; do
    [[ -n "$path" ]] || continue
    sha=none; [[ -f "$SRC/$path" ]] && sha=$(sha256sum < "$SRC/$path" | cut -d' ' -f1)
    old_sha=$(awk -F'\t' -v p="$path" '$1==p{print $2}' "$rec"); old_time=$(awk -F'\t' -v p="$path" '$1==p{print $3}' "$rec")
    [[ "$sha" == "$old_sha" ]] || old_time="$now"
    [[ "$sha" == none ]] || touch -d "$old_time" "$SRC/$path"
    printf '%s\t%s\t%s\n' "$path" "$sha" "$old_time" >> "$new"
  done
  mv "$new" "$rec"
}

cmd_compile() {
  local limit="$1" rc=0 started pid
  cd "$SRC"; mkdir -p "$LOGS"; started=$(date +%s)
  say "ビルド開始（最長 ${limit}秒）"
  # INTで止めると、ビルドの道具が記録を書き終えてから終わる
  timeout --signal=INT --kill-after=600 "$limit" \
    env --default-signal=INT autoninja -C "out/$OUT_NAME" "$TARGET" > >(tee -a "$LOGS/build.log" | stdbuf -oL tr '\r' '\n' | awk 'NR%200==0{print;fflush()}') 2>&1 &
  pid=$!
  while kill -0 "$pid" 2>/dev/null; do
    sleep 20
    if (( $(free_gb) < MIN_FREE_GB )); then
      echo "空きが${MIN_FREE_GB}GBを切ったため止めます"
      kill -INT "$pid" 2>/dev/null || true
      wait "$pid" || true
      size "容量不足で停止"; exit 28
    fi
  done
  wait "$pid" || rc=$?
  size "ビルド$(( ($(date +%s) - started) / 60 ))分後（終了コード $rc）"
  if (( rc == 0 )); then
    ls -lh "out/$OUT_NAME/apks/ChromePublic.apk"; return 0
  fi
  if (( rc == 124 )); then return 75; fi
  if (( rc == 137 )); then echo "止める合図に応じなかったため強制終了しました"; return 75; fi
  tail -c 6000 "$LOGS/build.log"
  return 1
}

cmd_pack() {
  local to="$1"
  [[ -d "$OUT" ]] || { echo "固める物がありません"; exit 1; }
  if [[ "${CR_DROP_SOURCE:-}" == yes && "${GITHUB_ACTIONS:-}" == true ]]; then
    # 固める場所を空けるため、使い捨て機ではソースを先に消す
    mv "$OUT" "$ROOT/state/out"; rm -rf "${SRC:?}"
    size "ソースを消した後"
    pack_from "$ROOT/state/out" "$to"
  else
    pack_from "$OUT" "$to"
  fi
  size "固めた後"
}

pack_from() {
  local from="$1" to="$2"
  need_zstd
  mkdir -p "$to"; rm -f "$to"/out.tar.zst.* "$to/SHA256SUMS"
  # posix形式は日時を1秒未満まで残す。続きから進めるために必要
  tar --format=posix -C "$from" -cpf - . | zstd -q -3 -T0 | split -b 1900M -d -a 3 - "$to/out.tar.zst."
  cp "$ROOT/state/depot_tools.rev" "$ROOT/state/mtimes.tsv" "$to/"; echo "$TAG" > "$to/TAG"
  ( cd "$to" && sha256sum out.tar.zst.* > SHA256SUMS )
  du -sh "$to"
}

c="${1:-}"; shift || true
case "$c" in clean|restore|fetch|compile|pack) "cmd_$c" "$@";; *) sed -n '2,14p' "$0"; exit 2;; esac
