#!/usr/bin/env bash
# 取得の工程ごとの時間と大きさを測る。 fetch-look.sh <測り方>
#   profile        今の手順と同じ順番で、工程と部品ごとに測る
#   jobs:<数>      gclient sync の並列の数を変えて測る（OS用の部品は入れない）
#   sparse         本体を、使わないテストを除いて取り、測る（OS用の部品は入れない）
set -euo pipefail
TAG=162.0.8222.0; GIT=https://chromium.googlesource.com; R="${CR_ROOT:-/cr}"
export DEPOT_TOOLS_UPDATE=0 DEPOT_TOOLS_METRICS=0 PATH="$PATH:$R/depot_tools"
t0=$SECONDS; last=$SECONDS; lap() { echo "工程 $1 | $((SECONDS-last))秒 | 通算 $((SECONDS-t0))秒"; last=$SECONDS; }
rx() { awk '$2=="eth0:"||$1=="eth0:"{print $2}' /proc/net/dev; }
mode="$1"
if [[ "$mode" == code ]]; then     # 片付けの内訳と、部品を外す設定の読み方を見る
  df -h / | tail -1
  for d in /usr/share/dotnet /usr/share/swift /usr/share/miniconda /usr/local/lib/android /usr/local/.ghcup /opt/ghc /opt/az /opt/google /opt/microsoft /opt/hostedtoolcache /usr/local/share/powershell /usr/local/share/chromium /usr/local/share/boost /usr/local/julia* /home/linuxbrew /usr/lib/jvm; do
    [[ -e $d ]] || continue; a=$(df -Bm --output=avail / | tail -1 | tr -dc 0-9); s=$(date +%s%N); sudo rm -rf "$d"; echo "$(( ($(date +%s%N)-s)/1000000 ))ms $(( $(df -Bm --output=avail / | tail -1 | tr -dc 0-9)-a ))MB $d"
  done
  s=$SECONDS; sudo docker system prune --all --force --volumes > /dev/null 2>&1 || true; echo "docker $((SECONDS-s))秒"; df -h / | tail -1
  cd /tmp; git clone -q --depth 1 $GIT/chromium/tools/depot_tools.git dt; grep -n "custom_deps" dt/gclient.py; grep -n -A45 "class CipdDependency" dt/gclient.py; grep -n -A14 "def get_custom_deps" dt/gclient.py; grep -n -A60 "def _deps_to_objects" dt/gclient.py; exit 0
fi
if [[ "$mode" == mirror ]]; then     # 公式の写し（GitHub）から取ると速いか、中身が同じかを見る
  M=https://github.com/chromium/chromium.git; git ls-remote $GIT/chromium/src.git "refs/tags/$TAG*"; git ls-remote $M "refs/tags/$TAG*"; last=$SECONDS
  git clone -q --depth 1 --no-checkout --branch $TAG $M "$R/m"; lap "GitHubから取得"; git -C "$R/m" rev-parse HEAD HEAD^{tree}; du -sm "$R/m"; last=$SECONDS
  git -c checkout.workers=8 -C "$R/m" checkout -q HEAD; lap "展開（8並列）"
  git clone -q --depth 1 --no-checkout --branch $TAG $GIT/chromium/src.git "$R/g"; lap "googlesourceから取得"; git -C "$R/g" rev-parse HEAD HEAD^{tree}; exit 0
fi
if [[ "$mode" == rebuild* || "$mode" == fetch* || "$mode" == v8 ]]; then     # stage.sh の手順そのものを確かめる
  W=$GITHUB_WORKSPACE; mkdir -p "$R/logs"; bash -c 'while sleep 5; do echo "$(date +%T) $(awk "/eth0|ens|enp/{s+=\$2}END{printf \"%d\", s/1e6}" /proc/net/dev)MB $(df -Bm --output=used / | tail -1)MB $(cut -d" " -f1 /proc/loadavg) $(vmstat 1 2 | tail -1 | tr -s " " | cut -d" " -f10,11,14-18)"; done' > /tmp/mon.log & mon=$!
  [[ "$mode" != fetch-seq ]] || export CR_SEQ=1
  GIT_TRACE2_EVENT="$R/logs/git2.log" bash "$W/scripts/stage.sh" fetch > /tmp/fetch.log 2>&1 || { tail -60 /tmp/fetch.log; exit 1; }
  echo "fetchの合計 $((SECONDS-t0))秒"; grep -E "^工程|  長かった|使用|^gn|Done|OS用" /tmp/fetch.log
  git -C "$R/src" log -1 --format=%H; grep -hoP '^\+\+\+ b/\K\S+' /tmp/all-patches/*.patch | sort -u > /tmp/want
  diff /tmp/want "$R/state/changed.list" && echo "変わったファイルはパッチの分だけ"
  ls /tmp/cr-clean-done; df -h / | tail -1; du -sm "$R/src" | cut -f1
  kill $mon || true; echo "時刻 受信 使用 負荷 読 書 us sy id wa st"; awk 'NR%2==0' /tmp/mon.log
  echo "--- gclientの記録"; grep -nEi "retry|sleep|429|exhaust|quota|rate.?limit|attempt|warn" "$R/logs/sync.log" | grep -v " hint: " | cut -c1-200 | tail -20 || true
  grep -nE "cipd|Elapsed: 0:0[0-9]:[1-9][0-9]" "$R/logs/sync.log" | grep -vE "^[0-9]+:src/.*Elapsed: 0:00:0" | cut -c1-200 | tail -60 || true
  python3 -I - "$R/logs/git2.log" <<'P'
import sys, json, collections
st, r = {}, []
for l in open(sys.argv[1], errors="replace"):
    try: e = json.loads(l)
    except ValueError: continue
    if e["event"] == "start": st[e["sid"]] = (e["time"], e["argv"])
    if e["event"] == "exit" and e["sid"] in st and "/" not in e["sid"]: r.append((e["t_abs"], *st[e["sid"]]))
r = [x for x in r if x[0] >= 2]; print("gitの命令", len(r), "合計", round(sum(x[0] for x in r)), "秒"); r.sort(reverse=True)
for t, s, a in r[:25]: print(round(t, 1), s[11:19], " ".join(a)[:170])
P
  if [[ "$mode" == fetch ]]; then g="$R/depot_tools/gclient.py"; grep -n -A150 "^class GcsDependency" "$g" | cut -c1-150; fi
  [[ "$mode" != fetch* ]] || exit 0
  bash "$W/scripts/apk-dist.sh" configure | tail -2; exec bash "$W/scripts/fetch-rebuild.sh" "$mode"
fi
j=8; case "$mode" in jobs:*) j=${mode#jobs:} ;; esac
cd "$R"; echo "CPU: $(lscpu | sed -n 's/^Model name: *//p')"; n0=$(rx)
net() { echo "  受信 $(( ($(rx)-n0)/1000000 ))MB"; n0=$(rx); }
git clone -q $GIT/chromium/tools/depot_tools.git depot_tools; lap "depot_toolsの取得"; "$R/depot_tools/ensure_bootstrap" > /dev/null 2>&1; lap "depot_toolsの準備"; net
if [[ "$mode" == sparse ]]; then
  git clone -q --depth 1 --filter=blob:none --no-checkout --branch $TAG $GIT/chromium/src.git src; lap "本体の一覧の取得"; net
  git -C src sparse-checkout set --no-cone '/*' '!/third_party/blink/web_tests/' '!/chrome/test/data/' '!/content/test/data/' '!/net/data/'
else
  git clone -q --depth 1 --no-checkout --branch $TAG $GIT/chromium/src.git src; lap "本体の取得（通信）"; net
fi
git -C src checkout -q 2>/dev/null || git -C src checkout -q HEAD; lap "本体の展開"; net
du -sm src/.git src | tr '\n' ' '; echo; lap "duの計測"
du -xm --max-depth=3 src --exclude=.git | sort -rn | awk '$1>=60' | head -40; last=$SECONDS
cat > .gclient <<G
solutions = [{"name": "src", "url": "$GIT/chromium/src.git", "managed": False, "custom_deps": {}, "custom_vars": {"checkout_configuration": "small"}}]
target_os = ["android"]
G
gclient sync --nohooks --no-history -j"$j" -v > /tmp/sync.log 2>&1 || { tail -30 /tmp/sync.log; exit 1; }; lap "gclient sync -j$j"; net
grep -E '^\[[0-9:]+\]' /tmp/sync.log | grep -E "Still working|Finished|finished|Started" | tail -80 | cut -c1-200; head -c 1500 /tmp/sync.log
echo "部品ごとの大きさ（MB、15以上）と、取り終えた時刻"
gclient revinfo 2>/dev/null | cut -d: -f1 | sort -u > /tmp/deps.txt; wc -l < /tmp/deps.txt
while read -r p; do [[ -d "$p" && "$p" != src ]] && printf '%s\t%s\t%s\n' "$(du -sm "$p" | cut -f1)" "$p" "$(stat -c %z "$p" | cut -c12-19)"; done < /tmp/deps.txt | sort -rn | awk '$1>=15'
echo "合計 $(du -sm src | cut -f1)MB"; last=$SECONDS
if [[ "$mode" == profile ]]; then
  du -sh "$R" > /dev/null; lap "du（記録用）"
  ( cd src && build/install-build-deps.sh --no-prompt --no-chromeos-fonts --no-arm ) > /tmp/apt.log 2>&1; lap "install-build-deps"; net
  grep -cE '^Unpacking' /tmp/apt.log
else
  ( cd src && build/install-build-deps.sh --quick-check ) || true; lap "足りないOS用の部品を調べる"
fi
( cd src && time gclient runhooks ) > /tmp/hooks.log 2>&1 || { tail -30 /tmp/hooks.log; exit 1; }; lap "runhooks"; net; tail -3 /tmp/hooks.log
( cd src && mkdir -p out/Stock && printf 'target_os = "android"\ntarget_cpu = "arm64"\n' > out/Stock/args.gn && gn gen out/Stock | tail -2 ); lap "gn gen"
find src -path src/out -prune -o -name .git -prune -o -print0 | xargs -0 -r -n 2000 -P 4 touch -h -d '2020-01-01 00:00:00 UTC'; lap "日時をそろえる"
df -h / | tail -1
