#!/usr/bin/env bash
# 使い捨ての鍵で、署名の手順（apk-sign.sh）を確かめる。本番の鍵は使わない。 sign-test.sh <APK> <作業先>
set -uo pipefail
here="$(cd "$(dirname "$0")" && pwd)"; apk="$1" o="$2"; mkdir -p "$o"; b=$(ls -d "$ANDROID_HOME"/build-tools/* | sort -V | tail -1); n=0
check() { if [[ $2 == ok ]]; then echo "合格 $1"; else echo "不合格 $1"; n=$((n+1)); fi; }
key() { keytool -genkeypair -keystore "$o/$1.p12" -storetype PKCS12 -alias release -keyalg RSA -keysize 4096 -sigalg SHA256withRSA -validity 36500 -dname "CN=$1" -storepass "$2" 2> /dev/null
  keytool -list -v -keystore "$o/$1.p12" -alias release -storepass "$2" 2> /dev/null | sed -n 's/^.*SHA256: //p' | head -1 > "$o/$1.fp"; }
P='throw away $1 "a"'; key mine "$P"; key other "$P"; "$here/debug-key.sh" "$o/debug.ks"
sign() { env KEYSTORE_B64="${B-$(base64 -w0 "$o/mine.p12")}" KEYSTORE_PASSWORD="${W-$P}" CERT_SHA256="${F-$(cat "$o/mine.fp")}" "$here/apk-sign.sh" "$@"; }
refuse() { local w="$1"; shift; rm -f "$o/x.apk"; if "$@" > "$o/log" 2>&1; then check "$w" no; elif [[ -e "$o/x.apk" ]]; then check "$w（失敗したが、物が残った）" no; else check "$w: $(grep -m1 -o '::error::.*' "$o/log")" ok; fi; }

# 小さなAPK。minは対象の一番古いAndroid。Aは権限を決める側、Bはその権限を欲しがる側
mini() { cat > "$o/m.xml" <<X
<manifest xmlns:android="http://schemas.android.com/apk/res/android" package="$2" android:versionCode="1" android:versionName="1">
<uses-sdk android:minSdkVersion="$3" android:targetSdkVersion="30"/>$4<application android:hasCode="false" android:debuggable="true"/></manifest>
X
"$b/aapt2" link -I "$(ls -d "$ANDROID_HOME"/platforms/android-*/android.jar | sort -V | tail -1)" --manifest "$o/m.xml" -o "$o/$1.tmp" && "$b/zipalign" -f -P 16 4 "$o/$1.tmp" "$o/$1.apk"; }
mini a28 t.a 28 '<permission android:name="t.a.P" android:protectionLevel="signature"/>'; mini a25 t.a25 25 ''; mini b t.b 28 '<uses-permission android:name="t.a.P"/>'
dbg() { "$b/apksigner" sign --ks "$o/debug.ks" --ks-key-alias chromiumdebugkey --ks-pass pass:chromium --v4-signing-enabled false --in "$1" --out "$2"; }

echo "== 断るはずの場合"
B='' refuse "鍵が登録されていない" sign "$o/a28.apk" "$o/x.apk" fresh
W='' refuse "パスワードが登録されていない" sign "$o/a28.apk" "$o/x.apk" fresh
F='' refuse "指紋が登録されていない" sign "$o/a28.apk" "$o/x.apk" fresh
W=wrong-one refuse "パスワードが違う" sign "$o/a28.apk" "$o/x.apk" fresh
B=$(head -c 300 /dev/urandom | base64 -w0) refuse "鍵のファイルが壊れている" sign "$o/a28.apk" "$o/x.apk" fresh
F=$(cat "$o/other.fp") refuse "指紋が鍵と違う" sign "$o/a28.apk" "$o/x.apk" fresh
F=$(cat "$o/other.fp") refuse "指紋が鍵と違う（引き継ぎ）" sign "$o/a28.apk" "$o/x.apk" carry "$o/debug.ks"
F=32a2fc74d731105859e5a85df16d95f102d85b22099b8064c5d8915c61dad1e0 refuse "公開のデバッグ用の鍵" sign "$o/a28.apk" "$o/x.apk" fresh
refuse "Android 7.1も対象のAPKでの引き継ぎ" sign "$o/a25.apk" "$o/x.apk" carry "$o/debug.ks"

echo "== 署名できるはずの場合"
for x in "a28 fresh" "a28 carry" "a25 fresh"; do set -- $x; if sign "$o/$1.apk" "$o/$1-$2.apk" $2 "$o/debug.ks"; then check "$x" ok; else check "$x" no; fi; done
"$b/apksigner" verify -v --min-sdk-version 25 --max-sdk-version 27 "$o/a25-fresh.apk" | grep -E "v[23] scheme"
[[ "$("$b/apksigner" verify --print-certs --min-sdk-version 25 --max-sdk-version 27 "$o/a25-fresh.apk" | sed -nE 's/.*certificate SHA-256 digest: //p' | sort -u)" == "$(tr -d : < "$o/mine.fp" | tr A-F a-f)" ]] && check "Android 7.1が見る署名（v2）も専用の鍵だけ" ok || check "Android 7.1が見る署名（v2）も専用の鍵だけ" no
mkdir -p "$o/apk"; for h in fresh carry; do sign "$apk" "$o/apk/$h.apk" $h "$o/debug.ks" && check "本物のAPK $h" ok || check "本物のAPK $h" no; done
python3 -I "$here/apk_compare.py" "$apk" "$o/apk/carry.apk"

echo "== 仮想のスマホ用に、他人の役のAPKを作る"
dbg "$o/a28.apk" "$o/a28-debug.apk"; dbg "$o/a25.apk" "$o/a25-debug.apk"; dbg "$o/b.apk" "$o/b-debug.apk"
# 他人は公開の鍵を持っているので、自分の鍵への引き継ぎの記録を作れる
evil() { "$b/apksigner" rotate --out "$o/evil" --old-signer --ks "$o/debug.ks" --ks-key-alias chromiumdebugkey --ks-pass pass:chromium --new-signer --ks "$o/other.p12" --ks-pass "pass:$P"
  "$b/apksigner" sign --ks "$o/debug.ks" --ks-key-alias chromiumdebugkey --ks-pass pass:chromium --next-signer --ks "$o/other.p12" --ks-pass "pass:$P" --lineage "$o/evil" --rotation-min-sdk-version 28 --v4-signing-enabled false --in "$1" --out "$2"; }
evil "$o/a28.apk" "$o/a28-evil.apk"
# 道具の既定のまま引き継ぎを作った場合（古い鍵に権限の共有を許す）
"$b/apksigner" rotate --out "$o/loose" --old-signer --ks "$o/debug.ks" --ks-key-alias chromiumdebugkey --ks-pass pass:chromium --new-signer --ks "$o/mine.p12" --ks-pass "pass:$P"
"$b/apksigner" lineage --in "$o/loose" --print-certs | grep -E "^Signer|^Has"
"$b/apksigner" sign --ks "$o/debug.ks" --ks-key-alias chromiumdebugkey --ks-pass pass:chromium --next-signer --ks "$o/mine.p12" --ks-pass "pass:$P" --lineage "$o/loose" --rotation-min-sdk-version 28 --v4-signing-enabled false --in "$o/a28.apk" --out "$o/a28-loose.apk"
"$b/apksigner" sign --ks "$o/debug.ks" --ks-key-alias chromiumdebugkey --ks-pass pass:chromium --next-signer --ks "$o/mine.p12" --ks-pass "pass:$P" --lineage "$o/loose" --v4-signing-enabled false --in "$o/a28.apk" --out "$o/a28-default.apk"
evil "$apk" "$o/apk/evil.apk"; ls /dev/shm; echo "不合格の数: $n"; (( n == 0 ))
