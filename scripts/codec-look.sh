#!/usr/bin/env bash
# 動画の設定が、保存した途中経過の続きに反映されるかを調べ、関係する対象だけをコンパイルする。APKは作らない。 codec-look.sh <設定の組> <秒>
set -uo pipefail
H="$(cd "$(dirname "$0")" && pwd)"; cd /cr/src; export PATH="$PATH:/cr/depot_tools" DEPOT_TOOLS_UPDATE=0; O=out/Stock; siso=third_party/siso/cipd/siso; p="$1"
echo "== ソースの設定"; git -C third_party/ffmpeg rev-parse HEAD
grep -v '^#' third_party/ffmpeg/ffmpeg_options.gni | grep -v '^$'; ls third_party/ffmpeg/chromium/config third_party/ffmpeg/chromium/config/*/android 2>/dev/null
for a in arm64 x64 arm-neon; do for b in Chromium Chrome; do echo "-- $b $a"; grep -hE '^#define CONFIG_[A-Z0-9_]+_(DECODER|DEMUXER|PARSER|ENCODER|BSF) 1' third_party/ffmpeg/chromium/config/$b/android/$a/config_components.h | awk '{print $2}' | tr '\n' ' '; echo; done; done
grep -nE -B2 -A6 'rtc_use_h264|openh264' third_party/webrtc/webrtc.gni | head -60; grep -nE 'openh264|proprietary' third_party/openh264/BUILD.gn media/video/BUILD.gn | head -20
git grep -lE 'proprietary_codecs|USE_PROPRIETARY_CODECS' -- '*.gn' '*.gni' '*.cc' '*.h' '*.java' | grep -v test | head -60
echo "== 続きの設定（変える前）"; cat $O/args.gn; cp $O/args.gn /tmp/old.gn; ls -l --time-style=full-iso $O/args.gn $O/build.ninja | cut -c30-
gn args $O --list --json > /tmp/a.json; python3 -I "$H/obj_sizes.py" save $O /tmp/o.json; sha256sum $O/build.ninja
echo "== 設定を入れる（本番と同じ手順）"; CR_PROFILE=$p bash "$H/apk-dist.sh" configure | tail -4; diff /tmp/old.gn $O/args.gn
gn args $O --list --json > /tmp/b.json; python3 -I "$H/args_diff.py" /tmp/a.json /tmp/b.json; sha256sum $O/build.ninja
gn check $O '//media/*' && gn check $O '//third_party/ffmpeg/*' && echo "gn check: 成功"
$siso ninja -C $O -n -offline chrome_public_apk > /tmp/n.log 2>&1 || tail -5 /tmp/n.log; echo "== APK全体で作り直す工程"; python3 -I "$H/count_steps.py" $O/siso_metrics.json
python3 -I - $O/siso_metrics.json <<'P'
import collections, json, re, sys
k = collections.Counter()
for l in open(sys.argv[1], errors="replace"):
    if l.startswith("{"):
        r = json.loads(l.strip().rstrip(",")); o = (r.get("outputs") or [""])[0]
        if re.search(r"(^|_)(cc|cxx)$", r.get("action") or ""): k["/".join(o.split("/")[:4 if "third_party" in o else 2])] += 1
for n, v in k.most_common(20): print(f"  {v:6d} {n}")
P
echo "== ほかの機種の設定"
for q in debug-x64 debug-arm debug; do mkdir -p out/$q; python3 -I "$H/make_args.py" /tmp/old.gn "$H/../build-args/$q.gn" /dev/null > out/$q/args.gn; gn gen out/$q | tail -1 && echo "gn gen $q: 成功"; done
echo "== 関係する対象のコンパイル"; t0=$(date +%s); rc=0
t=(); for x in media:media media/gpu:gpu media/gpu/android:android media/mojo/services:services media/filters:filters media/formats:formats media/base:base third_party/ffmpeg:ffmpeg_internal third_party/openh264:encoder content/renderer:renderer content/gpu:gpu_sources third_party/blink/renderer/platform:platform third_party/blink/renderer/modules/media_recorder:media_recorder third_party/webrtc_overrides:webrtc_component media/base/android:media_java; do [[ -n "$(gn ls $O "//$x" 2>/dev/null)" ]] && t+=("$x") || echo "対象なし: $x"; done
(( ${#t[@]} )) || { echo "対象が1つもない"; exit 1; }     # 空のまま渡すと、全部を作り始める
timeout --signal=INT --kill-after=120 "$2" env --default-signal=INT $siso ninja -C $O -offline "${t[@]}" > /tmp/b.log 2>&1 || rc=$?
echo "$(( $(date +%s) - t0 ))秒、終了コード $rc"; tr '\r' '\n' < /tmp/b.log | grep -aE -A12 'FAILED|error:' | head -60 | cut -c1-400; tail -2 /tmp/b.log | cut -c1-300; python3 -I "$H/count_steps.py" $O/siso_metrics.json | head -4
timeout 900 $siso ninja -C out/debug-x64 -offline third_party/ffmpeg:ffmpeg_internal third_party/openh264:encoder > /tmp/x.log 2>&1 && echo "x64のffmpegとopenh264: 成功" || { echo "x64: 失敗"; tail -15 /tmp/x.log | cut -c1-300; }
grep -hE 'PROPRIETARY|HEVC|HLS|AC3|AC4|DOLBY|OPENH264|MPEG2TS' $O/gen/media/media_buildflags.h | grep -v '^//' ; python3 -I "$H/obj_sizes.py" diff $O /tmp/o.json; exit $rc
