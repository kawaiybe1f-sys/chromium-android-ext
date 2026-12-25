#!/usr/bin/env bash
# できたAPKのライブラリとdexを強く圧縮し、位置をそろえて署名し直す。 apk-squeeze.sh <APK> <出力> [lib|lib+dex]
# 署名はChromiumのデバッグ用の鍵（ソースに公開されている物）。
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"; b=$(ls -d "$ANDROID_HOME"/build-tools/* | sort -V | tail -1); t=$(mktemp -d); trap 'rm -rf "$t"' EXIT
curl -sSf "https://chromium.googlesource.com/chromium/src/+/refs/tags/162.0.8222.0/build/android/chromium-debug.keystore?format=TEXT" | base64 -d > "$t/key"
python3 -I "$here/apk_squeeze.py" repack "$1" "$t/a.apk" "${3:-lib+dex}"
"$b/zipalign" -f -P 16 4 "$t/a.apk" "$2"
"$b/apksigner" sign --ks "$t/key" --ks-pass pass:chromium --ks-key-alias chromiumdebugkey --v1-signing-enabled false "$2"; rm -f "$2.idsig"
"$b/zipalign" -c -P 16 4 "$2"; "$b/apksigner" verify "$2"
echo "$(stat -c %s "$1") → $(stat -c %s "$2") バイト"
